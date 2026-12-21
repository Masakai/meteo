import dashboard_routes as dr
import detection_store
import io
import json
import os
import pytest


@pytest.fixture(autouse=True)
def reset_detection_cache(monkeypatch):
    """Reset _detection_cache before each test to avoid cross-test contamination."""
    monkeypatch.setattr(
        dr,
        "_detection_cache",
        {"detections_dir": "", "total": 0, "recent": []},
    )


@pytest.fixture()
def sqlite_db(tmp_path, monkeypatch):
    """Create a fresh SQLite DB in tmp_path and patch _db_path."""
    db = str(tmp_path / "detections.db")
    detection_store.init_db(db)
    monkeypatch.setattr(dr, "_db_path", lambda: db)
    return db


class _DummyResponse:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def read(self):
        return self.payload


class _DummyHandler:
    def __init__(self, path, body=b"", headers=None):
        self.path = path
        self.headers = headers.copy() if headers else {}
        if "Content-Length" not in self.headers:
            self.headers["Content-Length"] = str(len(body))
        self.sent_headers = {}
        self.status = None
        self.rfile = io.BytesIO(body)
        self.wfile = io.BytesIO()

    def send_response(self, code):
        self.status = code

    def send_header(self, _name, _value):
        self.sent_headers[_name] = _value

    def end_headers(self):
        pass


def test_camera_url_for_proxy_localhost(monkeypatch):
    monkeypatch.setattr(dr, "_IN_DOCKER", False)
    url = "http://localhost:9000/foo"
    assert dr._camera_url_for_proxy(url, camera_index=0) == "http://host.docker.internal:9000/foo"


def test_camera_url_for_proxy_docker(monkeypatch):
    monkeypatch.setattr(dr, "_IN_DOCKER", True)
    url = "http://localhost:9000/foo"
    assert dr._camera_url_for_proxy(url, camera_index=1) == "http://camera2:8080"


def test_camera_url_for_proxy_non_localhost(monkeypatch):
    monkeypatch.setattr(dr, "_IN_DOCKER", False)
    url = "http://example.com:8080/stream"
    assert dr._camera_url_for_proxy(url, camera_index=0) == url


def test_parse_camera_index_with_query(monkeypatch):
    monkeypatch.setattr(dr, "CAMERAS", [{"name": "cam1", "url": "http://localhost:8081"}])
    assert dr._parse_camera_index("/camera_snapshot/0?download=1&t=12345") == 0


def test_handle_camera_restart_success(monkeypatch):
    monkeypatch.setattr(dr, "CAMERAS", [{"name": "cam1", "url": "http://localhost:8081"}])

    def _fake_urlopen(_req, timeout=0):
        assert timeout == 5
        return _DummyResponse(b'{"success": true}')

    monkeypatch.setattr(dr, "urlopen", _fake_urlopen)
    handler = _DummyHandler("/camera_restart/0")
    assert dr.handle_camera_restart(handler) is True
    assert handler.status == 202
    assert b'"success": true' in handler.wfile.getvalue()


def test_handle_camera_restart_invalid_index(monkeypatch):
    monkeypatch.setattr(dr, "CAMERAS", [{"name": "cam1", "url": "http://localhost:8081"}])
    handler = _DummyHandler("/camera_restart/99")
    assert dr.handle_camera_restart(handler) is True
    assert handler.status == 503
    assert b'"success": false' in handler.wfile.getvalue().lower()


def test_handle_camera_snapshot_success(monkeypatch):
    monkeypatch.setattr(dr, "CAMERAS", [{"name": "cam-1", "url": "http://localhost:8081"}])

    def _fake_urlopen(_req, timeout=0):
        assert timeout == 5
        return _DummyResponse(b"JPEGDATA")

    monkeypatch.setattr(dr, "urlopen", _fake_urlopen)
    handler = _DummyHandler("/camera_snapshot/0?download=1")
    assert dr.handle_camera_snapshot(handler) is True
    assert handler.status == 200
    assert handler.sent_headers.get("Content-type") == "image/jpeg"
    assert "attachment; filename=" in handler.sent_headers.get("Content-Disposition", "")
    assert handler.wfile.getvalue() == b"JPEGDATA"


def test_handle_camera_snapshot_invalid_index(monkeypatch):
    monkeypatch.setattr(dr, "CAMERAS", [{"name": "cam1", "url": "http://localhost:8081"}])
    handler = _DummyHandler("/camera_snapshot/99")
    assert dr.handle_camera_snapshot(handler) is True
    assert handler.status == 503


def test_handle_camera_recording_schedule_success(monkeypatch):
    monkeypatch.setattr(dr, "CAMERAS", [{"name": "cam1", "url": "http://localhost:8081"}])

    def _fake_urlopen(req, timeout=0):
        assert req.full_url.endswith("/recording/schedule")
        assert req.get_method() == "POST"
        assert timeout == 10
        assert json.loads(req.data.decode("utf-8"))["duration_sec"] == 90
        return _DummyResponse(b'{"success": true, "recording": {"state": "scheduled"}}')

    monkeypatch.setattr(dr, "urlopen", _fake_urlopen)
    body = json.dumps({"start_at": "2026-03-19T21:30:00", "duration_sec": 90}).encode("utf-8")
    handler = _DummyHandler("/camera_recording_schedule/0", body=body, headers={"Content-Type": "application/json"})
    assert dr.handle_camera_recording_schedule(handler) is True
    assert handler.status == 200
    payload = json.loads(handler.wfile.getvalue().decode("utf-8"))
    assert payload["success"] is True
    assert payload["recording"]["state"] == "scheduled"


def test_handle_camera_recording_stop_success(monkeypatch):
    monkeypatch.setattr(dr, "CAMERAS", [{"name": "cam1", "url": "http://localhost:8081"}])

    def _fake_urlopen(req, timeout=0):
        assert req.full_url.endswith("/recording/stop")
        assert req.get_method() == "POST"
        assert timeout == 10
        return _DummyResponse(b'{"success": true, "recording": {"state": "stopped"}}')

    monkeypatch.setattr(dr, "urlopen", _fake_urlopen)
    handler = _DummyHandler("/camera_recording_stop/0")
    assert dr.handle_camera_recording_stop(handler) is True
    assert handler.status == 200
    payload = json.loads(handler.wfile.getvalue().decode("utf-8"))
    assert payload["recording"]["state"] == "stopped"


def test_handle_camera_recording_status_success(monkeypatch):
    monkeypatch.setattr(dr, "CAMERAS", [{"name": "cam1", "url": "http://localhost:8081"}])

    def _fake_urlopen(req, timeout=0):
        assert req.full_url.endswith("/recording/status")
        assert req.get_method() == "GET"
        assert timeout == 5
        return _DummyResponse(b'{"success": true, "recording": {"state": "idle"}}')

    monkeypatch.setattr(dr, "urlopen", _fake_urlopen)
    handler = _DummyHandler("/camera_recording_status/0")
    assert dr.handle_camera_recording_status(handler) is True
    assert handler.status == 200
    payload = json.loads(handler.wfile.getvalue().decode("utf-8"))
    assert payload["recording"]["state"] == "idle"


