import numpy as np
import pytest
from datetime import datetime

from meteor_detector_realtime import (
    CaptureClock,
    make_detection_base_name,
    make_detection_id,
    probe_rtsp_endpoint,
    resample_frames_to_cfr,
    sanitize_fps,
)


def test_sanitize_fps_returns_default_for_invalid_values():
    assert sanitize_fps(0, default=25.0) == 25.0
    assert sanitize_fps(-10, default=25.0) == 25.0
    assert sanitize_fps(1000, default=25.0) == 25.0
    assert sanitize_fps(None, default=25.0) == 25.0


def _frames(timestamps):
    """時刻列から (時刻, 識別可能な画像) のリストを作る"""
    return [
        (t, np.full((2, 2, 3), idx % 256, dtype=np.uint8))
        for idx, t in enumerate(timestamps)
    ]


def _run(timestamps, out_fps):
    frames = _frames(timestamps)
    stats = []
    out = list(resample_frames_to_cfr(frames, out_fps, stats=stats))
    return out, stats[-1]


def _ids(frames_out):
    """出力フレーム列を、元フレームの識別値の列に変換する"""
    return [int(f[0, 0, 0]) for f in frames_out]


def _run_lengths(ids):
    """同一フレームの連続回数の列を返す"""
    runs = []
    for value in ids:
        if runs and runs[-1][0] == value:
            runs[-1][1] += 1
        else:
            runs.append([value, 1])
    return [count for _, count in runs]


def test_resample_10fps_input_to_20fps_grid_duplicates_each_frame():
    """夜間の実効10fpsを20fps格子へ: 各フレームが2回ずつ、脱落なし"""
    timestamps = [i * 0.1 for i in range(11)]  # 10fps・1.0秒
    out, stats = _run(timestamps, 20.0)

    assert stats.n_out == 21  # 1.0秒 * 20fps + 1
    assert stats.n_dropped == 0
    assert stats.n_used == 11
    assert stats.max_run == 2
    assert _run_lengths(_ids(out))[:-1] == [2] * 10


def test_resample_20fps_input_to_20fps_grid_is_identity():
    timestamps = [i * 0.05 for i in range(21)]
    out, stats = _run(timestamps, 20.0)

    assert stats.n_out == 21
    assert stats.n_dropped == 0
    assert stats.max_run == 1
    assert _ids(out) == list(range(21))


def test_resample_uneven_arrival_keeps_real_duration():
    """0.05/0.05/0.2秒の偏り: 中央値推定は20fpsを返すが実効は10fps

    現行の中央値方式が2倍速を生む入力パターン。再配置後の再生時間が
    入力の実時間と一致し、入力フレームが脱落しないことを確認する。
    """
    timestamps = [0.0]
    for _ in range(10):
        timestamps += [timestamps[-1] + 0.05, timestamps[-1] + 0.10, timestamps[-1] + 0.30]

    span = timestamps[-1] - timestamps[0]
    out, stats = _run(timestamps, 20.0)

    # 再生時間が実時間と一致する（n_outは両端を含むためn_out-1格子分）
    assert abs((stats.n_out - 1) / 20.0 - span) <= 1.0 / 20.0
    # 0.05秒間隔のフレームも20fps格子に収まるため脱落しない
    assert stats.n_dropped == 0
    assert stats.n_used == len(timestamps)
    assert len(out) == stats.n_out


def test_resample_simultaneous_arrivals_are_dropped_but_duration_holds():
    """ほぼ同時到着が半数を超える入力（現行推定が200fps前後を返す）

    格子より細かい間隔のフレームは出力に現れないが、再生時間は実時間を保つ。
    脱落はn_droppedで検知できる。
    """
    timestamps = []
    for i in range(10):
        base = i * 0.1
        timestamps += [base, base + 0.001, base + 0.002]

    span = timestamps[-1] - timestamps[0]
    out, stats = _run(timestamps, 20.0)

    assert abs((stats.n_out - 1) / 20.0 - span) <= 1.0 / 20.0
    assert stats.n_dropped > 0  # 同時到着分が脱落する
    assert stats.n_used + stats.n_dropped == len(timestamps)
    assert len(out) == stats.n_out


def test_resample_fps_change_midway_is_tracked():
    """途中で10fpsから20fpsへ変化: 複製連長が2から1へ変わる"""
    timestamps = [i * 0.1 for i in range(6)]          # 10fps・0.5秒
    timestamps += [timestamps[-1] + (i + 1) * 0.05 for i in range(10)]  # 20fps・0.5秒

    span = timestamps[-1] - timestamps[0]
    out, stats = _run(timestamps, 20.0)

    assert abs((stats.n_out - 1) / 20.0 - span) <= 1.0 / 20.0
    assert stats.n_dropped == 0

    runs = _run_lengths(_ids(out))
    assert runs[0] == 2    # 10fps区間は2回ずつ
    assert runs[-2] == 1   # 20fps区間は1回ずつ


