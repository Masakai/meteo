"""検出クリップのオフライン検査（自動判定：流星でないかも）。

判定は scripts/analyze_track_features.py の read_frames / blobs_per_frame / segment_clean_coverage
から移植した。数値処理（式・順序・型）は変えていない。blobs_per_frame は over の確定までだけを移す。
"""

import json
import logging
import os
import threading
import time
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np

import detection_store

try:
    from astro_utils import is_detection_active
except ImportError:
    is_detection_active = None

logger = logging.getLogger(__name__)

ALGO_VERSION = "seg_clean_v1"
DIFF_THR = 20
OSD_BOX = (0, 0, 470, 70)  # 半解像度での日時表示の領域 (x0, y0, x1, y1)。2560 幅の映像のみ
CLEAN_OFFSETS = (-30, -20, 20, 30)  # 対照線を線分の法線方向にずらす量（半解像度 px）
SUSPECT_BELOW = 0.5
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


def inspect_clip(clip_abs_path, start_point, end_point):
    def result(status, coverage=None, suspect=0, detail=""):
        return {"status": status, "coverage": coverage, "suspect": suspect, "detail": detail}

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
    return result("ok", coverage=coverage, suspect=1 if coverage < SUSPECT_BELOW else 0)


def in_detection_window():
    """検出の時間帯なら True。ENABLE_TIME_WINDOW が false（終日検出）の場合は制限しない。"""
    if os.environ.get("ENABLE_TIME_WINDOW", "true").lower() != "true" or is_detection_active is None:
        return False
    latitude = float(os.environ.get("LATITUDE", "35.3606"))
    longitude = float(os.environ.get("LONGITUDE", "138.7274"))
    timezone = os.environ.get("TIMEZONE", "Asia/Tokyo")
    return is_detection_active(latitude, longitude, timezone)[0]


_lock = threading.Lock()
_thread = None
_state = {
    "running": False, "total": 0, "done": 0, "suspect": 0, "skipped": 0, "error": 0,
    "started_at": None, "finished_at": None, "stopped_by_window": False, "failed": None,
}


def start(db_path, detections_dir):
    """検査を開始する。戻り値は (started, total)。実行中なら開始しない。"""
    global _thread
    with _lock:
        if _thread is not None and _thread.is_alive():
            return False, _state["total"]
        if is_detection_active is None:
            # import 時はまだログの出力先が設定されていないので、開始のたびにここで出す
            logger.warning("inspection: astro_utils を読み込めないため、検出の時間帯でも検査を止めない")
        targets = detection_store.list_uninspected(db_path)
        _state.update({
            "running": True, "total": len(targets), "done": 0, "suspect": 0, "skipped": 0, "error": 0,
            "started_at": datetime.now().isoformat(timespec="seconds"), "finished_at": None,
            "stopped_by_window": False, "failed": None,
        })
        _thread = threading.Thread(
            target=_worker, args=(db_path, detections_dir, targets), name="detection-inspection", daemon=True
        )
        _thread.start()
        return True, len(targets)


def _inspect_target(detections_root, target):
    if not target.get("clip_path"):
        return {"status": "skipped", "coverage": None, "suspect": 0, "detail": "clip_missing"}
    abs_path = (detections_root / target["clip_path"]).resolve()
    if detections_root not in abs_path.parents:
        return {"status": "skipped", "coverage": None, "suspect": 0, "detail": "bad_path"}
    if not abs_path.is_file():
        return {"status": "skipped", "coverage": None, "suspect": 0, "detail": "clip_missing"}
    raw = json.loads(target.get("raw_json") or "{}")
    return inspect_clip(abs_path, raw.get("start_point"), raw.get("end_point"))


def _worker(db_path, detections_dir, targets):
    try:
        os.nice(19)
    except OSError:
        logger.warning("inspection: os.nice(19) failed")
    detections_root = Path(detections_dir).resolve()
    logger.info("inspection started: targets=%d", len(targets))
    try:
        for target in targets:
            if in_detection_window():
                with _lock:
                    _state["stopped_by_window"] = True
                logger.info("inspection stopped: detection time window started")
                break
            t0 = time.monotonic()
            try:
                res = _inspect_target(detections_root, target)
            except Exception as e:
                res = {"status": "error", "coverage": None, "suspect": 0,
                       "detail": f"{type(e).__name__}: {e}"[:200]}
            detection_store.save_inspection(
                db_path, target["id"], res["status"], res["coverage"], res["suspect"], res["detail"], ALGO_VERSION
            )
            with _lock:
                _state["done"] += 1
                _state["suspect"] += res["suspect"]
                if res["status"] in ("skipped", "error"):
                    _state[res["status"]] += 1
            # 処理にかかった時間と同じだけ休み、平均の CPU 使用を抑える
            time.sleep(time.monotonic() - t0)
    except Exception as e:
        # 時間帯の判定（LATITUDE が不正など）や保存（database is locked など）の失敗で止まった理由を残す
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
    status["in_detection_window"] = in_detection_window()
    return status
