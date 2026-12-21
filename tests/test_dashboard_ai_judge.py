"""dashboard_ai_judge（Claude Haiku 5.5 による AI判定）のテスト。実際の API は呼ばない。"""

import json
import logging
import os
import sqlite3
import threading
from types import SimpleNamespace

import anthropic
import httpx2
import pydantic
import pytest

import dashboard_ai_judge as aj
import detection_store

_REAL_ANTHROPIC = anthropic.Anthropic
KEY = "sk-ant-test-" + "x" * 30 + "a1b2"
_REQUEST = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")


def _status_error(cls, code, message="error"):
    return cls(message, response=httpx2.Response(code, request=_REQUEST), body=None)


def _response(stop_reason="end_turn", parsed=None, input_tokens=4000, output_tokens=300, text=None):
    """messages.create() の応答。parsed（AiJudgement）を渡すとその JSON を本文にする。"""
    if text is None:
        text = parsed.model_dump_json() if parsed is not None else ""
    content = [SimpleNamespace(type="text", text=text)] if text else []
    return SimpleNamespace(
        model="claude-haiku-5-5-20261101", stop_reason=stop_reason, content=content,
        usage=SimpleNamespace(input_tokens=input_tokens, output_tokens=output_tokens),
    )


def _parsed(label="plane", confidence=0.85, reason="点線状の光跡"):
    return aj.AiJudgement(label=label, confidence=confidence, reason=reason)


@pytest.fixture()
def env(tmp_path, monkeypatch):
    """検出 DB と画像の置き場を作り、キーを入れてオンにする。"""
    detections_dir = tmp_path / "detections"
    cam_dir = detections_dir / "cam1"
    cam_dir.mkdir(parents=True)
    db = str(detections_dir / "detections.db")
    detection_store.init_db(db)
    aj.save_settings(str(detections_dir), {"enabled": True, "api_key": KEY})
    clients = []
    monkeypatch.setattr(aj.anthropic, "Anthropic", lambda **kw: clients.append(kw) or SimpleNamespace())
    return {"dir": detections_dir, "cam_dir": cam_dir, "db": db, "clients": clients}


def _add_records(env, records):
    with open(env["cam_dir"] / "detections.jsonl", "w", encoding="utf-8") as f:
        for rec in records:
            f.write(json.dumps(rec) + "\n")

    def normalize(camera, cam_dir, raw):
        return {"id": raw["id"], "timestamp": raw["timestamp"],
                "composite_original_path": raw.get("composite_original_path", ""),
                "label": raw.get("label", "")}
    detection_store.sync_camera_from_jsonl("cam1", env["cam_dir"], env["db"], normalize)


def _make_image(env, name, data=b"\xff\xd8jpeg"):
    (env["cam_dir"] / name).write_bytes(data)
    return f"cam1/{name}"


def _record(env, det_id, day, **extra):
    return {"id": det_id, "timestamp": f"2024-01-{day:02d}T00:00:00",
            "composite_original_path": _make_image(env, f"{det_id}.jpg"), **extra}


def _run(env):
    result = aj.start(env["db"], str(env["dir"]))
    if aj._thread is not None:
        aj._thread.join(timeout=10)
    return result


def _rows(db):
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    rows = conn.execute("SELECT * FROM detection_ai_judgements").fetchall()
    conn.close()
    return {r["detection_id"]: dict(r) for r in rows}


def _status(env):
    return aj.get_status(env["db"], str(env["dir"]))


class TestCost:
    def test_threshold_boundary(self):
        assert aj.compute_cost_usd(100_000, 1_000_000) == pytest.approx(0.01 + 0.5)
        assert aj.compute_cost_usd(100_001, 1_000_000) == pytest.approx(100_001 * 0.5 / 1e6 + 2.5)

    def test_typical(self):
        assert aj.compute_cost_usd(4000, 300) == pytest.approx(0.00055)