def test_handle_set_detection_label_success(monkeypatch, tmp_path, sqlite_db):
    monkeypatch.setattr(dr, "DETECTIONS_DIR", str(tmp_path))
    cam_dir = tmp_path / "camera1"
    cam_dir.mkdir(parents=True, exist_ok=True)
    raw = {"id": "det_001", "timestamp": "2026-02-07T22:00:00", "confidence": 0.9}
    (cam_dir / "detections.jsonl").write_text(
        json.dumps(raw) + "\n",
        encoding="utf-8",
    )
    # Pre-populate SQLite so set_label can find the record
    normalized = dr._normalize_detection_record("camera1", cam_dir, raw)
    detection_store.sync_camera_from_jsonl(
        "camera1", cam_dir, sqlite_db, dr._normalize_detection_record
    )

    body = json.dumps(
        {"camera": "camera1", "id": normalized["id"], "label": "post_detected"}
    ).encode("utf-8")
    handler = _DummyHandler("/detection_label", body=body, headers={"Content-Type": "application/json"})

    assert dr.handle_set_detection_label(handler) is True
    assert handler.status == 200
    payload = json.loads(handler.wfile.getvalue().decode("utf-8"))
    assert payload["success"] is True
    db_row = detection_store.get_detection_by_id(sqlite_db, normalized["id"])
    assert db_row["label"] == "post_detected"


def test_handle_detections_includes_label(monkeypatch, tmp_path, sqlite_db):
    monkeypatch.setattr(dr, "DETECTIONS_DIR", str(tmp_path))
    cam_dir = tmp_path / "camera1"
    cam_dir.mkdir(parents=True, exist_ok=True)
    raw = {"timestamp": "2026-02-07T22:00:00", "confidence": 0.9}
    (cam_dir / "detections.jsonl").write_text(
        json.dumps(raw) + "\n",
        encoding="utf-8",
    )
    detection_store.sync_camera_from_jsonl(
        "camera1", cam_dir, sqlite_db, dr._normalize_detection_record
    )
    normalized = dr._normalize_detection_record("camera1", cam_dir, raw)
    detection_store.set_label(sqlite_db, normalized["id"], "post_detected")

    handler = _DummyHandler("/detections")
    assert dr.handle_detections(handler) is None
    assert handler.status == 200
    payload = json.loads(handler.wfile.getvalue().decode("utf-8"))
    assert payload["recent"][0]["id"].startswith("det_")
    assert payload["recent"][0]["label"] == "post_detected"


def test_handle_detections_normalizes_legacy_label(monkeypatch, tmp_path, sqlite_db):
    monkeypatch.setattr(dr, "DETECTIONS_DIR", str(tmp_path))
    cam_dir = tmp_path / "camera1"
    cam_dir.mkdir(parents=True, exist_ok=True)
    raw = {"timestamp": "2026-02-07T22:00:00", "confidence": 0.9}
    (cam_dir / "detections.jsonl").write_text(
        json.dumps(raw) + "\n",
        encoding="utf-8",
    )
    detection_store.sync_camera_from_jsonl(
        "camera1", cam_dir, sqlite_db, dr._normalize_detection_record
    )
    normalized = dr._normalize_detection_record("camera1", cam_dir, raw)
    # "review" is not a valid label — _normalize_detection_label maps it to "detected"
    detection_store.set_label(sqlite_db, normalized["id"], "review")

    handler = _DummyHandler("/detections")
    assert dr.handle_detections(handler) is None
    payload = json.loads(handler.wfile.getvalue().decode("utf-8"))
    assert payload["recent"][0]["label"] == "detected"


def test_handle_detections_includes_manual_recordings(monkeypatch, tmp_path):
    monkeypatch.setattr(dr, "DETECTIONS_DIR", str(tmp_path))
    manual_dir = tmp_path / "camera1" / "manual_recordings" / "camera1"
    manual_dir.mkdir(parents=True, exist_ok=True)
    clip_path = manual_dir / "manual_camera1_20260319_213000_90s.mp4"
    clip_path.write_bytes(b"mp4")
    thumb_path = manual_dir / "manual_camera1_20260319_213000_90s.jpg"
    thumb_path.write_bytes(b"jpg")

    handler = _DummyHandler("/detections")
    assert dr.handle_detections(handler) is None
    payload = json.loads(handler.wfile.getvalue().decode("utf-8"))
    assert payload["total"] == 1
    assert payload["recent"][0]["source_type"] == "manual_recording"
    assert payload["recent"][0]["camera"] == "camera1"
    assert payload["recent"][0]["image"] == "camera1/manual_recordings/camera1/manual_camera1_20260319_213000_90s.jpg"
    assert payload["recent"][0]["mp4"] == "camera1/manual_recordings/camera1/manual_camera1_20260319_213000_90s.mp4"
    assert payload["recent"][0]["confidence"] == "手動録画"


def test_handle_delete_manual_recording_success(monkeypatch, tmp_path):
    monkeypatch.setattr(dr, "DETECTIONS_DIR", str(tmp_path))
    clip = tmp_path / "camera1" / "manual_recordings" / "camera1" / "manual_camera1_20260319_213000_90s.mp4"
    clip.parent.mkdir(parents=True, exist_ok=True)
    clip.write_bytes(b"mp4")
    thumb = clip.with_suffix(".jpg")
    thumb.write_bytes(b"jpg")

    handler = _DummyHandler("/manual_recording/camera1/manual_recordings/camera1/manual_camera1_20260319_213000_90s.mp4")
    assert dr.handle_delete_manual_recording(handler) is True
    assert handler.status == 200
    payload = json.loads(handler.wfile.getvalue().decode("utf-8"))
    assert payload["success"] is True
    assert not clip.exists()
    assert not thumb.exists()


def test_handle_dashboard_stats(monkeypatch):
    monkeypatch.setattr(dr, "get_dashboard_cpu_snapshot", lambda refresh=True: {"cpu_percent": 12.3})
    handler = _DummyHandler("/dashboard_stats")
    assert dr.handle_dashboard_stats(handler) is True
    assert handler.status == 200
    payload = json.loads(handler.wfile.getvalue().decode("utf-8"))
    assert payload["cpu_percent"] == 12.3


def test_handle_camera_stats_returns_monitor_snapshot(monkeypatch):
    monkeypatch.setattr(dr, "CAMERAS", [{"name": "cam1", "url": "http://localhost:8081"}])
    monkeypatch.setattr(
        dr,
        "_camera_monitor_state",
        {
            0: {
                "camera": "cam1",
                "stream_alive": True,
                "monitor_enabled": True,
                "monitor_stop_reason": "none",
                "monitor_checked_at": 123.4,
            }
        },
    )
    handler = _DummyHandler("/camera_stats/0")
    assert dr.handle_camera_stats(handler) is True
    assert handler.status == 200
    payload = json.loads(handler.wfile.getvalue().decode("utf-8"))
    assert payload["camera"] == "cam1"
    assert payload["monitor_enabled"] is True
    assert payload["monitor_stop_reason"] == "none"


