"""dashboard_inspection（検出クリップの自動判定）のテスト。"""

import json
import threading

import cv2
import numpy as np
import pytest

import dashboard_inspection as insp
import detection_store

H, W = 120, 300
START, END = (50, 60), (250, 60)


def _blank(n=20, value=10, h=H, w=W):
    return [np.full((h, w), value, np.uint8) for _ in range(n)]


def _draw_streak(frames, start=START, end=END, first=6, parts=8):
    """線分を parts 等分し、first から1フレームに1区間ずつ描く。"""
    for i in range(parts):
        p0 = (round(start[0] + (end[0] - start[0]) * i / parts), round(start[1] + (end[1] - start[1]) * i / parts))
        p1 = (round(start[0] + (end[0] - start[0]) * (i + 1) / parts),
              round(start[1] + (end[1] - start[1]) * (i + 1) / parts))
        cv2.line(frames[first + i], p0, p1, 200, 2)
    return frames


def _coverage(frames, start=START, end=END):
    return insp.segment_clean_coverage(insp.compute_over(frames), start, end)


class TestJudgement:
    def test_single_streak(self):
        assert _coverage(_draw_streak(_blank())) >= 0.9

    def test_full_frame_noise(self):
        rng = np.random.default_rng(0)
        frames = [np.clip(100 + rng.integers(-40, 41, (H, W)), 0, 255).astype(np.uint8) for _ in range(20)]
        assert _coverage(frames) < 0.5

    def test_local_cloud_brightening(self):
        frames = _blank()
        for k in range(15, 19):
            frames[k][START[1] - 40:START[1] + 40, START[0]:END[0] + 1] += 50
        assert _coverage(frames) < 0.5

    def test_exposure_step(self):
        frames = _draw_streak(_blank())
        for k in range(10, 20):
            frames[k] = cv2.add(frames[k], 30)
        assert _coverage(frames) >= 0.9

    def test_persistent_pixels_removed(self):
        frames = _blank()
        for k in range(8):
            frames[k][START[1], 100:110] = 200
        over = insp.compute_over(frames)
        assert not over[:, START[1], 100:110].any()
        assert insp.segment_clean_coverage(over, START, END) < 0.5

    def test_osd_box_excluded_for_2560_width(self):
        start, end = (50, 35), (400, 35)
        frames = _draw_streak(_blank(h=200, w=1280), start, end)
        assert _coverage(frames, start, end) < 0.5

    def test_osd_box_kept_for_1920_width(self):
        start, end = (50, 35), (400, 35)
        frames = _draw_streak(_blank(h=200, w=960), start, end)
        assert _coverage(frames, start, end) >= 0.9

    def test_short_segment_returns_none(self):
        over = insp.compute_over(_blank())
        assert insp.segment_clean_coverage(over, (10, 10), (11, 11)) is None

    def test_control_lines_outside_frame(self):
        start, end = (0, 0), (W - 1, 0)
        frames = _draw_streak(_blank(), start, end)
        assert _coverage(frames, start, end) is not None


