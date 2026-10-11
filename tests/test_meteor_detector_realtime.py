import numpy as np
import pytest
from datetime import datetime

from meteor_detector_realtime import (
    CaptureClock,
    make_detection_base_name,
    make_detection_id,
    plan_clip_frames,
    probe_rtsp_endpoint,
    sanitize_fps,
    write_mp4_clip_ffmpeg,
)


def test_sanitize_fps_returns_default_for_invalid_values():
    assert sanitize_fps(0, default=25.0) == 25.0
    assert sanitize_fps(-10, default=25.0) == 25.0
    assert sanitize_fps(1000, default=25.0) == 25.0
    assert sanitize_fps(None, default=25.0) == 25.0


def _frames(timestamps, size=16):
    """時刻列から (時刻, 識別可能な画像) のリストを作る"""
    return [
        (t, np.full((size, size, 3), (idx * 7) % 256, dtype=np.uint8))
        for idx, t in enumerate(timestamps)
    ]


def test_plan_clip_writes_every_frame_once_at_mean_fps():
    """夜間の実効10fps: 11枚・1.0秒なら10fpsで、全フレーム1回ずつ"""
    fps, repeats = plan_clip_frames(_frames([i * 0.1 for i in range(11)]), default=20.0)
    assert fps == pytest.approx(10.0)
    assert repeats == [1] * 11


def test_plan_clip_uses_mean_not_median():
    """間隔が0.05/0.05/0.2秒の繰り返しなら平均は10fps（中央値なら20fpsになり2倍速だった）"""
    timestamps = [0.0]
    for i in range(30):
        timestamps.append(timestamps[-1] + (0.2 if i % 3 == 2 else 0.05))
    fps, repeats = plan_clip_frames(_frames(timestamps), default=20.0)
    assert fps == pytest.approx(10.0)
    assert repeats == [1] * 31  # 0.2秒は欠落の閾値（0.5秒）未満


def test_plan_clip_fills_real_gap_with_previous_frame():
    """3.6秒の欠落（2026-10-11 03:16のWestと同じ形）は静止で埋め、前後は実速度のまま

    欠落を平均に含めると前後が0.46倍速のスローになっていた（レビュー指摘12）。
    """
    timestamps = [i * 0.1 for i in range(15)]                 # 1.4秒
    timestamps += [timestamps[-1] + 3.6 + i * 0.1 for i in range(15)]  # 3.6秒欠落して再開
    fps, repeats = plan_clip_frames(_frames(timestamps), default=20.0)

    assert fps == pytest.approx(10.0)
    assert repeats[14] == 36            # 欠落直前のフレームが3.6秒分表示される
    assert repeats[:14] == [1] * 14 and repeats[15:] == [1] * 15
    duration = sum(repeats) / fps
    assert duration == pytest.approx(timestamps[-1] - timestamps[0] + 0.1)


def test_plan_clip_falls_back_to_default_for_degenerate_inputs():
    assert plan_clip_frames([], default=20.0) == (20.0, [])
    assert plan_clip_frames(_frames([1.5]), default=20.0) == (20.0, [1])
    assert plan_clip_frames(_frames([1.0, 1.0]), default=20.0) == (20.0, [1, 1])        # 経過時間0
    assert plan_clip_frames(_frames([0.0, 0.001, 0.002]), default=20.0) == (20.0, [1, 1, 1])  # 1000fps（範囲外）
    assert plan_clip_frames(_frames([0.0, 0.1]), default=0)[0] == pytest.approx(10.0)
    assert plan_clip_frames(_frames([1.0]), default=0)[0] == 30.0                         # 既定値も不正なら30