class TestSettings:
    def test_defaults_when_missing(self, tmp_path):
        assert aj.load_settings(tmp_path) == {"enabled": False, "max_per_run": 50, "jpy_per_usd": 150}
        assert aj.load_api_key(tmp_path) is None

    def test_broken_file_uses_defaults(self, tmp_path):
        path = tmp_path / aj.SETTINGS_FILE
        path.parent.mkdir()
        path.write_text("{broken", encoding="utf-8")
        assert aj.load_settings(tmp_path)["max_per_run"] == 50
        path.write_text("[1]", encoding="utf-8")
        assert aj.load_settings(tmp_path)["enabled"] is False

    def test_invalid_item_falls_back_per_item(self, tmp_path):
        path = tmp_path / aj.SETTINGS_FILE
        path.parent.mkdir()
        path.write_text(json.dumps({"enabled": True, "max_per_run": 9999, "jpy_per_usd": 140}), encoding="utf-8")
        assert aj.load_settings(tmp_path) == {"enabled": True, "max_per_run": 50, "jpy_per_usd": 140.0}

    def test_partial_update(self, tmp_path):
        aj.save_settings(tmp_path, {"max_per_run": 5})
        aj.save_settings(tmp_path, {"jpy_per_usd": 155.5})
        assert aj.load_settings(tmp_path) == {"enabled": False, "max_per_run": 5, "jpy_per_usd": 155.5}

    @pytest.mark.parametrize("payload", [
        {"enabled": "true"}, {"enabled": 1}, {"max_per_run": 0}, {"max_per_run": 501}, {"max_per_run": True},
        {"max_per_run": "5"}, {"max_per_run": 5.0}, {"jpy_per_usd": 0.5}, {"jpy_per_usd": 1001},
        {"jpy_per_usd": "150"}, {"jpy_per_usd": True}, {"jpy_per_usd": float("nan")},
        {"jpy_per_usd": float("inf")}, {"jpy_per_usd": 10 ** 400}, {"api_key": 123},
        {"api_key": "short"}, {"api_key": "sk-ant has space " + "x" * 20}, {"api_key": "sk-ant-\u00e9" + "x" * 20},
        {"api_key": "x" * 301}, {"clear_api_key": "yes"}, {"clear_api_key": True, "api_key": KEY},
        [1], "x",
    ])
    def test_rejects_invalid(self, tmp_path, payload):
        aj.save_settings(tmp_path, {"max_per_run": 7})
        with pytest.raises(ValueError) as exc:
            aj.save_settings(tmp_path, payload)
        # 1つでも不正なら何も書かない。エラー文にキーの値を入れない
        assert aj.load_settings(tmp_path)["max_per_run"] == 7
        assert aj.load_api_key(tmp_path) is None
        assert KEY not in str(exc.value)

    def test_key_file_permissions_and_hint(self, tmp_path):
        aj.save_settings(tmp_path, {"api_key": "  " + KEY + "\n"})
        assert aj.load_api_key(tmp_path) == KEY
        assert os.stat(tmp_path / aj.KEY_FILE).st_mode & 0o777 == 0o600
        assert os.stat(tmp_path / aj.SETTINGS_FILE).st_mode & 0o777 == 0o644
        assert KEY not in (tmp_path / aj.SETTINGS_FILE).read_text(encoding="utf-8")
        assert aj.api_key_hint(KEY) == "…a1b2"
        assert aj.api_key_hint(None) == ""

    def test_empty_key_keeps_existing_and_clear_removes(self, tmp_path):
        aj.save_settings(tmp_path, {"api_key": KEY})
        aj.save_settings(tmp_path, {"api_key": "", "enabled": True})
        assert aj.load_api_key(tmp_path) == KEY
        aj.save_settings(tmp_path, {"clear_api_key": True})
        assert aj.load_api_key(tmp_path) is None
        # キーを消してもトグルの値は変えない
        assert aj.load_settings(tmp_path)["enabled"] is True

    def test_key_only_change_rewrites_settings_file(self, tmp_path):
        aj.save_settings(tmp_path, {})
        path = tmp_path / aj.SETTINGS_FILE
        os.utime(path, (1000, 1000))
        aj.save_settings(tmp_path, {"api_key": KEY})
        assert path.stat().st_mtime > 1000
        os.utime(path, (1000, 1000))
        aj.save_settings(tmp_path, {"clear_api_key": True})
        assert path.stat().st_mtime > 1000

    @pytest.mark.parametrize("enabled, key, expected", [
        (True, True, True), (True, False, False), (False, True, False), (False, False, False),
    ])
    def test_is_active(self, tmp_path, enabled, key, expected):
        payload = {"enabled": enabled}
        if key:
            payload["api_key"] = KEY
        aj.save_settings(tmp_path, payload)
        assert aj.is_active(tmp_path) is expected