def test_camera_monitor_triggers_restart_on_timeout(monkeypatch):
    monkeypatch.setattr(dr, "CAMERAS", [{"name": "cam1", "url": "http://localhost:8081"}])
    monkeypatch.setattr(dr, "_CAMERA_MONITOR_ENABLED", True)
    monkeypatch.setattr(dr, "_CAMERA_RESTART_COOLDOWN_SEC", 0.0)
    monkeypatch.setattr(dr, "_camera_monitor_state", {})

    def _fake_urlopen(req, timeout=0):
        url = req.full_url
        if url.endswith("/stats"):
            return _DummyResponse(b'{"camera":"cam1","stream_alive":false}')
        if url.endswith("/restart"):
            return _DummyResponse(b'{"success": true}')
        raise AssertionError(f"unexpected URL: {url}")

    monkeypatch.setattr(dr, "urlopen", _fake_urlopen)
    dr._refresh_camera_monitor_once()
    snap = dr.get_camera_monitor_snapshot(0)
    assert snap["monitor_stop_reason"] == "timeout"
    assert snap["monitor_restart_count"] == 1


def test_handle_settings_page(monkeypatch):
    monkeypatch.setattr(dr, "render_settings_html", lambda cameras, version: "<html>settings</html>")
    monkeypatch.setattr(dr, "CAMERAS", [{"name": "cam1", "url": "http://localhost:8081"}])
    monkeypatch.setattr(dr, "VERSION", "0.0.0")
    handler = _DummyHandler("/settings")
    assert dr.handle_settings_page(handler) is True
    assert handler.status == 200
    assert b"settings" in handler.wfile.getvalue()


def test_handle_camera_settings_current(monkeypatch):
    monkeypatch.setattr(dr, "CAMERAS", [{"name": "cam1", "url": "http://localhost:8081"}])

    def _fake_urlopen(req, timeout=0):
        assert req.full_url.endswith("/stats")
        assert timeout == 5
        return _DummyResponse(b'{"settings":{"diff_threshold":20,"nuisance_overlap_threshold":0.6}}')

    monkeypatch.setattr(dr, "urlopen", _fake_urlopen)
    handler = _DummyHandler("/camera_settings/current")
    assert dr.handle_camera_settings_current(handler) is True
    payload = json.loads(handler.wfile.getvalue().decode("utf-8"))
    assert payload["success"] is True
    assert payload["settings"]["diff_threshold"] == 20


def test_handle_camera_settings_apply_all(monkeypatch):
    monkeypatch.setattr(dr, "CAMERAS", [{"name": "cam1", "url": "http://localhost:8081"}])

    def _fake_urlopen(req, timeout=0):
        assert req.full_url.endswith("/apply_settings")
        assert req.get_method() == "POST"
        return _DummyResponse(b'{"success": true, "applied": {"diff_threshold": 20}}')

    monkeypatch.setattr(dr, "urlopen", _fake_urlopen)
    body = json.dumps({"diff_threshold": 20}).encode("utf-8")
    handler = _DummyHandler("/camera_settings/apply_all", body=body, headers={"Content-Type": "application/json"})
    assert dr.handle_camera_settings_apply_all(handler) is True
    payload = json.loads(handler.wfile.getvalue().decode("utf-8"))
    assert payload["success"] is True
    assert payload["applied_count"] == 1


def test_handle_camera_settings_current_includes_per_camera_process_min_dim(monkeypatch):
    monkeypatch.setattr(dr, "CAMERAS", [{"name": "cam1", "url": "http://localhost:8081"}])

    def _fake_urlopen(req, timeout=0):
        return _DummyResponse(b'{"settings":{"diff_threshold":20},"process_min_dim":540}')

    monkeypatch.setattr(dr, "urlopen", _fake_urlopen)
    handler = _DummyHandler("/camera_settings/current")
    assert dr.handle_camera_settings_current(handler) is True
    payload = json.loads(handler.wfile.getvalue().decode("utf-8"))
    # 各 results[i] にカメラ別 process_min_dim が含まれること
    assert payload["results"][0]["process_min_dim"] == 540


def test_handle_camera_settings_apply_one_success(monkeypatch):
    monkeypatch.setattr(
        dr,
        "CAMERAS",
        [
            {"name": "cam1", "url": "http://localhost:8081"},
            {"name": "cam2", "url": "http://localhost:8082"},
        ],
    )

    calls = []

    def _fake_urlopen(req, timeout=0):
        calls.append(req.full_url)
        assert req.full_url.endswith("/apply_settings")
        assert req.get_method() == "POST"
        return _DummyResponse(b'{"success": true, "applied": {"diff_threshold": 20}}')

    monkeypatch.setattr(dr, "urlopen", _fake_urlopen)
    body = json.dumps({"camera": "cam1", "settings": {"diff_threshold": 20}}).encode("utf-8")
    handler = _DummyHandler(
        "/camera_settings/apply_one", body=body, headers={"Content-Type": "application/json"}
    )
    assert dr.handle_camera_settings_apply_one(handler) is True
    payload = json.loads(handler.wfile.getvalue().decode("utf-8"))
    assert payload["success"] is True
    assert payload["camera"] == "cam1"
    assert payload["applied_count"] == 1
    assert payload["total"] == 1
    # 対象カメラ1台にのみ中継されること
    assert len(calls) == 1


def test_handle_camera_settings_apply_one_does_not_touch_others(monkeypatch):
    monkeypatch.setattr(
        dr,
        "CAMERAS",
        [
            {"name": "cam1", "url": "http://localhost:8081"},
            {"name": "cam2", "url": "http://localhost:8082"},
        ],
    )

    calls = []

    def _fake_urlopen(req, timeout=0):
        calls.append(req.full_url)
        return _DummyResponse(b'{"success": true}')

    monkeypatch.setattr(dr, "urlopen", _fake_urlopen)
    body = json.dumps({"camera": "cam2", "settings": {"min_brightness": 180}}).encode("utf-8")
    handler = _DummyHandler(
        "/camera_settings/apply_one", body=body, headers={"Content-Type": "application/json"}
    )
    assert dr.handle_camera_settings_apply_one(handler) is True
    # cam2(index=1) のURLにのみアクセスし、cam1には触れないこと
    assert len(calls) == 1
    assert "camera2" in calls[0] or "8082" in calls[0]


def test_handle_camera_settings_apply_one_invalid_camera(monkeypatch):
    monkeypatch.setattr(dr, "CAMERAS", [{"name": "cam1", "url": "http://localhost:8081"}])

    def _fake_urlopen(req, timeout=0):
        raise AssertionError("存在しないカメラでは中継してはならない")

    monkeypatch.setattr(dr, "urlopen", _fake_urlopen)
    body = json.dumps({"camera": "nonexistent", "settings": {"diff_threshold": 20}}).encode("utf-8")
    handler = _DummyHandler(
        "/camera_settings/apply_one", body=body, headers={"Content-Type": "application/json"}
    )
    assert dr.handle_camera_settings_apply_one(handler) is True
    assert handler.status == 400


def test_handle_camera_settings_apply_one_missing_settings(monkeypatch):
    monkeypatch.setattr(dr, "CAMERAS", [{"name": "cam1", "url": "http://localhost:8081"}])

    def _fake_urlopen(req, timeout=0):
        raise AssertionError("settings欠落では中継してはならない")

    monkeypatch.setattr(dr, "urlopen", _fake_urlopen)
    body = json.dumps({"camera": "cam1"}).encode("utf-8")
    handler = _DummyHandler(
        "/camera_settings/apply_one", body=body, headers={"Content-Type": "application/json"}
    )
    assert dr.handle_camera_settings_apply_one(handler) is True
    assert handler.status == 400