def test_write_clip_writes_every_frame_once_at_mean_fps(tmp_path):
    """すべてのフレームを1回ずつ、非整数fpsのまま書き出し、再生時間が実時間と一致する"""
    import shutil
    import cv2
    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpegがない環境")

    timestamps = [i * 0.1003 for i in range(40)]  # 実効9.97fps
    frames = _frames(timestamps)
    fps, _ = plan_clip_frames(frames, default=20.0)
    out = tmp_path / "clip.mp4"
    assert write_mp4_clip_ffmpeg(out, frames, fps=fps, size=(16, 16))

    cap = cv2.VideoCapture(str(out))
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    written_fps = cap.get(cv2.CAP_PROP_FPS)
    cap.release()
    assert n == 40
    assert written_fps == pytest.approx(fps, abs=0.01)
    assert n / written_fps == pytest.approx(timestamps[-1] + 0.1003, abs=0.02)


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


def test_write_clip_opencv_fallback_writes_every_frame_once(tmp_path, monkeypatch):
    """ffmpegが使えないときのOpenCV経路も、各フレームを1回ずつ書く（レビュー指摘15）"""
    import cv2
    import meteor_detector_realtime as rt

    monkeypatch.setattr(rt, "write_mp4_clip_ffmpeg", lambda *a, **k: False)
    frames = _frames([i * 0.1 for i in range(20)])
    out = tmp_path / "clip.mp4"
    assert rt.write_clip_with_fallback(out, frames, fps=9.987, size=(16, 16))

    cap = cv2.VideoCapture(str(out))
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    cap.release()
    assert n == 20


def test_save_meteor_event_writes_clip_with_planned_fps_and_gap_fill(tmp_path, monkeypatch, capsys):
    """save_meteor_eventが全フレームを渡し、欠落だけを埋め、平均fpsを使う（レビュー指摘13）"""
    import meteor_detector_realtime as rt

    ring = rt.RingBuffer(max_seconds=30, fps=20)
    times = [i * 0.1 for i in range(15)] + [5.0 + i * 0.1 for i in range(15)]  # 3.6秒の欠落
    for t, frame in _frames(times, size=32):
        ring.add(t, frame)
    event = rt.MeteorEvent(
        timestamp=datetime(2026, 10, 11, 3, 16, 4),
        start_time=1.0, end_time=5.5,
        start_point=(1, 1), end_point=(20, 20),
        peak_brightness=200.0, confidence=0.9, frames=[],
    )
    captured = {}

    def fake_write(path, frames, *, fps, size):
        captured["n"] = len(frames)
        captured["fps"] = fps
        captured["ids"] = [int(f[0, 0, 0]) for _, f in frames]
        return True

    monkeypatch.setattr(rt, "write_clip_with_fallback", fake_write)
    out_dir = tmp_path / "camera3"
    out_dir.mkdir()
    rt.save_meteor_event(event, ring, out_dir, fps=20.0, clip_margin_before=1.0, clip_margin_after=1.0)

    assert captured["fps"] == pytest.approx(10.0)          # ネゴシエーション値20ではない
    assert captured["n"] == 30 + 35                        # 全30枚＋欠落3.6秒分の静止35枚
    # 静止させるのは欠落直前のフレーム（index 14）。直後のフレームを繰り返すと、
    # 後の画像が実時刻より早く現れ流星の位置と時刻の対応が崩れる（第5回レビュー指摘16）
    before, after = (14 * 7) % 256, (15 * 7) % 256
    ids = captured["ids"]
    assert ids[:14] == [(i * 7) % 256 for i in range(14)]
    assert ids[14:50] == [before] * 36
    assert ids[50] == after
    assert ids[50:] == [(i * 7) % 256 for i in range(15, 30)]
    assert "欠落1か所を静止で補完(+35枚)" in capsys.readouterr().out


def test_capture_clock_bunched_arrivals_give_true_clip_fps():
    """束で届いても、撮影時刻から求めたクリップfpsは撮影fps（10fps）どおり"""
    clock = CaptureClock()
    ts = [clock.map(recv, pts)[0] for recv, pts in _bunched_arrivals(40)]

    frames = _frames(ts[3:])  # 起点が決まる最初の束を除く
    fps, repeats = plan_clip_frames(frames, default=20.0)
    assert fps == pytest.approx(10.0)
    assert repeats == [1] * len(frames)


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