class TestWorker:
    def test_ok_saves_result_and_cost(self, env, monkeypatch):
        _add_records(env, [_record(env, "a", 1, start_point=[10, 20], end_point=[300.4, 40.6])])
        calls = []

        def fake_call(client, image_b64, media_type, start, end):
            calls.append((image_b64, media_type, start, end))
            return _response(parsed=_parsed(confidence=1.7, reason="あ" * 300))
        monkeypatch.setattr(aj, "_call_claude", fake_call)

        started, reason, total, run_id = _run(env)
        assert (started, reason, total) == (True, None, 1)
        assert env["clients"] == [{"api_key": KEY, "timeout": 60.0}]
        assert calls[0][1:] == ("image/jpeg", [10, 20], [300.4, 40.6])
        row = _rows(env["db"])["a"]
        assert row["status"] == "ok" and row["label"] == "plane"
        assert row["confidence"] == 1.0
        assert len(row["reason"]) == 200
        assert (row["input_tokens"], row["output_tokens"]) == (4000, 300)
        assert row["cost_usd"] == pytest.approx(0.00055)
        assert row["model"] == "claude-haiku-5-5-20261101"
        assert row["prompt_version"] == aj.PROMPT_VERSION
        assert row["run_id"] == run_id
        assert detection_store.get_detection_by_id(env["db"], "a")["label"] == ""
        st = _status(env)
        assert (st["running"], st["done"], st["ok"], st["pending"], st["aborted"]) == (False, 1, 1, 0, None)
        assert st["run_cost_usd"] == pytest.approx(0.00055)
        assert st["total_cost_usd"] == pytest.approx(0.00055)
        assert (st["active"], st["enabled"], st["api_key_set"], st["jpy_per_usd"]) == (True, True, True, 150)

    def test_negative_confidence_clamped(self, env, monkeypatch):
        _add_records(env, [_record(env, "a", 1)])
        monkeypatch.setattr(aj, "_call_claude", lambda *a: _response(parsed=_parsed(confidence=-0.2)))
        _run(env)
        assert _rows(env["db"])["a"]["confidence"] == 0.0

    def test_refusal_saved_with_usage(self, env, monkeypatch):
        _add_records(env, [_record(env, "a", 1)])
        # refusal は本文の検証より先に見る（JSON でない拒否文が付いていても refused）
        monkeypatch.setattr(aj, "_call_claude",
                            lambda *a: _response("refusal", text="お答えできません", output_tokens=10))
        _run(env)
        row = _rows(env["db"])["a"]
        assert (row["status"], row["label"], row["input_tokens"]) == ("refused", None, 4000)
        assert row["cost_usd"] == pytest.approx(aj.compute_cost_usd(4000, 10))

    @pytest.mark.parametrize("stop_reason, text, detail", [
        ("max_tokens", '{"label": "met', "max_tokens"),
        ("end_turn", "", "invalid_output"),
        ("end_turn", '{"label": "met', "invalid_output"),
        ("end_turn", '{"label": "ufo", "confidence": 0.5, "reason": ""}', "invalid_output"),
    ])
    def test_failed_saved_with_usage(self, env, monkeypatch, stop_reason, text, detail):
        _add_records(env, [_record(env, "a", 1), _record(env, "b", 2)])
        monkeypatch.setattr(aj, "_call_claude", lambda *a: _response(stop_reason, text=text))
        _run(env)
        rows = _rows(env["db"])
        # 型に合わない応答でも止めずに次へ進み、usage の費用を記録する
        assert rows["a"]["status"] == rows["b"]["status"] == "failed"
        assert (rows["a"]["detail"], rows["a"]["input_tokens"], rows["a"]["output_tokens"]) == (detail, 4000, 300)
        assert rows["a"]["cost_usd"] == pytest.approx(aj.compute_cost_usd(4000, 300))

    @pytest.mark.parametrize("exc, aborted", [
        (lambda: _status_error(anthropic.AuthenticationError, 401), "authentication_error"),
        (lambda: _status_error(anthropic.PermissionDeniedError, 403), "permission_denied"),
        (lambda: _status_error(anthropic.RateLimitError, 429), "rate_limit"),
        # クレジット不足・モデルを使えないなどは件の問題ではないので、行を書かずに止める
        (lambda: _status_error(anthropic.PaymentRequiredError, 402), "api_error_402"),
        (lambda: _status_error(anthropic.NotFoundError, 404), "api_error_404"),
        (lambda: _status_error(anthropic.InternalServerError, 500), "server_error"),
        (lambda: _status_error(anthropic.APIStatusError, 529), "server_error"),
        (lambda: anthropic.APIConnectionError(request=_REQUEST), "connection_error"),
        (lambda: anthropic.APITimeoutError(request=_REQUEST), "connection_error"),
    ])
    def test_stopping_errors_write_no_row(self, env, monkeypatch, exc, aborted):
        _add_records(env, [_record(env, "a", 1), _record(env, "b", 2)])
        calls = []

        def fake_call(*a):
            calls.append(1)
            raise exc()
        monkeypatch.setattr(aj, "_call_claude", fake_call)
        _run(env)
        assert calls == [1]
        assert _rows(env["db"]) == {}
        st = _status(env)
        assert (st["aborted"], st["done"], st["pending"], st["running"]) == (aborted, 0, 2, False)
        assert detection_store.list_ai_unjudged(env["db"], 50)[0]["id"] == "b"

    @pytest.mark.parametrize("cls, code", [
        (anthropic.BadRequestError, 400), (anthropic.ContentTooLargeError, 413),
    ])
    def test_bad_request_is_failed_and_continues(self, env, monkeypatch, cls, code):
        _add_records(env, [_record(env, "a", 1), _record(env, "b", 2)])

        def fake_call(client, image_b64, *a):
            raise _status_error(cls, code, "bad")
        monkeypatch.setattr(aj, "_call_claude", fake_call)
        _run(env)
        rows = _rows(env["db"])
        assert rows["a"]["status"] == rows["b"]["status"] == "failed"
        assert rows["a"]["detail"].startswith(f"{cls.__name__} {code}")
        assert rows["a"]["cost_usd"] == 0
        assert _status(env)["aborted"] is None

    def test_skipped_cases(self, env, monkeypatch, tmp_path):
        outside = tmp_path / "outside.jpg"
        outside.write_bytes(b"x")
        os.symlink(outside, env["cam_dir"] / "link.jpg")
        _make_image(env, "big.jpg", b"x" * 7_500_001)
        _make_image(env, "c.gif")
        _add_records(env, [
            {"id": "empty", "timestamp": "2024-01-01T00:00:00", "composite_original_path": ""},
            {"id": "gone", "timestamp": "2024-01-02T00:00:00", "composite_original_path": "cam1/gone.jpg"},
            {"id": "dots", "timestamp": "2024-01-03T00:00:00", "composite_original_path": "../outside.jpg"},
            {"id": "link", "timestamp": "2024-01-04T00:00:00", "composite_original_path": "cam1/link.jpg"},
            {"id": "big", "timestamp": "2024-01-05T00:00:00", "composite_original_path": "cam1/big.jpg"},
            {"id": "gif", "timestamp": "2024-01-06T00:00:00", "composite_original_path": "cam1/c.gif"},
        ])
        monkeypatch.setattr(aj, "_call_claude", lambda *a: pytest.fail("should not call"))
        _run(env)
        rows = _rows(env["db"])
        assert {k: (v["status"], v["detail"], v["cost_usd"]) for k, v in rows.items()} == {
            "empty": ("skipped", "image_missing", 0), "gone": ("skipped", "image_missing", 0),
            "dots": ("skipped", "bad_path", 0), "link": ("skipped", "bad_path", 0),
            "big": ("skipped", "image_too_large", 0), "gif": ("skipped", "unsupported_type", 0),
        }
        assert _status(env)["skipped"] == 6

    def test_image_just_under_limit_is_sent(self, env, monkeypatch):
        # 7,500,000 バイトは base64 でちょうど 10,000,000 バイト
        _make_image(env, "edge.png", b"x" * 7_500_000)
        _add_records(env, [{"id": "edge", "timestamp": "2024-01-01T00:00:00",
                            "composite_original_path": "cam1/edge.png"}])
        seen = []
        monkeypatch.setattr(aj, "_call_claude",
                            lambda c, b64, mt, s, e: seen.append((len(b64), mt)) or _response(parsed=_parsed()))
        _run(env)
        assert seen == [(10_000_000, "image/png")]

    def test_max_per_run_and_newest_first(self, env, monkeypatch):
        aj.save_settings(str(env["dir"]), {"max_per_run": 2})
        _add_records(env, [_record(env, n, d) for n, d in (("old", 1), ("mid", 2), ("new", 3))])
        seen = []
        monkeypatch.setattr(aj, "_call_claude", lambda c, b64, *a: seen.append(b64) or _response(parsed=_parsed()))
        assert _run(env)[2] == 2
        assert set(_rows(env["db"])) == {"new", "mid"}
        assert _status(env)["pending"] == 1

    def test_labeled_deleted_and_judged_excluded(self, env, monkeypatch):
        _add_records(env, [
            _record(env, "lab", 1, label="detected"), _record(env, "del", 2), _record(env, "done", 3),
            _record(env, "new", 4),
        ])
        detection_store.soft_delete(env["db"], "del")
        detection_store.save_ai_judgement(env["db"], {
            **aj._result("ok", label="meteor", confidence=0.9), "detection_id": "done", "run_id": "r0",
            "prompt_version": "v0", "judged_at": "2024-01-01T00:00:00",
        })
        monkeypatch.setattr(aj, "_call_claude", lambda *a: _response(parsed=_parsed()))
        assert _run(env)[2] == 1
        assert set(_rows(env["db"])) == {"new", "done"}

    def test_disabled_cannot_start(self, env, monkeypatch):
        _add_records(env, [_record(env, "a", 1)])
        monkeypatch.setattr(aj, "_call_claude", lambda *a: pytest.fail("should not call"))
        aj.save_settings(str(env["dir"]), {"enabled": False})
        assert aj.start(env["db"], str(env["dir"])) == (False, "disabled", 0, None)
        # キー未設定ならトグルがオンでも開始しない
        aj.save_settings(str(env["dir"]), {"enabled": True, "clear_api_key": True})
        assert aj.start(env["db"], str(env["dir"])) == (False, "disabled", 0, None)
        assert _status(env)["active"] is False

    @pytest.mark.parametrize("payload", [{"enabled": False}, {"clear_api_key": True}])
    def test_disabling_mid_run_stops_after_current(self, env, monkeypatch, payload):
        _add_records(env, [_record(env, "a", 1), _record(env, "b", 2), _record(env, "c", 3)])
        entered = threading.Event()
        release = threading.Event()

        def blocking_call(*a):
            entered.set()
            release.wait(10)
            return _response(parsed=_parsed())
        monkeypatch.setattr(aj, "_call_claude", blocking_call)
        assert aj.start(env["db"], str(env["dir"]))[0] is True
        assert entered.wait(10)
        # 実行中の二重起動は断る
        assert aj.start(env["db"], str(env["dir"]))[:3] == (False, "running", 3)
        aj.save_settings(str(env["dir"]), payload)
        release.set()
        aj._thread.join(timeout=10)
        assert set(_rows(env["db"])) == {"c"}
        st = _status(env)
        assert (st["aborted"], st["done"], st["active"]) == ("disabled", 1, False)
        # オフにしても行は消えない
        assert detection_store.sum_ai_costs(env["db"])["count"] == 1

    def test_outer_exception_is_reported(self, env, monkeypatch, caplog):
        _add_records(env, [_record(env, "a", 1)])
        monkeypatch.setattr(aj, "_call_claude", lambda *a: _response(parsed=_parsed()))

        def boom(*a):
            raise sqlite3.OperationalError("database is locked")
        monkeypatch.setattr(aj.detection_store, "save_ai_judgement", boom)
        with caplog.at_level("ERROR", logger="dashboard_ai_judge"):
            _run(env)
        assert "ai judge aborted" in caplog.text
        st = _status(env)
        assert st["aborted"] == "OperationalError: database is locked"
        assert st["running"] is False and st["finished_at"]

    def test_key_not_in_logs_or_details(self, env, monkeypatch, caplog):
        _add_records(env, [_record(env, "a", 1), _record(env, "b", 2)])
        errors = iter([_status_error(anthropic.BadRequestError, 400, "bad"),
                       _status_error(anthropic.AuthenticationError, 401, "invalid x-api-key")])

        def fake_call(*a):
            raise next(errors)
        monkeypatch.setattr(aj, "_call_claude", fake_call)
        with caplog.at_level(logging.DEBUG):
            _run(env)
        assert KEY not in caplog.text
        assert all(KEY not in str(v) for row in _rows(env["db"]).values() for v in row.values())
        assert KEY not in json.dumps(_status(env))