def test_handle_camera_settings_apply_one_invalid_json(monkeypatch):
    monkeypatch.setattr(dr, "CAMERAS", [{"name": "cam1", "url": "http://localhost:8081"}])
    monkeypatch.setattr(dr, "urlopen", lambda *a, **k: None)
    handler = _DummyHandler(
        "/camera_settings/apply_one", body=b"{ broken json", headers={"Content-Type": "application/json"}
    )
    assert dr.handle_camera_settings_apply_one(handler) is True
    assert handler.status == 400


def test_handle_camera_settings_apply_one_by_index(monkeypatch):
    """camera_index（整数）経由で対象カメラを解決できること"""
    monkeypatch.setattr(
        dr,
        "CAMERAS",
        [
            {"name": "cam1", "url": "http://localhost:8081"},
            {"name": "cam2", "url": "http://localhost:8082"},
        ],
    )

    calls = []

    def _fake_urlopen(req, timeout=0):
        calls.append(req.full_url)
        return _DummyResponse(b'{"success": true}')

    monkeypatch.setattr(dr, "urlopen", _fake_urlopen)
    body = json.dumps({"camera_index": 1, "settings": {"diff_threshold": 20}}).encode("utf-8")
    handler = _DummyHandler(
        "/camera_settings/apply_one", body=body, headers={"Content-Type": "application/json"}
    )
    assert dr.handle_camera_settings_apply_one(handler) is True
    payload = json.loads(handler.wfile.getvalue().decode("utf-8"))
    assert payload["success"] is True
    assert payload["camera"] == "cam2"
    assert len(calls) == 1


def test_handle_camera_settings_apply_one_rejects_bool_index(monkeypatch):
    """camera_index に真偽値を渡しても int として誤解釈せず400を返すこと"""
    monkeypatch.setattr(
        dr,
        "CAMERAS",
        [
            {"name": "cam1", "url": "http://localhost:8081"},
            {"name": "cam2", "url": "http://localhost:8082"},
        ],
    )

    def _fake_urlopen(req, timeout=0):
        raise AssertionError("bool の camera_index では中継してはならない")

    monkeypatch.setattr(dr, "urlopen", _fake_urlopen)
    # True は int サブクラスとして 1 に解釈されうるため、明示除外を検証
    body = json.dumps({"camera_index": True, "settings": {"diff_threshold": 20}}).encode("utf-8")
    handler = _DummyHandler(
        "/camera_settings/apply_one", body=body, headers={"Content-Type": "application/json"}
    )
    assert dr.handle_camera_settings_apply_one(handler) is True
    assert handler.status == 400


def test_handle_camera_settings_apply_one_index_out_of_range(monkeypatch):
    """範囲外の camera_index は400を返し中継しないこと"""
    monkeypatch.setattr(dr, "CAMERAS", [{"name": "cam1", "url": "http://localhost:8081"}])

    def _fake_urlopen(req, timeout=0):
        raise AssertionError("範囲外indexでは中継してはならない")

    monkeypatch.setattr(dr, "urlopen", _fake_urlopen)
    for bad_index in (-1, 5):
        body = json.dumps({"camera_index": bad_index, "settings": {"x": 1}}).encode("utf-8")
        handler = _DummyHandler(
            "/camera_settings/apply_one", body=body, headers={"Content-Type": "application/json"}
        )
        assert dr.handle_camera_settings_apply_one(handler) is True
        assert handler.status == 400


def test_handle_camera_settings_apply_one_empty_camera(monkeypatch):
    """空文字 / null の camera は400を返すこと"""
    monkeypatch.setattr(dr, "CAMERAS", [{"name": "cam1", "url": "http://localhost:8081"}])

    def _fake_urlopen(req, timeout=0):
        raise AssertionError("空/null camera では中継してはならない")

    monkeypatch.setattr(dr, "urlopen", _fake_urlopen)
    for bad_camera in ("", None):
        body = json.dumps({"camera": bad_camera, "settings": {"x": 1}}).encode("utf-8")
        handler = _DummyHandler(
            "/camera_settings/apply_one", body=body, headers={"Content-Type": "application/json"}
        )
        assert dr.handle_camera_settings_apply_one(handler) is True
        assert handler.status == 400


def test_handle_camera_settings_apply_one_settings_wrong_type(monkeypatch):
    """settings が null / 配列など非objectの場合は400を返すこと"""
    monkeypatch.setattr(dr, "CAMERAS", [{"name": "cam1", "url": "http://localhost:8081"}])

    def _fake_urlopen(req, timeout=0):
        raise AssertionError("非object settings では中継してはならない")

    monkeypatch.setattr(dr, "urlopen", _fake_urlopen)
    for bad_settings in (None, [1, 2], "x", 5):
        body = json.dumps({"camera": "cam1", "settings": bad_settings}).encode("utf-8")
        handler = _DummyHandler(
            "/camera_settings/apply_one", body=body, headers={"Content-Type": "application/json"}
        )
        assert dr.handle_camera_settings_apply_one(handler) is True
        assert handler.status == 400


def test_handle_bulk_delete_non_meteor_success(monkeypatch, tmp_path, sqlite_db):
    monkeypatch.setattr(dr, "DETECTIONS_DIR", str(tmp_path))
    cam_dir = tmp_path / "camera1"
    cam_dir.mkdir(parents=True, exist_ok=True)
    raw0 = {"timestamp": "2026-02-07T22:00:00", "confidence": 0.9}
    raw1 = {"timestamp": "2026-02-07T22:00:01", "confidence": 0.8}
    (cam_dir / "detections.jsonl").write_text(
        json.dumps(raw0) + "\n" + json.dumps(raw1) + "\n",
        encoding="utf-8",
    )
    detection_store.sync_camera_from_jsonl(
        "camera1", cam_dir, sqlite_db, dr._normalize_detection_record
    )
    norm0 = dr._normalize_detection_record("camera1", cam_dir, raw0)
    norm1 = dr._normalize_detection_record("camera1", cam_dir, raw1)
    detection_store.set_label(sqlite_db, norm0["id"], "post_detected")
    detection_store.set_label(sqlite_db, norm1["id"], "detected")

    (cam_dir / "meteor_20260207_220000.mov").write_bytes(b"mov")
    (cam_dir / "meteor_20260207_220000_composite.jpg").write_bytes(b"jpg")

    handler = _DummyHandler("/bulk_delete_non_meteor/camera1")
    assert dr.handle_bulk_delete_non_meteor(handler) is True
    assert handler.status == 200
    payload = json.loads(handler.wfile.getvalue().decode("utf-8"))
    assert payload["success"] is True
    assert payload["deleted_count"] == 1

    remained = (cam_dir / "detections.jsonl").read_text(encoding="utf-8").strip().splitlines()
    assert len(remained) == 1
    item = json.loads(remained[0])
    assert item["timestamp"] == "2026-02-07T22:00:01"