def test_capture_clock_invalid_pts_without_known_step_uses_receive_time():
    """間隔がまだ分からない接続直後にPTSが無効なら、受信時刻で代用する"""
    clock = CaptureClock()
    t0, s0 = clock.map(0.0, 0.0)  # 接続1枚目の0は有効
    assert s0 == "pts"

    t1, s1 = clock.map(0.1, 0.0)  # 2枚目以降の0はPTS未取得とみなす
    t2, s2 = clock.map(0.2, float("nan"))
    t3, s3 = clock.map(0.3, None)
    t4, s4 = clock.map(0.4, -5.0)

    assert [s1, s2, s3, s4] == ["stalled"] * 4
    assert [t1, t2, t3, t4] == pytest.approx([0.1, 0.2, 0.3, 0.4])
    assert clock.n_fallback == 4
    assert clock.n_stalled == 4


def test_capture_clock_invalid_pts_in_bunch_is_interpolated():
    """束到着の途中でPTSが取れないフレームが混ざっても、撮影間隔どおりに並ぶ

    レビュー指摘: 受信時刻で代用すると後続が1ms間隔に詰まり脱落が増えていた。
    """
    clock = CaptureClock()
    pairs = _bunched_arrivals(60)
    ts = []
    for i, (recv, pts) in enumerate(pairs):
        if i >= 12 and i % 5 == 0:
            pts = 0.0  # PTS未取得
        ts.append(clock.map(recv, pts)[0])

    assert np.allclose(np.diff(ts)[6:], 0.1, atol=1e-6)
    assert clock.n_fallback == 9  # i=15,20,...,55
    assert clock.n_stalled == 0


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


def test_capture_clock_stalled_pts_falls_back_to_receive_time():
    """PTSが止まったままなら、推定はMAX_ESTIMATE_RUNまでで受信時刻に切り替える

    レビュー指摘: 上限がないと推定値が受信時刻から際限なく遅れ、時間軸が縮んでいた。
    """
    clock = CaptureClock()
    for i in range(10):
        clock.map(i * 0.1, i * 100.0)
    recvs = [1.0 + i * 0.1 for i in range(50)]
    results = [clock.map(r, 900.0) for r in recvs]  # PTSが900msで止まる
    ts = [t for t, _ in results]

    n_est = clock.MAX_ESTIMATE_RUN
    assert [s for _, s in results[:n_est]] == ["duplicate"] * n_est
    assert all(s == "stalled" for _, s in results[n_est:])
    assert ts[n_est:] == pytest.approx(recvs[n_est:])
    assert all(b > a for a, b in zip(ts, ts[1:]))
    assert clock.n_stalled == 50 - n_est
    assert clock.max_estimate_run == 50
    assert clock.n_reanchor == 0

    t, s = clock.map(6.0, 5100.0)  # PTSが再び進み始めたら戻る
    assert s == "pts"
    assert clock.estimate_run == 0


def test_capture_clock_duplicate_uses_median_per_frame_step():
    """推定に使う間隔は「1フレームあたり」の「中央値」である

    直前に実際のフレーム欠落（PTSが100ms進む）があっても、同一PTSの推定は
    通常の50msで進める。最新値や、フレーム数で割らない値を使うと崩れる。
    """
    clock = CaptureClock()
    pts_seq = [i * 50.0 for i in range(20)]           # 0..950ms、50ms間隔
    pts_seq += [1000.0, 1000.0, 1100.0]               # 同一PTS → 次で100ms（2フレーム分）
    pts_seq += [1150.0, 1250.0, 1250.0, 1350.0]       # 1200msのフレームが欠落 → 直後に同一PTS
    recv_seq = [0.3 + p / 1000.0 for p in pts_seq]
    recv_seq[21] = 0.3 + 1.100 - 0.001                # 同一PTSのフレームは次のフレームと束で届く
    recv_seq[25] = 0.3 + 1.350 - 0.001                # （受信時刻の上限で誤った推定が救われないように）
    ts = [clock.map(r, p)[0] for r, p in zip(recv_seq, pts_seq)]

    assert ts[21] - ts[20] == pytest.approx(0.05)
    assert ts[25] - ts[24] == pytest.approx(0.05)
    assert ts[26] - ts[25] == pytest.approx(0.05)
    assert clock.n_duplicate == 2