class TestRealClient:
    """実際の SDK を httpx2 のモックトランスポートで動かし、送る内容と応答の読み取りを確かめる。"""

    def _client_factory(self, monkeypatch, handler):
        def factory(**kw):
            return _REAL_ANTHROPIC(**kw, http_client=httpx2.Client(transport=httpx2.MockTransport(handler)))
        monkeypatch.setattr(aj.anthropic, "Anthropic", factory)

    def test_request_and_parse(self, env, monkeypatch):
        _add_records(env, [_record(env, "a", 1, start_point=[10, 20], end_point=[300, 40])])
        sent = []

        def handler(request):
            sent.append((request.headers.get("authorization"), json.loads(request.content)))
            return httpx2.Response(200, json={
                "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-haiku-5-5",
                "content": [{"type": "text", "text": json.dumps(
                    {"label": "meteor", "confidence": 0.9, "reason": "途切れない直線"})}],
                "stop_reason": "end_turn", "stop_sequence": None,
                "usage": {"input_tokens": 3500, "output_tokens": 200},
            })
        self._client_factory(monkeypatch, handler)
        _run(env)
        key, body = sent[0]
        # SDK 2.x はキーを authorization ヘッダーで送る
        assert key == f"Bearer {KEY}"
        assert body["model"] == "claude-haiku-5-5"
        assert body["max_tokens"] == 4000
        assert body["output_config"]["effort"] == "low"
        assert body["output_config"]["format"] == {
            "type": "json_schema", "schema": anthropic.transform_schema(aj.AiJudgement)}
        assert "thinking" not in body
        image, text = body["messages"][0]["content"]
        assert image["source"]["media_type"] == "image/jpeg"
        assert "(10, 20)" in text["text"] and "(300, 40)" in text["text"]
        row = _rows(env["db"])["a"]
        assert (row["status"], row["label"], row["input_tokens"], row["output_tokens"]) == ("ok", "meteor", 3500, 200)

    @pytest.mark.parametrize("stop_reason, content, status, detail", [
        # 途中で切れた JSON・JSON でない拒否文・型に合わない JSON でも usage を記録する
        ("max_tokens", [{"type": "text", "text": '{"label": "met'}], "failed", "max_tokens"),
        ("refusal", [{"type": "text", "text": "お答えできません"}], "refused", "refusal"),
        ("refusal", [], "refused", "refusal"),
        ("end_turn", [{"type": "text", "text": '{"label": "met'}], "failed", "invalid_output"),
    ])
    def test_usage_recorded_for_unusable_output(self, env, monkeypatch, stop_reason, content, status, detail):
        _add_records(env, [_record(env, "a", 1)])

        def handler(request):
            return httpx2.Response(200, json={
                "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-haiku-5-5",
                "content": content, "stop_reason": stop_reason, "stop_sequence": None,
                "usage": {"input_tokens": 3500, "output_tokens": 4000},
            })
        self._client_factory(monkeypatch, handler)
        _run(env)
        row = _rows(env["db"])["a"]
        assert (row["status"], row["detail"], row["input_tokens"], row["output_tokens"]) == (
            status, detail, 3500, 4000)
        assert row["cost_usd"] == pytest.approx(aj.compute_cost_usd(3500, 4000))

    def test_thinking_block_before_text(self, env, monkeypatch):
        _add_records(env, [_record(env, "a", 1)])

        def handler(request):
            return httpx2.Response(200, json={
                "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-haiku-5-5",
                "content": [
                    {"type": "thinking", "thinking": "考え中", "signature": "sig"},
                    {"type": "text", "text": json.dumps({"label": "bird", "confidence": 0.6, "reason": "曲がる線"})},
                ],
                "stop_reason": "end_turn", "stop_sequence": None,
                "usage": {"input_tokens": 3500, "output_tokens": 500},
            })
        self._client_factory(monkeypatch, handler)
        _run(env)
        row = _rows(env["db"])["a"]
        assert (row["status"], row["label"], row["reason"]) == ("ok", "bird", "曲がる線")

    def test_401_stops_run(self, env, monkeypatch, caplog):
        _add_records(env, [_record(env, "a", 1)])

        def handler(request):
            return httpx2.Response(401, json={"type": "error", "error": {
                "type": "authentication_error", "message": "invalid x-api-key"}})
        self._client_factory(monkeypatch, handler)
        # DASHBOARD_LOG_LEVEL=DEBUG で SDK のログが出ても、キーは含まれない
        with caplog.at_level(logging.DEBUG):
            _run(env)
        assert _rows(env["db"]) == {}
        assert _status(env)["aborted"] == "authentication_error"
        assert "Request options" in caplog.text
        assert KEY not in caplog.text


def test_ai_judgement_schema_rejects_unknown_label():
    with pytest.raises(pydantic.ValidationError):
        aj.AiJudgement(label="ufo", confidence=0.5, reason="")