def test_handle_bulk_delete_non_meteor_limits_to_date(monkeypatch, tmp_path, sqlite_db):
    """date を指定すると、その日付の「それ以外」だけを削除し、他の日付は残す。"""
    monkeypatch.setattr(dr, "DETECTIONS_DIR", str(tmp_path))
    cam_dir = tmp_path / "camera1"
    cam_dir.mkdir(parents=True, exist_ok=True)
    raw_day1 = {"timestamp": "2026-02-07T22:00:00", "confidence": 0.9}
    raw_day2 = {"timestamp": "2026-02-08T01:00:00", "confidence": 0.8}
    (cam_dir / "detections.jsonl").write_text(
        json.dumps(raw_day1) + "\n" + json.dumps(raw_day2) + "\n",
        encoding="utf-8",
    )
    detection_store.sync_camera_from_jsonl(
        "camera1", cam_dir, sqlite_db, dr._normalize_detection_record
    )
    for raw in (raw_day1, raw_day2):
        norm = dr._normalize_detection_record("camera1", cam_dir, raw)
        detection_store.set_label(sqlite_db, norm["id"], "post_detected")

    handler = _DummyHandler("/bulk_delete_non_meteor/camera1?date=2026-02-08")
    assert dr.handle_bulk_delete_non_meteor(handler) is True
    assert handler.status == 200
    payload = json.loads(handler.wfile.getvalue().decode("utf-8"))
    assert payload["success"] is True
    assert payload["deleted_count"] == 1
    assert payload["deleted_detections"] == ["2026-02-08 01:00:00"]

    remained = (cam_dir / "detections.jsonl").read_text(encoding="utf-8").strip().splitlines()
    assert [json.loads(line)["timestamp"] for line in remained] == ["2026-02-07T22:00:00"]


def test_handle_bulk_delete_non_meteor_rejects_invalid_date(monkeypatch, tmp_path):
    monkeypatch.setattr(dr, "DETECTIONS_DIR", str(tmp_path))
    cam_dir = tmp_path / "camera1"
    cam_dir.mkdir(parents=True, exist_ok=True)
    (cam_dir / "detections.jsonl").write_text("", encoding="utf-8")

    handler = _DummyHandler("/bulk_delete_non_meteor/camera1?date=2026-02")
    assert dr.handle_bulk_delete_non_meteor(handler) is True
    assert handler.status == 500
    payload = json.loads(handler.wfile.getvalue().decode("utf-8"))
    assert payload["success"] is False


def test_handle_delete_detection_keeps_shared_files_for_other_record(monkeypatch, tmp_path, sqlite_db):
    monkeypatch.setattr(dr, "DETECTIONS_DIR", str(tmp_path))
    cam_dir = tmp_path / "camera1"
    cam_dir.mkdir(parents=True, exist_ok=True)
    shared_mp4 = cam_dir / "meteor_20260207_220000.mp4"
    shared_img = cam_dir / "meteor_20260207_220000_composite.jpg"
    shared_orig = cam_dir / "meteor_20260207_220000_composite_original.jpg"
    for path in (shared_mp4, shared_img, shared_orig):
        path.write_bytes(b"x")

    records = [
        {
            "id": "det_a",
            "timestamp": "2026-02-07T22:00:00.100000",
            "clip_path": shared_mp4.name,
            "image_path": shared_img.name,
            "composite_original_path": shared_orig.name,
        },
        {
            "id": "det_b",
            "timestamp": "2026-02-07T22:00:00.200000",
            "clip_path": shared_mp4.name,
            "image_path": shared_img.name,
            "composite_original_path": shared_orig.name,
        },
    ]
    (cam_dir / "detections.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records),
        encoding="utf-8",
    )
    detection_store.sync_camera_from_jsonl(
        "camera1", cam_dir, sqlite_db, dr._normalize_detection_record
    )

    handler = _DummyHandler("/detection/camera1/det_a")
    assert dr.handle_delete_detection(handler) is True
    assert handler.status == 200

    assert shared_mp4.exists()
    assert shared_img.exists()
    assert shared_orig.exists()


def test_handle_bulk_delete_non_meteor_path_parse(monkeypatch, tmp_path):
    monkeypatch.setattr(dr, "DETECTIONS_DIR", str(tmp_path))
    cam_name = "camera1_10_0_1_25"
    cam_dir = tmp_path / cam_name
    cam_dir.mkdir(parents=True, exist_ok=True)
    (cam_dir / "detections.jsonl").write_text("", encoding="utf-8")

    handler = _DummyHandler(f"/bulk_delete_non_meteor/{cam_name}")
    assert dr.handle_bulk_delete_non_meteor(handler) is True
    assert handler.status == 200


def test_handle_detections_includes_inspection_flags(monkeypatch, tmp_path, sqlite_db):
    monkeypatch.setattr(dr, "DETECTIONS_DIR", str(tmp_path))
    cam_dir = tmp_path / "camera1"
    cam_dir.mkdir(parents=True, exist_ok=True)
    raws = [
        {"timestamp": "2026-02-07T22:00:00", "confidence": 0.9},
        {"timestamp": "2026-02-07T23:00:00", "confidence": 0.8},
    ]
    (cam_dir / "detections.jsonl").write_text(
        "".join(json.dumps(r) + "\n" for r in raws), encoding="utf-8"
    )
    detection_store.sync_camera_from_jsonl("camera1", cam_dir, sqlite_db, dr._normalize_detection_record)
    ids = [dr._normalize_detection_record("camera1", cam_dir, r)["id"] for r in raws]
    detection_store.save_inspection(sqlite_db, ids[0], "ok", 0.1, 1, "", "seg_clean_v1")
    detection_store.set_label(sqlite_db, ids[1], "detected")

    handler = _DummyHandler("/detections")
    dr.handle_detections(handler)
    recent = {d["id"]: d for d in json.loads(handler.wfile.getvalue().decode("utf-8"))["recent"]}
    assert recent[ids[0]]["auto_suspect"] is True
    assert recent[ids[0]]["labeled"] is False
    assert recent[ids[0]]["label"] == "detected"
    assert recent[ids[1]]["auto_suspect"] is False
    assert recent[ids[1]]["labeled"] is True


def test_handle_detections_manual_recording_has_no_inspection_flags(monkeypatch, tmp_path):
    monkeypatch.setattr(dr, "DETECTIONS_DIR", str(tmp_path))
    manual_dir = tmp_path / "camera1" / "manual_recordings" / "camera1"
    manual_dir.mkdir(parents=True, exist_ok=True)
    (manual_dir / "manual_camera1_20260319_213000_90s.mp4").write_bytes(b"mp4")

    handler = _DummyHandler("/detections")
    dr.handle_detections(handler)
    item = json.loads(handler.wfile.getvalue().decode("utf-8"))["recent"][0]
    assert item["auto_suspect"] is False
    assert item["labeled"] is False


def test_handle_inspection_start_started(monkeypatch, tmp_path, sqlite_db):
    monkeypatch.setattr(dr, "DETECTIONS_DIR", str(tmp_path))
    calls = []
    monkeypatch.setattr(dr.dashboard_inspection, "start", lambda db, d: calls.append((db, d)) or (True, 5))
    handler = _DummyHandler("/inspection/start", body=b'{"path": "../../etc"}')
    assert dr.handle_inspection_start(handler) is True
    assert handler.status == 200
    assert json.loads(handler.wfile.getvalue()) == {"success": True, "started": True, "total": 5}
    assert calls == [(sqlite_db, str(tmp_path))]


