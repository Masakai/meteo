#!/usr/bin/env python3
"""検出クリップから移動物体を追跡し、流星と鳥などを見分けるための特徴量を CSV に出す。

オフライン分析用。検出コアには依存しない。

使い方:
    python scripts/analyze_track_features.py --clips <clipsディレクトリ> \
        --jsonl-dir <jsonlディレクトリ> --out features.csv [--overlay-dir DIR] [--only BASE ...]

<clipsディレクトリ>/<camera>/<base_name>.mp4 と <jsonlディレクトリ>/<camera>.jsonl を
base_name（clip_path のファイル名）で突き合わせる。

特徴量:
    track_frames      追跡できた実フレーム数（静止補完の重複フレームは数えない）
    track_duration_s  追跡できた先頭から末尾までの秒数
    det_duration_s    検出器が記録した duration
    duration_ratio    track_duration_s / det_duration_s
    starts_at_clip_start / ends_at_clip_end / touches_edge  途中で切れた追跡かどうか
    area_cv           フレームごとの塊の面積の変動係数
    flux_tv           明るさ合計の系列の全変動 / (2*最大値)。単調増光→減光なら約1
    gap_fraction      隣り合うフレームの塊が重ならない（途切れる）割合
    straightness      始点終点の距離 / 経路長（魚眼のゆがみは未補正）
    sky_median        背景の明るさ（マスク外の中央値）
    seg_coverage      検出器の線分上で、比較明合成が背景より明るい点の割合
    seg_clean_coverage  線分上の点が光ったフレームで、線分を左右にずらした対照線4本の
                      同じ位置がすべて暗かった点の割合。画面全体のノイズや雲の明るさの変化を除く
"""
import argparse
import csv
import json
import os
from multiprocessing import Pool

import cv2
import numpy as np

SCALE = 0.5          # 計算は半分の解像度で行う
DIFF_THR = 20        # 背景との差のしきい値（0-255）
MIN_AREA = 2         # 半解像度での最小面積
OSD_BOX = (0, 0, 470, 70)  # 半解像度での日時表示の領域 (x0, y0, x1, y1)。2560 幅の映像のみ
MAX_MISS = 2         # 追跡で許す連続欠落フレーム数
MAX_IDX_GAP = 6      # 追跡でつなぐ点どうしの元フレーム番号の差の上限


def load_records(jsonl_dir):
    recs = {}
    for name in os.listdir(jsonl_dir):
        if not name.endswith(".jsonl"):
            continue
        camera = name[:-6]
        with open(os.path.join(jsonl_dir, name)) as f:
            for line in f:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                base = os.path.basename(r.get("clip_path") or "")
                if base:
                    recs[(camera, base)] = r
    return recs


def read_frames(path):
    cap = cv2.VideoCapture(path)
    fps = cap.get(cv2.CAP_PROP_FPS) or 0.0
    frames, idx = [], []
    prev = None
    i = 0
    full_size = None
    while True:
        ok, f = cap.read()
        if not ok:
            break
        if full_size is None:
            full_size = (f.shape[1], f.shape[0])
        # 2x2 の最大値で縮小する（小さく暗い塊を平均でつぶさないため）
        g = cv2.cvtColor(f, cv2.COLOR_BGR2GRAY)
        hh, ww = g.shape[0] // 2 * 2, g.shape[1] // 2 * 2
        g = g[:hh, :ww].reshape(hh // 2, 2, ww // 2, 2).max(axis=(1, 3))
        # 静止補完で入った重複フレームは捨てる
        if prev is None or (cv2.absdiff(g, prev) > DIFF_THR).any():
            frames.append(g)
            idx.append(i)
        prev = g
        i += 1
    cap.release()
    return frames, idx, i, fps, full_size


def blobs_per_frame(frames):
    stack = np.stack(frames)
    bg = np.median(stack, axis=0).astype(np.int16)
    diff = stack.astype(np.int16) - bg
    # 自動露出の切り替わりで画面全体が明るさごと動くので、フレームごとの全体のずれを引く。
    # 引かないと、段差の後のフレームで画面全体が「出続ける画素」になり、物体ごと除外される。
    diff -= np.median(diff.reshape(len(frames), -1), axis=1).astype(np.int16)[:, None, None]
    over = diff > DIFF_THR
    # 日時表示は 2560 幅の映像にだけある。1920 幅の旧映像では左上も空なので除外しない
    x0, y0, x1, y1 = OSD_BOX if stack.shape[2] >= 1280 else (0, 0, 0, 0)
    over[:, y0:y1, x0:x1] = False
    # 多くのフレームで出続ける画素（ノイズ・ちらつき）は除く
    persistent = over.mean(axis=0) > 0.3
    over &= ~persistent
    sky_mask = np.ones(bg.shape, bool)
    sky_mask[y0:y1, x0:x1] = False
    sky_median = float(np.median(bg[sky_mask]))
    composite_diff = np.where(persistent, 0, diff.max(axis=0))
    composite_diff[y0:y1, x0:x1] = 0
    result = []
    for k in range(len(frames)):
        m = over[k].astype(np.uint8)
        n, lab, st, cen = cv2.connectedComponentsWithStats(m)
        bl = []
        for j in range(1, n):
            area = int(st[j, cv2.CC_STAT_AREA])
            if area < MIN_AREA:
                continue
            flux = float(diff[k][lab == j].sum())
            bl.append({"x": float(cen[j][0]), "y": float(cen[j][1]), "area": area, "flux": flux,
                       "bbox": tuple(int(v) for v in st[j, :4])})
        result.append(bl)
    return result, sky_median, composite_diff, over


def segment_coverage(composite_diff, start, end):
    """検出器の始点〜終点の線分上で、比較明合成が背景より明るい区間の割合と最長の途切れを返す。

    流星は連続した筋になり、羽ばたく鳥は点の列になる、という違いを見るための値。
    線分から少しずれても拾えるよう、各点で 5x5 の最大値をとる。
    """
    h, w = composite_diff.shape
    n = int(np.hypot(end[0] - start[0], end[1] - start[1]))
    if n < 3:
        return None, None
    lit = []
    for i in range(n + 1):
        x = int(round(start[0] + (end[0] - start[0]) * i / n))
        y = int(round(start[1] + (end[1] - start[1]) * i / n))
        win = composite_diff[max(0, y - 2):min(h, y + 3), max(0, x - 2):min(w, x + 3)]
        lit.append(win.size > 0 and win.max() > DIFF_THR)
    longest = cur = 0
    for v in lit:
        cur = 0 if v else cur + 1
        longest = max(longest, cur)
    return round(sum(lit) / len(lit), 3), round(longest / SCALE, 1)


CLEAN_OFFSETS = (-30, -20, 20, 30)  # 対照線を線分の法線方向にずらす量（半解像度 px）


def segment_clean_coverage(over, start, end):
    """フレームごとに線分上の点と対照線上の同じ位置を比べ、線分だけが光った点の割合を返す。

    全面ノイズは対照線にも同時に出て、流星の後に雲が明るくなっても流星が通ったフレームとは
    ずれるので、どちらも数えずに済む。各点は 5x5 の範囲で見る（segment_coverage と同じ）。
    """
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


def dist_to_segment(px, py, a, b):
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L2))
    return np.hypot(px - (ax + t * dx), py - (ay + t * dy))