class _FakeCapture:
    """RTSPReader._read_loop を通すための偽のVideoCapture"""

    def __init__(self, script, now, on_end=None):
        self.script = list(script)  # (受信時刻, PTSミリ秒)
        self.now = now
        self.on_end = on_end
        self.pos = 0.0

    def isOpened(self):
        return True

    def read(self):
        if self.script:
            recv, pts = self.script.pop(0)
            self.now["t"] = recv
            self.pos = pts
            return True, np.zeros((4, 4, 3), dtype=np.uint8)
        if self.on_end:
            self.on_end()
        return False, None

    def get(self, prop):
        import cv2
        if prop == cv2.CAP_PROP_POS_MSEC:
            return self.pos
        if prop == cv2.CAP_PROP_FPS:
            return 20.0
        return 4

    def release(self):
        pass


def test_rtsp_reader_read_loop_uses_capture_clock_across_reconnect(monkeypatch):
    """_read_loopが撮影時刻を使い、再接続でPTSが0に戻っても時刻が単調に続く"""
    import meteor_detector_realtime as rt

    now = {"t": 100.0}
    reader = rt.RTSPReader("rtsp://fake", reconnect_delay=0.0)

    # 1回目の接続: 0.1秒ごとの撮影が3枚ずつ束で届く。最初の束は同時刻に届く
    first = [(100.0 + ((i // 3) * 3 + 2) * 0.1, i * 100.0) for i in range(12)]
    # 2回目の接続: PTSが0から始まり直す
    second = [(110.0 + i * 0.1, i * 100.0) for i in range(6)]
    caps = [
        _FakeCapture(first, now),
        _FakeCapture(second, now, on_end=reader.stopped.set),
    ]
    monkeypatch.setattr(rt.cv2, "VideoCapture", lambda url: caps.pop(0))
    monkeypatch.setattr(rt.time, "monotonic", lambda: now["t"])
    monkeypatch.setattr(rt.time, "sleep", lambda s: None)

    reader._read_loop()

    ts = []
    while not reader.queue.empty():
        ts.append(reader.queue.get_nowait()[0])

    assert len(ts) == 18
    assert all(b > a for a, b in zip(ts, ts[1:]))       # 接続直後の同時到着もMIN_STEPで単調
    assert np.allclose(np.diff(ts[3:12]), 0.1)          # 束で届いても撮影間隔どおり
    assert ts[12] > ts[11]
    assert np.allclose(np.diff(ts[12:]), 0.1)           # 再接続後も撮影間隔どおり
    assert reader.clock.n_reanchor == 0                 # new_session()で起点を捨てている
    assert reader.clock.n_stalled == 0


def test_capture_clock_frequent_duplicates_use_per_frame_step():
    """1フレームおきに同一PTSが付く場合も、1フレームあたり50msで補間する

    WestカメラはPTSの同一値が約3割ある。実測PTSの間隔（100ms）をそのまま
    間隔とみなすと、推定が受信時刻の上限に張り付いて束が崩れない。
    束の1枚目は2枚目を待って遅れるため、合わせ込みの量は単独ですぐ届いた
    フレームから決まる（4組に1組は1枚ずつ届く設定にする）。
    """
    clock = CaptureClock()
    ts = []
    for i in range(40):
        capture = i * 0.05
        pts = (i // 2) * 100.0                              # 0,0,100,100,200,200,...
        if (i // 2) % 4 == 0:
            recv = capture + 0.02                           # 1枚ずつすぐ届く
        else:
            recv = (i | 1) * 0.05 + 0.02 + (i % 2) * 0.001  # 2枚目の撮影後に束で届く
        ts.append(clock.map(recv, pts)[0])

    assert np.allclose(np.diff(ts)[2:], 0.05, atol=1e-6)
    assert clock.n_duplicate == 19  # 2枚目のPTS=0は接続2枚目以降の0なのでPTS無効扱い
    assert clock.n_fallback == 1


def test_capture_clock_resumes_after_camera_clock_freeze():
    """カメラ時計が止まり、止まった値から再開しても詰まらない（再レビュー指摘7）"""
    clock = CaptureClock()
    for i in range(20):
        clock.map(i * 0.1, i * 100.0)
    for i in range(50):  # 5秒間PTSが1900msで止まる
        clock.map(2.0 + i * 0.1, 1900.0)
    ts = [clock.map(7.0 + i * 0.1, 2000.0 + i * 100.0)[0] for i in range(30)]  # 止まった値から再開

    assert np.allclose(np.diff(ts), 0.1, atol=1e-6)
    assert ts[0] == pytest.approx(7.0)


def test_rtsp_reader_logs_stall_once_and_reports_clock(monkeypatch, capsys):
    """PTSが止まったらWARNは1回、切断時にINFOで算出状況を出す。接続直後の1回は警告しない"""
    import meteor_detector_realtime as rt

    now = {"t": 100.0}
    reader = rt.RTSPReader("rtsp://fake", reconnect_delay=0.0)
    script = [(100.0, 0.0), (100.1, 0.0)]                        # 接続2枚目が同一PTS（想定内）
    script += [(100.2 + i * 0.1, 200.0 + i * 100.0) for i in range(10)]
    script += [(101.2 + i * 0.1, 1100.0) for i in range(8)]      # PTSが止まる
    caps = [_FakeCapture(script, now, on_end=reader.stopped.set)]
    monkeypatch.setattr(rt.cv2, "VideoCapture", lambda url: caps.pop(0))
    monkeypatch.setattr(rt.time, "monotonic", lambda: now["t"])
    monkeypatch.setattr(rt.time, "sleep", lambda s: None)

    reader._read_loop()
    out = capsys.readouterr().out

    assert out.count("続けて使えないため受信時刻で代用") == 1
    assert out.count("[INFO] フレーム時刻:") == 1
    assert "推定の最大連続8" in out
    assert reader.clock.max_estimate_run == 0  # 出力時にリセットされる


def test_capture_clock_keeps_bunch_correction_after_freeze_recovery():
    """時計停止からの取り直しは1回だけで、その後の束到着は撮影間隔どおりに並ぶ"""
    clock = CaptureClock()
    for i in range(20):
        clock.map(i * 0.1, i * 100.0)
    for i in range(10):  # 1秒間PTSが1900msで止まる
        clock.map(2.0 + i * 0.1, 1900.0)
    pairs = [(recv + 3.0, pts + 2000.0) for recv, pts in _bunched_arrivals(60)]  # 再開後は束で届く
    ts = [clock.map(recv, pts)[0] for recv, pts in pairs]

    assert np.allclose(np.diff(ts)[6:], 0.1, atol=1e-6)


def test_capture_clock_new_session_resets_estimate_run():
    """切断をまたいで推定の連続数を持ち越さない"""
    clock = CaptureClock()
    for i in range(10):
        clock.map(i * 0.1, i * 100.0)
    for i in range(6):
        clock.map(1.0 + i * 0.1, 900.0)  # PTSが止まったまま切断
    assert clock.estimate_run == 6

    clock.new_session()
    assert clock.estimate_run == 0