class TestInspectClip:
    def test_too_few_frames(self, monkeypatch):
        monkeypatch.setattr(insp, "read_frames", lambda p: (_blank(4), 25.0))
        res = insp.inspect_clip("x.mp4", [100, 120], [500, 120])
        assert (res["status"], res["detail"]) == ("skipped", "too_few_frames")

    def test_zero_fps(self, monkeypatch):
        monkeypatch.setattr(insp, "read_frames", lambda p: (_blank(), 0.0))
        assert insp.inspect_clip("x.mp4", [100, 120], [500, 120])["detail"] == "too_few_frames"

    @pytest.mark.parametrize("start", [None, [], [1, 2, 3]])
    def test_no_points(self, monkeypatch, start):
        monkeypatch.setattr(insp, "read_frames", lambda p: pytest.fail("should not read"))
        res = insp.inspect_clip("x.mp4", start, [500, 120])
        assert (res["status"], res["detail"]) == ("skipped", "no_points")

    def test_short_segment(self, monkeypatch):
        monkeypatch.setattr(insp, "read_frames", lambda p: (_blank(), 25.0))
        res = insp.inspect_clip("x.mp4", [100, 120], [102, 120])
        assert (res["status"], res["detail"]) == ("skipped", "short_segment")

    def test_streak_is_ok_and_not_suspect(self, monkeypatch):
        monkeypatch.setattr(insp, "read_frames", lambda p: (_draw_streak(_blank()), 25.0))
        # フル解像度の座標を渡す（半分にして判定する）
        res = insp.inspect_clip("x.mp4", [START[0] * 2, START[1] * 2], [END[0] * 2, END[1] * 2])
        assert res["status"] == "ok"
        assert res["coverage"] >= 0.9
        assert res["suspect"] == 0

    def test_noise_is_suspect(self, monkeypatch):
        rng = np.random.default_rng(1)
        frames = [np.clip(100 + rng.integers(-40, 41, (H, W)), 0, 255).astype(np.uint8) for _ in range(20)]
        monkeypatch.setattr(insp, "read_frames", lambda p: (frames, 25.0))
        res = insp.inspect_clip("x.mp4", [START[0] * 2, START[1] * 2], [END[0] * 2, END[1] * 2])
        assert res["status"] == "ok"
        assert res["suspect"] == 1

    @pytest.mark.parametrize("coverage, suspect", [(0.5, 0), (0.499, 1)])
    def test_threshold_boundary(self, monkeypatch, coverage, suspect):
        # 0.5 ちょうどは印を付けない（coverage < 0.5 のときだけ印）
        monkeypatch.setattr(insp, "read_frames", lambda p: (_blank(), 25.0))
        monkeypatch.setattr(insp, "segment_clean_coverage", lambda over, s, e: coverage)
        res = insp.inspect_clip("x.mp4", [100, 120], [500, 120])
        assert (res["status"], res["coverage"], res["suspect"]) == ("ok", coverage, suspect)


def test_read_frames_drops_duplicates(tmp_path):
    path = str(tmp_path / "clip.avi")
    writer = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"MJPG"), 10.0, (64, 64))
    if not writer.isOpened():
        pytest.skip("VideoWriter unavailable")
    for value in (0, 100, 200):
        for _ in range(3):
            writer.write(np.full((64, 64, 3), value, np.uint8))
    writer.release()
    frames, fps = insp.read_frames(path)
    if len(frames) != 3:
        pytest.skip(f"codec produced {len(frames)} unique frames")
    assert fps > 0
    assert frames[0].shape == (32, 32)


class TestInDetectionWindow:
    def test_disabled_window_never_blocks(self, monkeypatch):
        monkeypatch.setenv("ENABLE_TIME_WINDOW", "false")
        monkeypatch.setattr(insp, "is_detection_active", lambda *a: pytest.fail("should not be called"))
        assert insp.in_detection_window() is False

    def test_uses_env_location(self, monkeypatch):
        calls = []
        monkeypatch.setenv("ENABLE_TIME_WINDOW", "true")
        monkeypatch.setenv("LATITUDE", "40.0")
        monkeypatch.setenv("LONGITUDE", "140.0")
        monkeypatch.setenv("TIMEZONE", "Asia/Tokyo")
        monkeypatch.setattr(insp, "is_detection_active", lambda *a: calls.append(a) or (True, None, None))
        assert insp.in_detection_window() is True
        assert calls == [(40.0, 140.0, "Asia/Tokyo")]


@pytest.fixture()
def env(tmp_path, monkeypatch):
    """検出 DB とクリップの置き場を作り、nice・休止・時間帯判定を差し替える。"""
    detections_dir = tmp_path / "detections"
    cam_dir = detections_dir / "cam1"
    cam_dir.mkdir(parents=True)
    db = str(detections_dir / "detections.db")
    detection_store.init_db(db)
    nice_calls = []
    monkeypatch.setattr(insp.os, "nice", lambda n: nice_calls.append(n))
    monkeypatch.setattr(insp.time, "sleep", lambda s: None)
    monkeypatch.setattr(insp, "in_detection_window", lambda: False)
    return {"dir": detections_dir, "cam_dir": cam_dir, "db": db, "nice": nice_calls}


def _add_records(env, records):
    with open(env["cam_dir"] / "detections.jsonl", "w", encoding="utf-8") as f:
        for rec in records:
            f.write(json.dumps(rec) + "\n")

    def normalize(camera, cam_dir, raw):
        return {"id": raw["id"], "timestamp": raw["timestamp"], "clip_path": raw.get("clip_path", ""),
                "label": raw.get("label", "")}
    detection_store.sync_camera_from_jsonl("cam1", env["cam_dir"], env["db"], normalize)


def _make_clip(env, name):
    (env["cam_dir"] / name).write_bytes(b"x")
    return f"cam1/{name}"


