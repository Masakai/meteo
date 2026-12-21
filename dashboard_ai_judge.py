"""検出画像（比較明合成）の AI判定（Claude Haiku 5.5）。

dashboard_inspection.py と同じ形で、daemon スレッド1本で未判定の検出を順に判定する。
結果は detection_ai_judgements に1件1行で保存し、更新・削除しない（費用の記録を残すため）。
有効かどうかは is_active()（トグルがオン かつ APIキー設定済み）だけで決める。
"""

import base64
import json
import logging
import math
import os
import tempfile
import threading
from datetime import datetime
from pathlib import Path
from typing import Literal

import anthropic
import pydantic

import detection_store

logger = logging.getLogger(__name__)

MODEL = "claude-haiku-5-5"
PROMPT_VERSION = "v2"
MAX_TOKENS = 4000
REQUEST_TIMEOUT = 60.0
# 単価（USD / 1M トークン）。入力が 100K トークンを超える呼び出しは高い単価になる
PRICE_THRESHOLD_TOKENS = 100_000
PRICE_INPUT = 0.10
PRICE_OUTPUT = 0.50
PRICE_INPUT_OVER = 0.50
PRICE_OUTPUT_OVER = 2.50
# Claude API の画像1枚の上限は base64 にした後で 10MB
MAX_IMAGE_BASE64_BYTES = 10_000_000
MEDIA_TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png"}

DEFAULT_ENABLED = False
DEFAULT_MAX_PER_RUN = 50
DEFAULT_JPY_PER_USD = 150
# DETECTIONS_DIR からの相対パス。キーは 0600 の別ファイルにする（ai_judge.json はホストから読めるよう 0644）
SETTINGS_FILE = Path("runtime_settings") / "ai_judge.json"
KEY_FILE = Path("runtime_settings") / "ai_judge_key"

SYSTEM_PROMPT = """あなたは流星観測カメラの検出画像を分類する担当です。
画像は、夜空に向けた固定カメラの映像のうち、検出区間の全フレームを比較明合成したものです。動く光は線として写ります。
写っている光跡を次のどれか1つに分類してください。

- meteor: 流星。短時間に現れる1本の直線。端に向かって細く・暗くなることが多い。明るい流星は画面を長く横切ることがあるので、長さだけで流星を否定しない。薄い雲の向こうを通ると、雲の濃淡に合わせて光跡が不規則に途切れたり明るさが変わったりする
- plane: 飛行機。航行灯の点滅による点線・破線で、点や線分の間隔と長さがほぼそろっている（規則的な繰り返し）。平行な2本以上の線になることもある
- bird: 鳥・コウモリ。暗い影や、不規則に曲がる線、太さや明るさがまだらな線
- contrail: 飛行機雲そのもの（白く幅のある帯状の雲）。点線・破線の光跡は飛行機雲ではない
- other: 虫、雲、地上の光、ノイズ、何も写っていないものなど

点線・破線に見えるときは、途切れ方を見てください。点や線分の間隔と長さがそろっていれば plane です。間隔や長さがばらばらで、光跡の上に雲がかかっていれば、雲越しの meteor を考えてください。
過去の調査では「飛行機雲」に見えた誤検出の多くは航行灯の光跡でした。規則的な点線・破線は contrail ではなく plane としてください。
confidence は判定の確からしさを 0〜1 で、reason は判断の根拠を日本語で1〜2文で答えてください。"""


class AiJudgement(pydantic.BaseModel):
    label: Literal["meteor", "plane", "bird", "contrail", "other"]
    confidence: float
    reason: str


# --- 設定 ---

def _validate_enabled(value):
    if not isinstance(value, bool):
        raise ValueError("enabled must be true or false")
    return value


def _validate_max_per_run(value):
    # bool は int の派生なので明示的に弾く
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 500:
        raise ValueError("max_per_run must be an integer between 1 and 500")
    return value