def extend(blobs, idx, track, step, v0):
    """track の末尾（step=+1）または先頭（step=-1）方向へ追跡を伸ばす。

    速度は元動画のフレーム番号あたりで扱う。点が1つのときは v0（検出器の始点→終点から求めた速度）を使う。
    """
    k = track[-1][0] if step > 0 else track[0][0]
    miss = 0
    while 0 <= k + step < len(blobs) and miss <= MAX_MISS:
        k += step
        ends = track if step > 0 else track[::-1]
        last = ends[-1][1]
        if len(ends) >= 2:
            prev = ends[-2][1]
            n_gap = abs(idx[ends[-1][0]] - idx[ends[-2][0]])
            vx, vy = (last["x"] - prev["x"]) / n_gap, (last["y"] - prev["y"]) / n_gap
        else:
            vx, vy = v0[0] * step, v0[1] * step
        gap = abs(idx[k] - idx[ends[-1][0]])
        if gap > MAX_IDX_GAP:
            break
        px, py = last["x"] + vx * gap, last["y"] + vy * gap
        gate = max(15.0, 0.8 * np.hypot(vx, vy) * gap)
        cand = []
        for b in blobs[k]:
            d = np.hypot(b["x"] - px, b["y"] - py)
            mx, my = b["x"] - last["x"], b["y"] - last["y"]
            # 進行方向から60度以上それる塊は別物とみなす
            if d <= gate and mx * vx + my * vy >= 0.5 * np.hypot(mx, my) * np.hypot(vx, vy):
                cand.append((d, b))
        if not cand:
            miss += 1
            continue
        miss = 0
        best = min(cand, key=lambda c: c[0])[1]
        if step > 0:
            track.append((k, best))
        else:
            track.insert(0, (k, best))
    return track


def track_object(blobs, idx, start, end, v0):
    # 検出器の始点・終点を結ぶ線分にいちばん近い塊を種にする
    seed = None
    for k, bl in enumerate(blobs):
        for b in bl:
            d = dist_to_segment(b["x"], b["y"], start, end)
            if d <= 15 and (seed is None or d < seed[0]):
                seed = (d, k, b)
    if seed is None:
        return []
    track = [(seed[1], seed[2])]
    track = extend(blobs, idx, track, +1, v0)
    track = extend(blobs, idx, track, -1, v0)
    return track


def overlap_gap(b1, b2):
    """2つの塊の外接矩形が重ならなければ True（途切れ）。"""
    x1, y1, w1, h1 = b1["bbox"]
    x2, y2, w2, h2 = b2["bbox"]
    return x1 + w1 < x2 or x2 + w2 < x1 or y1 + h1 < y2 or y2 + h2 < y1