def test_handle_inspection_start_already_running(monkeypatch, sqlite_db):
    monkeypatch.setattr(dr.dashboard_inspection, "start", lambda db, d: (False, 7))
    handler = _DummyHandler("/inspection/start")
    dr.handle_inspection_start(handler)
    assert handler.status == 409
    body = json.loads(handler.wfile.getvalue())
    assert body["started"] is False
    assert body["error"] == "inspection already running"
    assert body["total"] == 7


def test_handle_inspection_start_error(monkeypatch, sqlite_db):

    def boom(db, d):
        raise RuntimeError("db broken")
    monkeypatch.setattr(dr.dashboard_inspection, "start", boom)
    handler = _DummyHandler("/inspection/start")
    dr.handle_inspection_start(handler)
    assert handler.status == 500
    assert json.loads(handler.wfile.getvalue()) == {"success": False, "error": "db broken"}


def test_handle_inspection_status(monkeypatch, sqlite_db):
    handler = _DummyHandler("/inspection/status")
    assert dr.handle_inspection_status(handler) is True
    assert handler.status == 200
    assert "no-store" in handler.sent_headers["Cache-Control"]
    body = json.loads(handler.wfile.getvalue())
    for key in ("running", "total", "done", "suspect", "skipped", "error", "pending",
                "started_at", "finished_at", "failed"):
        assert key in body
    assert body["pending"] == 0


def _setup_inspected_detections(tmp_path, sqlite_db, coverages):
    cam_dir = tmp_path / "camera1"
    cam_dir.mkdir(parents=True, exist_ok=True)
    raws = [{"timestamp": f"2026-02-07T2{i}:00:00", "confidence": 0.9} for i in range(len(coverages))]
    (cam_dir / "detections.jsonl").write_text("".join(json.dumps(r) + "\n" for r in raws), encoding="utf-8")
    detection_store.sync_camera_from_jsonl("camera1", cam_dir, sqlite_db, dr._normalize_detection_record)
    ids = [dr._normalize_detection_record("camera1", cam_dir, r)["id"] for r in raws]
    for det_id, (coverage, suspect) in zip(ids, coverages):
        status = "ok" if coverage is not None else "error"
        detection_store.save_inspection(sqlite_db, det_id, status, coverage, suspect, "", "seg_clean_v1")
    return ids


def _auto_suspect(ids):
    handler = _DummyHandler("/detections")
    dr.handle_detections(handler)
    recent = {d["id"]: d for d in json.loads(handler.wfile.getvalue().decode("utf-8"))["recent"]}
    return [recent[i]["auto_suspect"] for i in ids]


def test_handle_detections_auto_suspect_follows_threshold(monkeypatch, tmp_path, sqlite_db):
    monkeypatch.setattr(dr, "DETECTIONS_DIR", str(tmp_path))
    # suspect 列は検査時の値。表示は coverage と今のしきい値で決まる
    ids = _setup_inspected_detections(tmp_path, sqlite_db, [(0.45, 1), (0.6, 0), (None, 0)])
    assert _auto_suspect(ids) == [True, False, False]
    dr.dashboard_inspection.save_suspect_below(str(tmp_path), 0.4)
    assert _auto_suspect(ids) == [False, False, False]
    dr.dashboard_inspection.save_suspect_below(str(tmp_path), 0.7)
    assert _auto_suspect(ids) == [True, True, False]


def test_handle_inspection_settings_get_default(monkeypatch, tmp_path, sqlite_db):
    monkeypatch.setattr(dr, "DETECTIONS_DIR", str(tmp_path))
    _setup_inspected_detections(tmp_path, sqlite_db, [(0.45, 1), (0.6, 0)])
    handler = _DummyHandler("/inspection/settings")
    assert dr.handle_inspection_settings_get(handler) is True
    assert handler.status == 200
    assert "no-store" in handler.sent_headers["Cache-Control"]
    assert json.loads(handler.wfile.getvalue()) == {
        "success": True, "suspect_below": 0.5, "default_suspect_below": 0.5,
        "suspect_count": {"unlabeled": 1, "all": 1},
    }


def test_handle_inspection_settings_post_saves(monkeypatch, tmp_path, sqlite_db):
    monkeypatch.setattr(dr, "DETECTIONS_DIR", str(tmp_path))
    _setup_inspected_detections(tmp_path, sqlite_db, [(0.45, 1), (0.6, 0)])
    handler = _DummyHandler("/inspection/settings", body=b'{"suspect_below": 0.65}')
    assert dr.handle_inspection_settings_post(handler) is True
    assert handler.status == 200
    body = json.loads(handler.wfile.getvalue())
    assert body["suspect_below"] == 0.65
    assert body["suspect_count"] == {"unlabeled": 2, "all": 2}
    saved = json.loads((tmp_path / "runtime_settings" / "inspection.json").read_text(encoding="utf-8"))
    assert saved == {"suspect_below": 0.65}


@pytest.mark.parametrize("body", [
    b'{"suspect_below": 1.5}', b'{"suspect_below": -0.1}', b'{"suspect_below": "0.3"}',
    b'{"suspect_below": true}', b'{"suspect_below": null}', b'{"suspect_below": NaN}',
    b'{"suspect_below": Infinity}', b'{}', b'[0.3]', b'0.3', b'not json', b'', b'\xff',
    b'{"suspect_below": 1' + b'0' * 400 + b'}',
])
def test_handle_inspection_settings_post_rejects(monkeypatch, tmp_path, sqlite_db, body):
    monkeypatch.setattr(dr, "DETECTIONS_DIR", str(tmp_path))
    dr.dashboard_inspection.save_suspect_below(str(tmp_path), 0.3)
    handler = _DummyHandler("/inspection/settings", body=body)
    assert dr.handle_inspection_settings_post(handler) is True
    assert handler.status == 400
    assert json.loads(handler.wfile.getvalue())["success"] is False
    assert dr.dashboard_inspection.load_suspect_below(str(tmp_path)) == 0.3


def test_handle_detections_mtime_follows_settings_file(monkeypatch, tmp_path):
    monkeypatch.setattr(dr, "DETECTIONS_DIR", str(tmp_path))
    db = tmp_path / "detections.db"
    db.write_bytes(b"")
    os.utime(db, (1000, 1000))
    settings_file = tmp_path / dr.dashboard_inspection.SETTINGS_FILE
    settings_file.parent.mkdir()
    settings_file.write_text('{"suspect_below": 0.4}', encoding="utf-8")
    os.utime(settings_file, (2000, 2000))
    handler = _DummyHandler("/detections_mtime")
    dr.handle_detections_mtime(handler)
    assert json.loads(handler.wfile.getvalue())["mtime"] == 2000


# --- AI判定 ---

_AI_KEY = "sk-ant-test-" + "y" * 30 + "z9z9"


def _ai_post(body):
    handler = _DummyHandler("/ai_judge/settings", body=json.dumps(body).encode("utf-8"))
    assert dr.handle_ai_judge_settings_post(handler) is True
    return handler


