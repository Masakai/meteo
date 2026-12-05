"""検出クリップのオフライン検査（自動判定：流星でないかも）。

判定は scripts/analyze_track_features.py の read_frames / blobs_per_frame / segment_clean_coverage
から移植した。数値処理（式・順序・型）は変えていない。blobs_per_frame は over の確定までだけを移す。
"""

import json
import logging
import math
import os
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np

import detection_store

logger = logging.getLogger(__name__)

ALGO_VERSION = "seg_clean_v1"
DIFF_THR = 20
OSD_BOX = (0, 0, 470, 70)  # 半解像度での日時表示の領域 (x0, y0, x1, y1)。2560 幅の映像のみ
CLEAN_OFFSETS = (-30, -20, 20, 30)  # 対照線を線分の法線方向にずらす量（半解像度 px）
DEFAULT_SUSPECT_BELOW = 0.5
# DETECTIONS_DIR からの相対パス。runtime_settings/ はカメラ設定（camera{i}.json）と同じ置き場
SETTINGS_FILE = Path("runtime_settings") / "inspection.json"
MIN_UNIQUE_FRAMES = 5
SCALE = 0.5


def read_frames(path):
    # デコードを1スレッドに絞る（検出コンテナと CPU を取り合わないため）
    cap = cv2.VideoCapture(str(path), cv2.CAP_FFMPEG, [cv2.CAP_PROP_N_THREADS, 1])
    fps = cap.get(cv2.CAP_PROP_FPS) or 0.0
    frames = []
    prev = None
    while True:
        ok, f = cap.read()
        if not ok:
            break
        # 2x2 の最大値で縮小する（小さく暗い塊を平均でつぶさないため）
        g = cv2.cvtColor(f, cv2.COLOR_BGR2GRAY)
        hh, ww = g.shape[0] // 2 * 2, g.shape[1] // 2 * 2
        g = g[:hh, :ww].reshape(hh // 2, 2, ww // 2, 2).max(axis=(1, 3))
        # 静止補完で入った重複フレームは捨てる
        if prev is None or (cv2.absdiff(g, prev) > DIFF_THR).any():
            frames.append(g)
        prev = g
    cap.release()
    return frames, fps


def compute_over(frames):
    stack = np.stack(frames)
    n_frames = len(frames)
    bg = np.median(stack, axis=0).astype(np.int16)
    diff = stack.astype(np.int16) - bg
    width = stack.shape[2]
    del stack, bg
    # 自動露出の切り替わりで画面全体が明るさごと動くので、フレームごとの全体のずれを引く
    diff -= np.median(diff.reshape(n_frames, -1), axis=1).astype(np.int16)[:, None, None]
    over = diff > DIFF_THR
    del diff
    # 日時表示は 2560 幅の映像にだけある。1920 幅の旧映像では左上も空なので除外しない
    x0, y0, x1, y1 = OSD_BOX if width >= 1280 else (0, 0, 0, 0)
    over[:, y0:y1, x0:x1] = False
    # 多くのフレームで出続ける画素（ノイズ・ちらつき）は除く
    persistent = over.mean(axis=0) > 0.3
    over &= ~persistent
    return over


def segment_clean_coverage(over, start, end):
    """フレームごとに線分上の点と対照線上の同じ位置を比べ、線分だけが光った点の割合を返す。"""
    s = np.asarray(start, float)
    e = np.asarray(end, float)
    n = int(np.hypot(*(e - s)))
    if n < 3:
        return None
    k = np.ones((5, 5), np.uint8)
    dil = np.stack([cv2.dilate(o.astype(np.uint8), k) > 0 for o in over])
    h, w = dil.shape[1:]
    t = np.linspace(0, 1, n + 1)
    nrm = np.array([-(e - s)[1], (e - s)[0]]) / np.hypot(*(e - s))

    def lit(off):
        xs = np.round(s[0] + nrm[0] * off + (e[0] - s[0]) * t).astype(int)
        ys = np.round(s[1] + nrm[1] * off + (e[1] - s[1]) * t).astype(int)
        ok = (xs >= 0) & (xs < w) & (ys >= 0) & (ys < h)
        m = np.zeros((len(dil), n + 1), bool)
        m[:, ok] = dil[:, ys[ok], xs[ok]]
        return m

    others = np.zeros((len(dil), n + 1), bool)
    for off in CLEAN_OFFSETS:
        others |= lit(off)
    return round(float((lit(0) & ~others).any(axis=0).mean()), 3)


def validate_suspect_below(value):
    """しきい値を検証して float で返す。0〜1 の有限の数値以外は ValueError。"""
    # bool は int の派生なので明示的に弾く。文字列は数値として扱わない
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("suspect_below must be a number")
    try:
        value = float(value)
    except OverflowError:
        # float に収まらない巨大な整数（OverflowError は ValueError の派生ではない）
        raise ValueError("suspect_below must be between 0 and 1")
    if not math.isfinite(value) or not 0.0 <= value <= 1.0:
        raise ValueError("suspect_below must be between 0 and 1")
    return value


def load_suspect_below(detections_dir):
    """保存済みのしきい値を返す。ファイルが無い・壊れている・範囲外なら既定値。"""
    path = Path(detections_dir) / SETTINGS_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return validate_suspect_below(data["suspect_below"])
    except FileNotFoundError:
        return DEFAULT_SUSPECT_BELOW
    except (OSError, ValueError, KeyError, TypeError):
        logger.warning("inspection: invalid settings file, using default: %s", path)
        return DEFAULT_SUSPECT_BELOW


def save_suspect_below(detections_dir, value):
    """しきい値を検証して保存し、保存した値を返す。一時ファイルに書いてから置き換える。"""
    value = validate_suspect_below(value)
    path = Path(detections_dir) / SETTINGS_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".inspection.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"suspect_below": value}, f)
        # mkstemp は 0600 で作る。ホストから中身を確かめられるよう detections.db と同じ 0644 にする
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return value


def inspect_clip(clip_abs_path, start_point, end_point):
    def result(status, coverage=None, detail=""):
        return {"status": status, "coverage": coverage, "detail": detail}

    if not start_point or not end_point or len(start_point) != 2 or len(end_point) != 2:
        return result("skipped", detail="no_points")
    frames, fps = read_frames(clip_abs_path)
    if len(frames) < MIN_UNIQUE_FRAMES or not fps:
        return result("skipped", detail="too_few_frames")
    over = compute_over(frames)
    del frames
    start = [v * SCALE for v in start_point]
    end = [v * SCALE for v in end_point]
    coverage = segment_clean_coverage(over, start, end)
    if coverage is None:
        return result("skipped", detail="short_segment")
    return result("ok", coverage=coverage)


_lock = threading.Lock()
_thread = None
_state = {
    "running": False, "total": 0, "done": 0, "suspect": 0, "skipped": 0, "error": 0,
    "started_at": None, "finished_at": None, "failed": None,
}


def start(db_path, detections_dir):
    """検査を開始する。戻り値は (started, total)。実行中なら開始しない。"""
    global _thread
    with _lock:
        if _thread is not None and _thread.is_alive():
            return False, _state["total"]
        targets = detection_store.list_uninspected(db_path)
        suspect_below = load_suspect_below(detections_dir)
        _state.update({
            "running": True, "total": len(targets), "done": 0, "suspect": 0, "skipped": 0, "error": 0,
            "started_at": datetime.now().isoformat(timespec="seconds"), "finished_at": None,
            "failed": None,
        })
        _thread = threading.Thread(
            target=_worker, args=(db_path, detections_dir, targets, suspect_below), name="detection-inspection", daemon=True
        )
        _thread.start()
        return True, len(targets)


def _inspect_target(detections_root, target):
    if not target.get("clip_path"):
        return {"status": "skipped", "coverage": None, "detail": "clip_missing"}
    abs_path = (detections_root / target["clip_path"]).resolve()
    if detections_root not in abs_path.parents:
        return {"status": "skipped", "coverage": None, "detail": "bad_path"}
    if not abs_path.is_file():
        return {"status": "skipped", "coverage": None, "detail": "clip_missing"}
    raw = json.loads(target.get("raw_json") or "{}")
    return inspect_clip(abs_path, raw.get("start_point"), raw.get("end_point"))


def _worker(db_path, detections_dir, targets, suspect_below):
    try:
        os.nice(19)
    except OSError:
        logger.warning("inspection: os.nice(19) failed")
    detections_root = Path(detections_dir).resolve()
    logger.info("inspection started: targets=%d", len(targets))
    try:
        for target in targets:
            t0 = time.monotonic()
            try:
                res = _inspect_target(detections_root, target)
            except Exception as e:
                res = {"status": "error", "coverage": None,
                       "detail": f"{type(e).__name__}: {e}"[:200]}
            # suspect 列は互換のため開始時のしきい値で保存する。表示の印は表示時に coverage から決める
            suspect = 1 if res["coverage"] is not None and res["coverage"] < suspect_below else 0
            detection_store.save_inspection(
                db_path, target["id"], res["status"], res["coverage"], suspect, res["detail"], ALGO_VERSION
            )
            with _lock:
                _state["done"] += 1
                _state["suspect"] += suspect
                if res["status"] in ("skipped", "error"):
                    _state[res["status"]] += 1
            # 処理にかかった時間と同じだけ休み、平均の CPU 使用を抑える
            time.sleep(time.monotonic() - t0)
    except Exception as e:
        # 保存の失敗（database is locked など）で止まった理由を残す
        logger.exception("inspection aborted")
        with _lock:
            _state["failed"] = f"{type(e).__name__}: {e}"[:200]
    finally:
        with _lock:
            _state["running"] = False
            _state["finished_at"] = datetime.now().isoformat(timespec="seconds")
        logger.info("inspection finished: %s", _state)


def get_status(db_path):
    with _lock:
        status = dict(_state)
    status["pending"] = detection_store.count_uninspected(db_path)
    return status