def features(track, idx, n_total, fps, size_half, rec):
    w, h = size_half
    t = [idx[k] / fps for k, _ in track]
    xs = np.array([b["x"] for _, b in track])
    ys = np.array([b["y"] for _, b in track])
    area = np.array([b["area"] for _, b in track], float)
    flux = np.array([b["flux"] for _, b in track], float)
    steps = np.hypot(np.diff(xs), np.diff(ys))
    path = float(steps.sum())
    chord = float(np.hypot(xs[-1] - xs[0], ys[-1] - ys[0]))
    edge = 10
    det = float(rec.get("duration") or 0)
    dur = t[-1] - t[0]
    gaps = [overlap_gap(track[i][1], track[i + 1][1]) for i in range(len(track) - 1)]
    return {
        "track_frames": len(track),
        "track_duration_s": round(dur, 3),
        "det_duration_s": round(det, 3),
        "duration_ratio": round(dur / det, 2) if det > 0 else "",
        "starts_at_clip_start": int(idx[track[0][0]] <= 1),
        "ends_at_clip_end": int(idx[track[-1][0]] >= n_total - 2),
        "touches_edge": int(bool(((xs < edge) | (xs > w - edge) | (ys < OSD_BOX[3] + edge)
                                  | (ys > h - edge)).any())),
        "area_mean": round(float(area.mean()), 1),
        "area_cv": round(float(area.std() / area.mean()), 3),
        "flux_tv": round(float(np.abs(np.diff(np.r_[0, flux, 0])).sum() / (2 * flux.max())), 3)
        if flux.max() > 0 else "",
        "gap_fraction": round(sum(gaps) / len(gaps), 3) if gaps else "",
        "straightness": round(chord / path, 3) if path > 0 else "",
        "path_px_full": round(path / SCALE, 1),
        "speed_px_s_full": round(path / SCALE / dur, 1) if dur > 0 else "",
    }


def analyze(args):
    camera, base, path, rec, overlay_dir = args
    row = {"camera": camera, "base_name": base[:-4], "timestamp": rec.get("timestamp", "")}
    try:
        frames, idx, n_total, fps, full_size = read_frames(path)
        row.update({"fps": round(fps, 2), "frames_total": n_total, "frames_unique": len(frames),
                    "width": full_size[0] if full_size else ""})
        if len(frames) < 5 or not fps:
            row["status"] = "too_few_frames"
            return row
        blobs, sky, composite_diff, over = blobs_per_frame(frames)
        row["sky_median"] = round(sky, 1)
        start = [v * SCALE for v in rec["start_point"]]
        end = [v * SCALE for v in rec["end_point"]]
        row["seg_length_px_full"] = rec.get("length_pixels", "")
        row["seg_coverage"], row["seg_max_gap_px_full"] = segment_coverage(composite_diff, start, end)
        row["seg_clean_coverage"] = segment_clean_coverage(over, start, end)
        det = float(rec.get("duration") or 0) or 0.5
        v0 = ((end[0] - start[0]) / (det * fps), (end[1] - start[1]) / (det * fps))
        track = track_object(blobs, idx, start, end, v0)
        if len(track) < 3:
            row["status"] = "no_track"
            row["track_frames"] = len(track)
            return row
        h, w = frames[0].shape
        row.update(features(track, idx, n_total, fps, (w, h), rec))
        row["status"] = "ok"
        if overlay_dir:
            img = cv2.cvtColor(np.max(np.stack(frames), axis=0), cv2.COLOR_GRAY2BGR)
            for k, b in track:
                cv2.circle(img, (int(b["x"]), int(b["y"])), 4, (0, 0, 255), 1)
            cv2.line(img, tuple(int(v) for v in start), tuple(int(v) for v in end), (0, 255, 255), 1)
            cv2.imwrite(os.path.join(overlay_dir, f"{camera}_{base[:-4]}.jpg"), img)
    except Exception as e:  # 1件の失敗で全体を止めない
        row["status"] = f"error:{type(e).__name__}:{e}"
    return row


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--clips", required=True)
    ap.add_argument("--jsonl-dir", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--overlay-dir")
    ap.add_argument("--only", nargs="*", help="base_name（拡張子なし）で対象を絞る")
    ap.add_argument("--workers", type=int, default=6)
    a = ap.parse_args()

    recs = load_records(a.jsonl_dir)
    jobs = []
    for camera in sorted(os.listdir(a.clips)):
        d = os.path.join(a.clips, camera)
        if not os.path.isdir(d):
            continue
        for name in sorted(os.listdir(d)):
            if not name.endswith(".mp4"):
                continue
            if a.only and name[:-4] not in a.only:
                continue
            rec = recs.get((camera, name))
            if rec is None or "start_point" not in rec:
                continue
            jobs.append((camera, name, os.path.join(d, name), rec, a.overlay_dir))
    if a.overlay_dir:
        os.makedirs(a.overlay_dir, exist_ok=True)

    with Pool(a.workers) as pool:
        rows = pool.map(analyze, jobs, chunksize=4)

    fields = []
    for r in rows:
        fields += [k for k in r if k not in fields]
    with open(a.out, "w", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=fields)
        wr.writeheader()
        wr.writerows(rows)
    print(f"{len(rows)} clips -> {a.out}")


if __name__ == "__main__":
    main()