def _ai_setup_detections(tmp_path, sqlite_db, n=2):
    cam_dir = tmp_path / "camera1"
    cam_dir.mkdir(parents=True, exist_ok=True)
    raws = [{"timestamp": f"2026-02-07T2{i}:00:00", "confidence": 0.9} for i in range(n)]
    (cam_dir / "detections.jsonl").write_text("".join(json.dumps(r) + "\n" for r in raws), encoding="utf-8")
    detection_store.sync_camera_from_jsonl("camera1", cam_dir, sqlite_db, dr._normalize_detection_record)
    ids = [dr._normalize_detection_record("camera1", cam_dir, r)["id"] for r in raws]
    detection_store.save_ai_judgement(sqlite_db, {
        "detection_id": ids[0], "run_id": "2026-02-08T00:00:00", "status": "ok", "label": "plane",
        "confidence": 0.8, "reason": "<b>点線</b>", "detail": "", "model": "claude-haiku-5-5",
        "prompt_version": "v1", "input_tokens": 4000, "output_tokens": 300, "cost_usd": 0.00055,
        "judged_at": "2026-02-08T00:00:05",
    })
    return ids


def _ai_judge_of(ids):
    handler = _DummyHandler("/detections")
    dr.handle_detections(handler)
    recent = {d["id"]: d for d in json.loads(handler.wfile.getvalue().decode("utf-8"))["recent"]}
    return [recent[i]["ai_judge"] for i in ids]


def test_handle_ai_judge_start_started(monkeypatch, tmp_path, sqlite_db):
    monkeypatch.setattr(dr, "DETECTIONS_DIR", str(tmp_path))
    calls = []
    monkeypatch.setattr(dr.dashboard_ai_judge, "start",
                        lambda db, d: calls.append((db, d)) or (True, None, 5, "2026-12-21T21:05:03"))
    handler = _DummyHandler("/ai_judge/start")
    assert dr.handle_ai_judge_start(handler) is True
    assert handler.status == 200
    assert "no-store" in handler.sent_headers["Cache-Control"]
    assert json.loads(handler.wfile.getvalue()) == {
        "success": True, "started": True, "total": 5, "run_id": "2026-12-21T21:05:03"}
    assert calls == [(sqlite_db, str(tmp_path))]


@pytest.mark.parametrize("settings", [{"enabled": False, "api_key": _AI_KEY}, {"enabled": True}])
def test_handle_ai_judge_start_disabled_is_403(monkeypatch, tmp_path, sqlite_db, settings):
    # トグルがオフでも、キー未設定でも同じ 403
    monkeypatch.setattr(dr, "DETECTIONS_DIR", str(tmp_path))
    dr.dashboard_ai_judge.save_settings(str(tmp_path), settings)
    handler = _DummyHandler("/ai_judge/start")
    dr.handle_ai_judge_start(handler)
    assert handler.status == 403
    assert json.loads(handler.wfile.getvalue()) == {
        "success": False, "started": False, "error": "ai judge disabled"}


def test_handle_ai_judge_start_running_and_error(monkeypatch, sqlite_db):
    monkeypatch.setattr(dr.dashboard_ai_judge, "start", lambda db, d: (False, "running", 7, "r"))
    handler = _DummyHandler("/ai_judge/start")
    dr.handle_ai_judge_start(handler)
    assert handler.status == 409
    assert json.loads(handler.wfile.getvalue()) == {
        "success": False, "started": False, "error": "ai judge already running", "total": 7}

    def boom(db, d):
        raise RuntimeError("db broken")
    monkeypatch.setattr(dr.dashboard_ai_judge, "start", boom)
    handler = _DummyHandler("/ai_judge/start")
    dr.handle_ai_judge_start(handler)
    assert handler.status == 500
    assert json.loads(handler.wfile.getvalue()) == {"success": False, "error": "db broken"}


def test_handle_ai_judge_status_inactive(monkeypatch, tmp_path, sqlite_db):
    monkeypatch.setattr(dr, "DETECTIONS_DIR", str(tmp_path))
    _ai_setup_detections(tmp_path, sqlite_db)
    _ai_post({"enabled": True})
    handler = _DummyHandler("/ai_judge/status")
    assert dr.handle_ai_judge_status(handler) is True
    assert handler.status == 200
    body = json.loads(handler.wfile.getvalue())
    assert (body["active"], body["enabled"], body["api_key_set"]) == (False, True, False)
    assert (body["pending"], body["total_judged"], body["jpy_per_usd"]) == (1, 1, 150)
    assert body["total_cost_usd"] == pytest.approx(0.00055)
    for key in ("running", "run_id", "total", "done", "ok", "refused", "failed", "skipped",
                "run_input_tokens", "run_output_tokens", "run_cost_usd", "aborted", "started_at", "finished_at"):
        assert key in body


def test_handle_ai_judge_settings_get_hides_key(monkeypatch, tmp_path):
    monkeypatch.setattr(dr, "DETECTIONS_DIR", str(tmp_path))
    dr.dashboard_ai_judge.save_settings(str(tmp_path), {"api_key": _AI_KEY})
    handler = _DummyHandler("/ai_judge/settings")
    assert dr.handle_ai_judge_settings_get(handler) is True
    raw = handler.wfile.getvalue().decode("utf-8")
    assert _AI_KEY not in raw
    assert json.loads(raw) == {
        "success": True, "active": False, "enabled": False, "api_key_set": True, "api_key_hint": "…z9z9",
        "max_per_run": 50, "default_max_per_run": 50, "jpy_per_usd": 150, "default_jpy_per_usd": 150,
        "model": "claude-haiku-5-5",
        "price_usd_per_mtok": {"input": 0.10, "output": 0.50, "input_over_100k": 0.50, "output_over_100k": 2.50},
    }


def test_handle_ai_judge_settings_post(monkeypatch, tmp_path, sqlite_db, caplog):
    monkeypatch.setattr(dr, "DETECTIONS_DIR", str(tmp_path))
    with caplog.at_level("INFO", logger="dashboard_routes"):
        handler = _ai_post({"enabled": True, "max_per_run": 5, "jpy_per_usd": 148.5, "api_key": _AI_KEY})
    assert handler.status == 200
    raw = handler.wfile.getvalue().decode("utf-8")
    assert _AI_KEY not in raw
    body = json.loads(raw)
    assert (body["active"], body["max_per_run"], body["jpy_per_usd"], body["api_key_hint"]) == (True, 5, 148.5, "…z9z9")
    assert "api_key=set" in caplog.text
    assert _AI_KEY not in caplog.text
    # 空文字のキーは変えない。clear_api_key で消える（トグルはオンのまま、active は false）
    assert json.loads(_ai_post({"api_key": ""}).wfile.getvalue())["api_key_set"] is True
    body = json.loads(_ai_post({"clear_api_key": True}).wfile.getvalue())
    assert (body["api_key_set"], body["enabled"], body["active"]) == (False, True, False)