def test_resample_gap_is_filled_with_previous_frame():
    """2秒の欠落区間は直前フレームの複製で埋まる"""
    timestamps = [0.0, 0.05, 0.10, 2.10, 2.15]
    out, stats = _run(timestamps, 20.0)

    assert stats.n_out == int(2.15 * 20) + 1
    assert stats.n_dropped == 0
    assert stats.max_run == 40  # 0.10秒のフレームが2.10秒直前まで40スロット継続
    assert _ids(out)[3] == 2    # 欠落区間は直前フレーム(index 2)で埋まる


def test_resample_handles_degenerate_inputs():
    assert list(resample_frames_to_cfr([], 20.0)) == []

    single, stats = _run([1.5], 20.0)
    assert len(single) == 1
    assert stats.n_out == 1
    assert stats.n_dropped == 0

    # 時刻の逆行・停滞は除外される（例外を出さない）
    out, stats = _run([0.0, 0.05, 0.04, 0.05, 0.10], 20.0)
    assert stats.n_dropped == 2
    assert _ids(out) == [0, 1, 4]


def test_resample_uses_sanitized_out_fps():
    """不正なout_fpsはsanitize_fpsの既定値へ丸められる"""
    timestamps = [i * (1.0 / 30.0) for i in range(31)]
    out, stats = _run(timestamps, 0)  # 0 -> 既定30.0

    assert stats.n_out == 31
    assert len(out) == 31




def test_probe_rtsp_endpoint_reports_tcp_ok(monkeypatch):
    class _DummySocket:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

    monkeypatch.setattr("meteor_detector_realtime.socket.create_connection", lambda addr, timeout=0: _DummySocket())
    result = probe_rtsp_endpoint("rtsp://user:pass@10.0.1.11/live")
    assert "probe=tcp_ok" in result
    assert "host=10.0.1.11" in result
    assert "port=554" in result


def test_probe_rtsp_endpoint_reports_tcp_error(monkeypatch):
    def _raise(addr, timeout=0):
        raise TimeoutError("timed out")

    monkeypatch.setattr("meteor_detector_realtime.socket.create_connection", _raise)
    result = probe_rtsp_endpoint("rtsp://user:pass@10.0.1.11:8554/live")
    assert "probe=tcp_error" in result
    assert "port=8554" in result
    assert "TimeoutError" in result


def test_make_detection_id_is_stable():
    record = {
        "timestamp": "2026-02-07T22:00:00.123456",
        "start_time": 1.0,
        "end_time": 1.4,
        "start_point": [10, 20],
        "end_point": [40, 50],
    }
    detection_id = make_detection_id("camera1", record)
    assert detection_id.startswith("det_")
    assert detection_id == make_detection_id("camera1", record)


def test_make_detection_base_name_avoids_existing_collision(tmp_path):
    detection_id = "det_1234567890abcdef1234"
    first = make_detection_base_name(tmp_path, datetime(2026, 2, 7, 22, 0, 0), detection_id)
    assert first == "meteor_20260207_220000_12345678"

    (tmp_path / f"{first}.mp4").write_bytes(b"x")
    second = make_detection_base_name(tmp_path, datetime(2026, 2, 7, 22, 0, 0), detection_id)
    assert second == "meteor_20260207_220000_12345678_02"