def _run(env):
    started, total = insp.start(env["db"], str(env["dir"]))
    insp._thread.join(timeout=10)
    return started, total


def _rows(db):
    import sqlite3
    conn = sqlite3.connect(db)
    rows = conn.execute("SELECT detection_id, status, coverage, suspect, detail, algo_version"
                        " FROM detection_inspections").fetchall()
    conn.close()
    return {r[0]: r[1:] for r in rows}


class TestWorker:
    def test_saves_results_and_counts(self, env, monkeypatch):
        _add_records(env, [
            {"id": "a", "timestamp": "2024-01-01T00:00:00", "clip_path": _make_clip(env, "a.mp4"),
             "start_point": [1, 2], "end_point": [100, 2]},
            {"id": "b", "timestamp": "2024-01-02T00:00:00", "clip_path": _make_clip(env, "b.mp4"),
             "start_point": [1, 2], "end_point": [100, 2]},
            {"id": "c", "timestamp": "2024-01-03T00:00:00", "clip_path": _make_clip(env, "c.mp4")},
            {"id": "m", "timestamp": "2024-01-03T00:00:00", "label": "detected"},
        ])
        results = {
            "a.mp4": {"status": "ok", "coverage": 0.2, "suspect": 1, "detail": ""},
            "b.mp4": {"status": "ok", "coverage": 0.9, "suspect": 0, "detail": ""},
            "c.mp4": {"status": "skipped", "coverage": None, "suspect": 0, "detail": "no_points"},
        }
        seen = []

        def fake_inspect(path, start, end):
            seen.append((path.name, start, end))
            return results[path.name]
        monkeypatch.setattr(insp, "inspect_clip", fake_inspect)

        assert _run(env) == (True, 3)
        assert [s[0] for s in seen] == ["c.mp4", "b.mp4", "a.mp4"]
        assert seen[2][1:] == ([1, 2], [100, 2])
        assert env["nice"] == [19]
        rows = _rows(env["db"])
        assert rows["a"] == ("ok", 0.2, 1, "", "seg_clean_v1")
        assert rows["c"][0] == "skipped"
        assert "m" not in rows
        assert detection_store.get_detection_by_id(env["db"], "a")["label"] == ""
        status = insp.get_status(env["db"])
        assert (status["running"], status["total"], status["done"], status["suspect"],
                status["skipped"], status["error"], status["pending"]) == (False, 3, 3, 1, 1, 0, 0)
        assert status["finished_at"] and status["stopped_by_window"] is False
        assert status["in_detection_window"] is False

    def test_exception_becomes_error_and_continues(self, env, monkeypatch):
        _add_records(env, [
            {"id": "a", "timestamp": "2024-01-01T00:00:00", "clip_path": _make_clip(env, "a.mp4")},
            {"id": "b", "timestamp": "2024-01-02T00:00:00", "clip_path": _make_clip(env, "b.mp4")},
        ])

        def fake_inspect(path, start, end):
            if path.name == "b.mp4":
                raise RuntimeError("decode failed")
            return {"status": "ok", "coverage": 0.8, "suspect": 0, "detail": ""}
        monkeypatch.setattr(insp, "inspect_clip", fake_inspect)
        _run(env)
        rows = _rows(env["db"])
        assert rows["b"][0] == "error"
        assert rows["b"][3] == "RuntimeError: decode failed"
        assert rows["a"][0] == "ok"
        assert insp.get_status(env["db"])["error"] == 1

    def test_bad_path_and_missing_clip(self, env, monkeypatch):
        _add_records(env, [
            {"id": "bad", "timestamp": "2024-01-01T00:00:00", "clip_path": "../../etc/passwd"},
            {"id": "gone", "timestamp": "2024-01-02T00:00:00", "clip_path": "cam1/gone.mp4"},
            {"id": "empty", "timestamp": "2024-01-03T00:00:00", "clip_path": ""},
        ])
        monkeypatch.setattr(insp, "inspect_clip", lambda *a: pytest.fail("should not open"))
        _run(env)
        rows = _rows(env["db"])
        assert rows["bad"][0] == "skipped" and rows["bad"][3] == "bad_path"
        assert rows["gone"][0] == "skipped" and rows["gone"][3] == "clip_missing"
        assert rows["empty"][0] == "skipped" and rows["empty"][3] == "clip_missing"

    def test_second_start_while_running_is_refused(self, env, monkeypatch):
        _add_records(env, [{"id": "a", "timestamp": "2024-01-01T00:00:00", "clip_path": _make_clip(env, "a.mp4")}])
        release = threading.Event()

        def blocking_inspect(path, start, end):
            release.wait(10)
            return {"status": "ok", "coverage": 0.9, "suspect": 0, "detail": ""}
        monkeypatch.setattr(insp, "inspect_clip", blocking_inspect)
        assert insp.start(env["db"], str(env["dir"])) == (True, 1)
        assert insp.start(env["db"], str(env["dir"])) == (False, 1)
        assert insp.get_status(env["db"])["running"] is True
        release.set()
        insp._thread.join(timeout=10)
        assert insp.get_status(env["db"])["running"] is False

    def test_already_inspected_is_not_reinspected(self, env, monkeypatch):
        _add_records(env, [{"id": "a", "timestamp": "2024-01-01T00:00:00", "clip_path": _make_clip(env, "a.mp4")}])
        detection_store.save_inspection(env["db"], "a", "error", None, 0, "x", "seg_clean_v1")
        monkeypatch.setattr(insp, "inspect_clip", lambda *a: pytest.fail("should not inspect"))
        assert _run(env) == (True, 0)

    def test_stops_when_detection_window_starts(self, env, monkeypatch):
        _add_records(env, [
            {"id": "a", "timestamp": "2024-01-01T00:00:00", "clip_path": _make_clip(env, "a.mp4")},
            {"id": "b", "timestamp": "2024-01-02T00:00:00", "clip_path": _make_clip(env, "b.mp4")},
        ])
        answers = iter([False, True])
        monkeypatch.setattr(insp, "in_detection_window", lambda: next(answers, True))
        monkeypatch.setattr(insp, "inspect_clip",
                            lambda *a: {"status": "ok", "coverage": 0.9, "suspect": 0, "detail": ""})
        _run(env)
        assert list(_rows(env["db"])) == ["b"]
        status = insp.get_status(env["db"])
        assert status["running"] is False
        assert status["stopped_by_window"] is True
        assert (status["done"], status["pending"]) == (1, 1)

    @pytest.mark.parametrize("where", ["window", "save"])
    def test_outer_exception_is_logged_and_reported(self, env, monkeypatch, caplog, where):
        _add_records(env, [{"id": "a", "timestamp": "2024-01-01T00:00:00", "clip_path": _make_clip(env, "a.mp4")}])
        monkeypatch.setattr(insp, "inspect_clip",
                            lambda *a: {"status": "ok", "coverage": 0.9, "suspect": 0, "detail": ""})

        calls = []

        def boom(*a):
            # 1回目（ワーカー内）だけ失敗させ、get_status からの呼び出しは通す
            calls.append(a)
            if len(calls) == 1:
                raise ValueError("could not convert string to float: 'abc'")
            return False
        if where == "window":
            monkeypatch.setattr(insp, "in_detection_window", boom)
        else:
            monkeypatch.setattr(insp.detection_store, "save_inspection", boom)
        with caplog.at_level("ERROR", logger="dashboard_inspection"):
            _run(env)
        assert "inspection aborted" in caplog.text
        status = insp.get_status(env["db"])
        assert status["running"] is False
        assert status["failed"] == "ValueError: could not convert string to float: 'abc'"
        assert status["finished_at"]

        # 次の開始はでき、失敗の表示は消える
        monkeypatch.undo()
        monkeypatch.setattr(insp.os, "nice", lambda n: None)
        monkeypatch.setattr(insp.time, "sleep", lambda s: None)
        monkeypatch.setattr(insp, "in_detection_window", lambda: False)
        monkeypatch.setattr(insp, "inspect_clip",
                            lambda *a: {"status": "ok", "coverage": 0.9, "suspect": 0, "detail": ""})
        assert _run(env) == (True, 1)
        status = insp.get_status(env["db"])
        assert status["failed"] is None
        assert status["done"] == 1

    def test_warns_when_astro_utils_missing(self, env, monkeypatch, caplog):
        monkeypatch.setattr(insp, "is_detection_active", None)
        monkeypatch.setattr(insp, "inspect_clip", lambda *a: pytest.fail("should not inspect"))
        with caplog.at_level("WARNING", logger="dashboard_inspection"):
            assert _run(env) == (True, 0)
        assert "astro_utils を読み込めない" in caplog.text