def _validate_jpy_per_usd(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("jpy_per_usd must be a number")
    try:
        value = float(value)
    except OverflowError:
        # float に収まらない巨大な整数（OverflowError は ValueError の派生ではない）
        raise ValueError("jpy_per_usd must be between 1 and 1000")
    if not math.isfinite(value) or not 1.0 <= value <= 1000.0:
        raise ValueError("jpy_per_usd must be between 1 and 1000")
    return value


def _validate_api_key(value):
    """strip したキーを返す。空文字は None（変更しない）。エラー文にキーの値を入れない。"""
    if not isinstance(value, str):
        raise ValueError("api_key must be a string")
    value = value.strip()
    if not value:
        return None
    if not 20 <= len(value) <= 300 or not all(33 <= ord(c) <= 126 for c in value):
        raise ValueError("api_key must be 20-300 printable ASCII characters without spaces")
    return value


_VALIDATORS = {
    "enabled": (_validate_enabled, DEFAULT_ENABLED),
    "max_per_run": (_validate_max_per_run, DEFAULT_MAX_PER_RUN),
    "jpy_per_usd": (_validate_jpy_per_usd, DEFAULT_JPY_PER_USD),
}


def load_settings(detections_dir):
    """保存済みの設定を返す。ファイルが無い・壊れている・範囲外の項目は既定値。"""
    path = Path(detections_dir) / SETTINGS_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        data = {}
    except (OSError, ValueError):
        logger.warning("ai judge: invalid settings file, using defaults: %s", path)
        data = {}
    if not isinstance(data, dict):
        logger.warning("ai judge: invalid settings file, using defaults: %s", path)
        data = {}
    settings = {}
    for name, (validate, default) in _VALIDATORS.items():
        try:
            settings[name] = validate(data[name])
        except KeyError:
            settings[name] = default
        except ValueError:
            logger.warning("ai judge: invalid %s in settings file, using default", name)
            settings[name] = default
    return settings


def _write_file(path, text, mode):
    """一時ファイルに書いてから置き換える。mode が None なら mkstemp の 0600 のまま。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        if mode is not None:
            os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def load_api_key(detections_dir):
    """保存済みのキーを返す。無い・形式が不正なら None。"""
    path = Path(detections_dir) / KEY_FILE
    try:
        return _validate_api_key(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        logger.warning("ai judge: invalid api key file: %s", path)
        return None


def save_api_key(detections_dir, value):
    _write_file(Path(detections_dir) / KEY_FILE, value, None)


def clear_api_key(detections_dir):
    (Path(detections_dir) / KEY_FILE).unlink(missing_ok=True)


def save_settings(detections_dir, payload):
    """部分更新して保存し、保存後の設定を返す。

    検証はすべての項目を先に行い、1つでも不正なら何も書かずに ValueError。
    キーだけの変更でも ai_judge.json を書き直す（/detections_mtime で一覧に取り直させるため）。
    """
    if not isinstance(payload, dict):
        raise ValueError("payload must be an object")
    settings = load_settings(detections_dir)
    for name, (validate, _default) in _VALIDATORS.items():
        if name in payload:
            settings[name] = validate(payload[name])
    new_key = _validate_api_key(payload["api_key"]) if "api_key" in payload else None
    clear = payload.get("clear_api_key", False)
    if not isinstance(clear, bool):
        raise ValueError("clear_api_key must be true or false")
    if clear and new_key is not None:
        raise ValueError("api_key and clear_api_key cannot be used together")

    if clear:
        clear_api_key(detections_dir)
    elif new_key is not None:
        save_api_key(detections_dir, new_key)
    _write_file(Path(detections_dir) / SETTINGS_FILE, json.dumps(settings), 0o644)
    return settings


def is_active(detections_dir):
    """AI判定が有効か。トグルがオン かつ APIキー設定済みのときだけ True。"""
    return load_settings(detections_dir)["enabled"] and load_api_key(detections_dir) is not None


def api_key_hint(key):
    return f"…{key[-4:]}" if key else ""


# --- 判定 ---

def compute_cost_usd(input_tokens, output_tokens):
    if input_tokens > PRICE_THRESHOLD_TOKENS:
        price_in, price_out = PRICE_INPUT_OVER, PRICE_OUTPUT_OVER
    else:
        price_in, price_out = PRICE_INPUT, PRICE_OUTPUT
    return input_tokens * price_in / 1e6 + output_tokens * price_out / 1e6


def _call_claude(client, image_b64, media_type, start_point, end_point):
    text = "この画像に写っている光跡を分類してください。"
    points = [start_point, end_point]
    if all(isinstance(p, list) and len(p) == 2 and all(isinstance(v, (int, float)) for v in p) for p in points):
        text += f"検出の軌跡は始点 ({start_point[0]:.0f}, {start_point[1]:.0f}) から終点 ({end_point[0]:.0f}, {end_point[1]:.0f}) 付近です。"
    # parse() は stop_reason を見る前に JSON を検証して例外を上げ usage を取れないので、create() で受けて自前で検証する
    return client.messages.create(
        model=MODEL,
        max_tokens=MAX_TOKENS,
        output_config={
            "effort": "low",
            "format": {"type": "json_schema", "schema": anthropic.transform_schema(AiJudgement)},
        },
        system=SYSTEM_PROMPT,
        messages=[{
            "role": "user",
            "content": [
                {"type": "image", "source": {"type": "base64", "media_type": media_type, "data": image_b64}},
                {"type": "text", "text": text},
            ],
        }],
    )


def _result(status, *, label=None, confidence=None, reason="", detail="", model=MODEL,
            input_tokens=0, output_tokens=0):
    return {
        "status": status, "label": label, "confidence": confidence, "reason": reason, "detail": detail,
        "model": model, "input_tokens": input_tokens, "output_tokens": output_tokens,
        "cost_usd": compute_cost_usd(input_tokens, output_tokens),
    }


def _judge_target(client, detections_root, target):
    """1件を判定して保存する内容を返す。実行を止めるべき API の例外はそのまま上げる。"""
    rel = target.get("composite_original_path")
    if not rel:
        return _result("skipped", detail="image_missing")
    abs_path = (detections_root / rel).resolve()
    if detections_root not in abs_path.parents:
        return _result("skipped", detail="bad_path")
    if not abs_path.is_file():
        return _result("skipped", detail="image_missing")
    media_type = MEDIA_TYPES.get(abs_path.suffix.lower())
    if media_type is None:
        return _result("skipped", detail="unsupported_type")
    if (abs_path.stat().st_size + 2) // 3 * 4 > MAX_IMAGE_BASE64_BYTES:
        return _result("skipped", detail="image_too_large")
    image_b64 = base64.standard_b64encode(abs_path.read_bytes()).decode("ascii")
    raw = json.loads(target.get("raw_json") or "{}")
    response = _call_claude(client, image_b64, media_type, raw.get("start_point"), raw.get("end_point"))

    tokens = {"model": response.model, "input_tokens": response.usage.input_tokens,
              "output_tokens": response.usage.output_tokens}
    if response.stop_reason == "refusal":
        return _result("refused", detail="refusal", **tokens)
    if response.stop_reason == "max_tokens":
        return _result("failed", detail="max_tokens", **tokens)
    text = next((b.text for b in response.content if b.type == "text"), "")
    try:
        parsed = AiJudgement.model_validate_json(text)
    except pydantic.ValidationError:
        return _result("failed", detail="invalid_output", **tokens)
    return _result(
        "ok", label=parsed.label, confidence=min(max(float(parsed.confidence), 0.0), 1.0),
        reason=parsed.reason[:200], **tokens,
    )


_lock = threading.Lock()
_thread = None
_state = {
    "running": False, "run_id": None, "total": 0, "done": 0,
    "ok": 0, "refused": 0, "failed": 0, "skipped": 0,
    "run_input_tokens": 0, "run_output_tokens": 0, "run_cost_usd": 0.0,
    "aborted": None, "started_at": None, "finished_at": None,
}


def start(db_path, detections_dir):
    """AI判定を開始する。戻り値は (started, reason, total, run_id)。reason は "running" / "disabled" / None。"""
    global _thread
    with _lock:
        if _thread is not None and _thread.is_alive():
            return False, "running", _state["total"], _state["run_id"]
        if not is_active(detections_dir):
            return False, "disabled", 0, None
        settings = load_settings(detections_dir)
        api_key = load_api_key(detections_dir)
        targets = detection_store.list_ai_unjudged(db_path, settings["max_per_run"])
        run_id = datetime.now().isoformat(timespec="seconds")
        _state.update({
            "running": True, "run_id": run_id, "total": len(targets), "done": 0,
            "ok": 0, "refused": 0, "failed": 0, "skipped": 0,
            "run_input_tokens": 0, "run_output_tokens": 0, "run_cost_usd": 0.0,
            "aborted": None, "started_at": run_id, "finished_at": None,
        })
        _thread = threading.Thread(
            target=_worker, args=(db_path, detections_dir, targets, api_key, run_id),
            name="detection-ai-judge", daemon=True,
        )
        _thread.start()
        return True, None, len(targets), run_id


def _worker(db_path, detections_dir, targets, api_key, run_id):
    detections_root = Path(detections_dir).resolve()
    logger.info("ai judge started: run_id=%s targets=%d", run_id, len(targets))
    aborted = None
    try:
        client = anthropic.Anthropic(api_key=api_key, timeout=REQUEST_TIMEOUT)
        for target in targets:
            if not is_active(detections_dir):
                aborted = "disabled"
                break
            # 例外の順: 前の4つは APIStatusError の派生なので先に書く。SDK が既定で2回リトライした後の例外
            try:
                res = _judge_target(client, detections_root, target)
            except anthropic.AuthenticationError:
                aborted = "authentication_error"
            except anthropic.PermissionDeniedError:
                aborted = "permission_denied"
            except anthropic.RateLimitError:
                aborted = "rate_limit"
            except (anthropic.BadRequestError, anthropic.ContentTooLargeError) as e:
                # 400・413 はその件の問題。行を書いて次へ進む
                res = _result("failed", detail=f"{type(e).__name__} {e.status_code}: {e.api_message or ''}"[:200])
            except anthropic.APIStatusError as e:
                # 402（クレジット不足）・404（モデルを使えない）など、件に依らないものは止める
                aborted = "server_error" if e.status_code >= 500 else f"api_error_{e.status_code}"
            except anthropic.APIConnectionError:
                aborted = "connection_error"
            if aborted:
                break
            detection_store.save_ai_judgement(db_path, {
                **res, "detection_id": target["id"], "run_id": run_id, "prompt_version": PROMPT_VERSION,
                "judged_at": datetime.now().isoformat(timespec="seconds"),
            })
            with _lock:
                _state["done"] += 1
                _state[res["status"]] += 1
                _state["run_input_tokens"] += res["input_tokens"]
                _state["run_output_tokens"] += res["output_tokens"]
                _state["run_cost_usd"] += res["cost_usd"]
    except Exception as e:
        # 保存の失敗（database is locked など）で止まった理由を残す
        logger.exception("ai judge aborted")
        aborted = f"{type(e).__name__}: {e}"[:200]
    finally:
        with _lock:
            _state["running"] = False
            _state["aborted"] = aborted
            _state["finished_at"] = datetime.now().isoformat(timespec="seconds")
        if aborted:
            logger.warning("ai judge stopped: run_id=%s aborted=%s", run_id, aborted)
        logger.info("ai judge finished: %s", _state)


def get_status(db_path, detections_dir):
    with _lock:
        status = dict(_state)
    settings = load_settings(detections_dir)
    api_key_set = load_api_key(detections_dir) is not None
    totals = detection_store.sum_ai_costs(db_path)
    status.update({
        "active": is_active(detections_dir),
        "enabled": settings["enabled"],
        "api_key_set": api_key_set,
        "pending": detection_store.count_ai_unjudged(db_path),
        "total_cost_usd": totals["cost_usd"],
        "total_judged": totals["count"],
        "jpy_per_usd": settings["jpy_per_usd"],
    })
    return status