def _bunched_arrivals(n, interval=0.1, group=3, latency=0.05):
    """撮影はinterval秒ごとだが、groupごとにまとめて届く受信時刻とPTSを作る

    2026-10-11にcamera3で観測した「数ms以内に2〜3枚まとめて届く」受信を再現する。
    各束は束の最後のフレームの撮影直後に届く。
    """
    pairs = []
    for i in range(n):
        pts = i * interval
        last_in_group = (i // group) * group + group - 1
        recv = last_in_group * interval + latency + (i % group) * 0.001
        pairs.append((recv, pts * 1000.0))
    return pairs


def test_capture_clock_bunched_arrivals_keep_capture_spacing():
    """束で届いても、時刻は撮影間隔（0.1秒）どおりに並ぶ"""
    clock = CaptureClock()
    ts = [clock.map(recv, pts)[0] for recv, pts in _bunched_arrivals(60)]

    gaps = np.diff(ts)
    assert np.allclose(gaps[6:], 0.1, atol=1e-6)
    assert clock.n_fallback == 0
    assert clock.n_reanchor == 0


def test_capture_clock_never_exceeds_receive_time_and_is_monotonic():
    clock = CaptureClock()
    pairs = _bunched_arrivals(60)
    ts = [clock.map(recv, pts)[0] for recv, pts in pairs]

    assert all(t <= recv + 1e-9 for t, (recv, _) in zip(ts, pairs))
    assert all(b > a for a, b in zip(ts, ts[1:]))


def test_capture_clock_bunched_arrivals_resample_without_drops():
    """受信時刻なら脱落する束到着でも、撮影時刻で並べれば各フレーム2回ずつになる"""
    pairs = _bunched_arrivals(40)

    recv_only = _run([recv for recv, _ in pairs], 20.0)[1]
    assert recv_only.n_dropped > 10  # 受信時刻のままでは大量に脱落する（現象の再現）

    clock = CaptureClock()
    ts = [clock.map(recv, pts)[0] for recv, pts in pairs]
    out, stats = _run(ts[3:], 20.0)  # 起点が決まる最初の束を除く
    assert stats.n_dropped == 0
    assert stats.max_run == 2


def test_capture_clock_reconnect_restarts_pts_and_stays_monotonic():
    """再接続でPTSが0から始まり直しても、時刻は受信時刻の軸で単調に続く"""
    clock = CaptureClock()
    ts = [clock.map(1.0 + i * 0.1, 5000.0 + i * 100.0)[0] for i in range(10)]

    clock.new_session()
    after = [clock.map(10.0 + i * 0.1, i * 100.0)[0] for i in range(10)]

    assert after[0] > ts[-1]
    assert after[0] == 10.0
    assert np.allclose(np.diff(after), 0.1)
    assert clock.n_reanchor == 0


def test_capture_clock_pts_going_backwards_reanchors():
    """同じ接続内でPTSが逆行したら合わせ込みをやり直し、時刻は逆行させない"""
    clock = CaptureClock()
    ts = [clock.map(i * 0.1, 10000.0 + i * 100.0)[0] for i in range(10)]

    t_back, status = clock.map(1.0, 0.0 + 1.0)  # PTSが10秒以上戻る
    assert status == "reanchor"
    assert clock.n_reanchor == 1
    assert t_back > ts[-1]

    t_next, status = clock.map(1.1, 101.0)
    assert status == "pts"
    assert t_next == pytest.approx(1.1)


def test_capture_clock_invalid_pts_falls_back_to_receive_time():
    clock = CaptureClock()
    t0, s0 = clock.map(0.0, 0.0)  # 接続1枚目の0は有効
    assert s0 == "pts"

    t1, s1 = clock.map(0.1, 0.0)  # 2枚目以降の0はPTS未取得とみなす
    t2, s2 = clock.map(0.2, float("nan"))
    t3, s3 = clock.map(0.3, None)
    t4, s4 = clock.map(0.4, -5.0)

    assert [s1, s2, s3, s4] == ["fallback"] * 4
    assert [t1, t2, t3, t4] == pytest.approx([0.1, 0.2, 0.3, 0.4])
    assert clock.n_fallback == 4


def test_capture_clock_forward_pts_jump_does_not_exceed_receive_time():
    """PTSが前へ飛んでも、時刻は受信時刻を超えない（合わせ込みが自動で追従する）"""
    clock = CaptureClock()
    for i in range(10):
        clock.map(i * 0.1, i * 100.0)

    t, status = clock.map(1.0, 60000.0)  # PTSが1分先へ飛ぶ
    assert status == "pts"
    assert t <= 1.0 + 1e-9

    t_next, _ = clock.map(1.1, 60100.0)
    assert t_next == pytest.approx(1.1)


def test_capture_clock_follows_slow_camera_clock_within_window():
    """カメラ時計が遅れていく場合も、窓の長さで合わせ込みが追従する"""
    clock = CaptureClock(window_seconds=30.0)
    drift = 1e-3  # カメラ時計が0.1%遅い（実際の水晶誤差より大きく取る）
    last = None
    for i in range(3000):  # 300秒
        recv = i * 0.1
        pts_ms = recv * (1.0 - drift) * 1000.0
        last = clock.map(recv, pts_ms)[0]

    # 300秒で0.3秒ずれるが、追従していれば窓（30秒）分のずれ0.03秒程度に収まる
    assert 299.9 - last < 0.05


def test_capture_clock_duplicate_pts_is_interpolated():
    """Tapo C120の「同じPTSが2回続き次で2格子進む」パターンでも等間隔に並ぶ

    2026-10-11にWestカメラで観測した 153000, 153000, 162000 (90kHz) の形。
    """
    clock = CaptureClock()
    pts_seq = []
    for i in range(80):
        pts = i * 50.0
        if i % 4 == 3:
            pts = (i - 1) * 50.0  # 直前と同じPTSが付く
        pts_seq.append(pts)
    ts = [clock.map(0.2 + i * 0.05, p)[0] for i, p in enumerate(pts_seq)]

    assert np.allclose(np.diff(ts)[4:], 0.05, atol=1e-6)
    assert clock.n_duplicate == 20
    assert clock.n_reanchor == 0


def test_capture_clock_duplicate_pts_does_not_exceed_receive_time():
    """同じPTSが長く続いても、推定した時刻は受信時刻を超えない"""
    clock = CaptureClock()
    for i in range(10):
        clock.map(i * 0.1, i * 100.0)
    ts = [clock.map(1.0 + i * 0.001, 900.0)[0] for i in range(50)]  # PTSが止まったまま束で届く

    recvs = [1.0 + i * 0.001 for i in range(50)]
    assert all(t <= r + clock.MIN_STEP * 50 for t, r in zip(ts, recvs))
    assert all(b > a for a, b in zip(ts, ts[1:]))
    assert clock.n_reanchor == 0