@pytest.mark.parametrize("body", [
    b'{"enabled": "true"}', b'{"max_per_run": 0}', b'{"jpy_per_usd": NaN}', b'{"api_key": "short"}',
    b'[1]', b'not json', b'', b'\xff',
])
def test_handle_ai_judge_settings_post_rejects(monkeypatch, tmp_path, sqlite_db, body):
    monkeypatch.setattr(dr, "DETECTIONS_DIR", str(tmp_path))
    handler = _DummyHandler("/ai_judge/settings", body=body)
    dr.handle_ai_judge_settings_post(handler)
    assert handler.status == 400
    assert json.loads(handler.wfile.getvalue())["success"] is False
    assert not (tmp_path / dr.dashboard_ai_judge.SETTINGS_FILE).exists()


def test_handle_ai_judge_runs(monkeypatch, tmp_path, sqlite_db):
    monkeypatch.setattr(dr, "DETECTIONS_DIR", str(tmp_path))
    _ai_setup_detections(tmp_path, sqlite_db)
    handler = _DummyHandler("/ai_judge/runs")
    assert dr.handle_ai_judge_runs(handler) is True
    body = json.loads(handler.wfile.getvalue())
    # オフでも返す
    assert body["success"] is True and body["jpy_per_usd"] == 150
    assert body["total"]["count"] == 1
    assert [r["run_id"] for r in body["runs"]] == ["2026-02-08T00:00:00"]


def test_handle_detections_ai_judge_follows_active(monkeypatch, tmp_path, sqlite_db):
    monkeypatch.setattr(dr, "DETECTIONS_DIR", str(tmp_path))
    ids = _ai_setup_detections(tmp_path, sqlite_db)
    assert _ai_judge_of(ids) == [None, None]
    _ai_post({"enabled": True, "api_key": _AI_KEY})
    judged, unjudged = _ai_judge_of(ids)
    assert unjudged is None
    assert judged == {"status": "ok", "label": "plane", "confidence": 0.8, "reason": "<b>点線</b>", "detail": "",
                      "input_tokens": 4000, "output_tokens": 300, "cost_usd": 0.00055}
    # キーを消すとトグルがオンでも出ない。入れ直すと戻る。オフでも行は消えない
    _ai_post({"clear_api_key": True})
    assert _ai_judge_of(ids) == [None, None]
    _ai_post({"api_key": _AI_KEY})
    assert _ai_judge_of(ids)[0]["label"] == "plane"
    _ai_post({"enabled": False})
    assert _ai_judge_of(ids) == [None, None]
    _ai_post({"enabled": True})
    assert _ai_judge_of(ids)[0]["label"] == "plane"


def test_handle_detections_manual_recording_has_no_ai_judge(monkeypatch, tmp_path):
    monkeypatch.setattr(dr, "DETECTIONS_DIR", str(tmp_path))
    dr.dashboard_ai_judge.save_settings(str(tmp_path), {"enabled": True, "api_key": _AI_KEY})
    manual_dir = tmp_path / "camera1" / "manual_recordings" / "camera1"
    manual_dir.mkdir(parents=True, exist_ok=True)
    (manual_dir / "manual_camera1_20260319_213000_90s.mp4").write_bytes(b"mp4")
    handler = _DummyHandler("/detections")
    dr.handle_detections(handler)
    assert json.loads(handler.wfile.getvalue().decode("utf-8"))["recent"][0]["ai_judge"] is None


@pytest.mark.parametrize("body", [{"api_key": _AI_KEY}, {"clear_api_key": True}, {"enabled": True}])
def test_handle_detections_mtime_follows_ai_judge_settings(monkeypatch, tmp_path, sqlite_db, body):
    monkeypatch.setattr(dr, "DETECTIONS_DIR", str(tmp_path))
    db = tmp_path / "detections.db"
    db.write_bytes(b"")
    os.utime(db, (1000, 1000))
    handler = _DummyHandler("/detections_mtime")
    dr.handle_detections_mtime(handler)
    assert json.loads(handler.wfile.getvalue())["mtime"] == 1000
    _ai_post(body)
    handler = _DummyHandler("/detections_mtime")
    dr.handle_detections_mtime(handler)
    assert json.loads(handler.wfile.getvalue())["mtime"] > 1000


@pytest.mark.parametrize("path", [
    "/image/runtime_settings/ai_judge_key",
    "/image/runtime_settings/ai_judge.json",
    "/image/./runtime_settings/ai_judge_key",
    "/image/camera1/../runtime_settings/ai_judge_key",
    "/image/camera1/%2E%2E/runtime_settings/ai_judge_key",
    "/image/runtime_settings/camera1.json",
    # 大文字小文字を区別しない FS（macOS）で同じディレクトリを指す書き方。区別する FS ではファイルが無く 404
    "/image/Runtime_Settings/ai_judge_key",
    "/image/RUNTIME_SETTINGS/ai_judge_key",
    "/image/runtime_%C5%BFettings/ai_judge_key",
    # シンボリックリンクで runtime_settings を指す
    "/image/camera1/link/ai_judge_key",
    "/image/camera1/k.jpg",
])
def test_handle_image_refuses_runtime_settings(monkeypatch, tmp_path, path):
    monkeypatch.setattr(dr, "DETECTIONS_DIR", str(tmp_path))
    (tmp_path / "camera1").mkdir()
    dr.dashboard_ai_judge.save_settings(str(tmp_path), {"api_key": _AI_KEY})
    (tmp_path / "runtime_settings" / "camera1.json").write_text("{}", encoding="utf-8")
    os.symlink("../runtime_settings", tmp_path / "camera1" / "link")
    os.symlink("../runtime_settings/ai_judge_key", tmp_path / "camera1" / "k.jpg")
    handler = _DummyHandler(path)
    assert dr.handle_image(handler) is True
    assert handler.status == 404
    assert handler.wfile.getvalue() == b""


def test_handle_image_refuses_runtime_settings_by_identity(monkeypatch, tmp_path):
    # runtime_settings 自体が別名のディレクトリへのリンクでも、名前に依らず実体で判定する
    monkeypatch.setattr(dr, "DETECTIONS_DIR", str(tmp_path))
    (tmp_path / "real_settings").mkdir()
    (tmp_path / "real_settings" / "ai_judge_key").write_text(_AI_KEY, encoding="utf-8")
    os.symlink("real_settings", tmp_path / "runtime_settings")
    handler = _DummyHandler("/image/real_settings/ai_judge_key")
    assert dr.handle_image(handler) is True
    assert handler.status == 404
    assert handler.wfile.getvalue() == b""
    # runtime_settings があっても、ほかのディレクトリの画像は返す
    (tmp_path / "camera1").mkdir()
    (tmp_path / "camera1" / "a.jpg").write_bytes(b"jpeg")
    handler = _DummyHandler("/image/camera1/a.jpg")
    dr.handle_image(handler)
    assert (handler.status, handler.wfile.getvalue()) == (200, b"jpeg")


def test_handle_image_serves_normal_image(monkeypatch, tmp_path):
    monkeypatch.setattr(dr, "DETECTIONS_DIR", str(tmp_path))
    (tmp_path / "camera1").mkdir()
    (tmp_path / "camera1" / "a.jpg").write_bytes(b"jpeg")
    handler = _DummyHandler("/image/camera1/a.jpg")
    dr.handle_image(handler)
    assert handler.status == 200
    assert handler.wfile.getvalue() == b"jpeg"
