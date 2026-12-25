"""Phase 3 checks that need no network: settings, reconnecting, live totals, check clips."""

import csv
import threading
import time
from datetime import datetime

import cv2
import numpy as np
import pytest

import main
from trafficlens import live
from trafficlens.clock import INDIA
from trafficlens.counting import Crossing
from trafficlens.live import LiveCamera, load_camera
from trafficlens.recording import CheckClip, delete_old_clips
from trafficlens.results import Totals
from trafficlens.scene import Line, Scene

SCENE = Scene(Line((0.5, 0.0), (0.5, 1.0), ("left", "right")), 16 / 9)


def env(tmp_path, url="rtsp://10.0.0.5:554/live", user="admin", password="s3cret"):
    path = tmp_path / ".env"
    path.write_text(f"# note\nCAMERA_URL={url}\nCAMERA_USER={user}\nCAMERA_PASSWORD={password}\n", encoding="utf-8-sig")
    return path


def test_settings_encode_the_password_and_never_show_it(tmp_path):
    settings = load_camera(env(tmp_path, password="p@ss/w#rd=1"))
    assert settings.url == "rtsp://admin:p%40ss%2Fw%23rd%3D1@10.0.0.5:554/live"
    assert (settings.host, settings.port) == ("10.0.0.5", 554)
    assert "p@ss" not in repr(settings) and "p%40" not in repr(settings)


@pytest.mark.parametrize("url", ["", "http://10.0.0.5/x", "10.0.0.5", "rtsp://admin:s3cret@10.0.0.5/x",
                                 "rtsp://10.0.0.5:port/x", "rtsp://192.168.1.50:554/your/camera/path"])
def test_bad_settings_are_explained_without_secrets(tmp_path, url):
    with pytest.raises(ValueError) as error:
        load_camera(env(tmp_path, url=url))
    assert "CAMERA_URL" in str(error.value) and "s3cret" not in str(error.value)


def test_missing_settings_and_missing_line(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(main, "ENV_FILE", tmp_path / ".env")
    assert main.main(["--live", "--no-window"]) == 2
    assert ".env.example" in capsys.readouterr().err
    env(tmp_path)
    assert main.main(["--live", "--no-window", "--scene", str(tmp_path / "none.json")]) == 2
    assert "--setup" in capsys.readouterr().err


class FakeCapture:
    """Gives a number of frames, then fails."""

    def __init__(self, frames, opened=True, pause=0.005):
        self.left, self.opened, self.pause = frames, opened, pause

    def isOpened(self):
        return self.opened

    def read(self):
        time.sleep(self.pause)
        self.left -= 1
        return self.left >= 0, np.full((90, 160, 3), max(self.left, 0) % 255, np.uint8)

    def release(self):
        pass


def fake_camera(opener, reachable=lambda _: True):
    log = []
    return LiveCamera(live.CameraSettings("rtsp://secret", "cam", 554), opener, reachable, log.append), log


def test_only_the_newest_frame_is_kept():
    camera, _ = fake_camera(lambda _: FakeCapture(10_000))
    camera.start()
    try:
        _, first, _ = camera.wait_newer(0, 2)
        time.sleep(0.3)  # slow processing
        _, second, arrived = camera.wait_newer(first, 2)
        assert second > first + 5  # older frames were skipped, not queued
        assert time.perf_counter() - arrived < 0.1
        assert camera.status() == "connected" and camera.incoming_fps() > 20
    finally:
        camera.stop()
    assert not camera.thread.is_alive()


def waits(monkeypatch, opener, reachable, count):
    """Run the camera without really waiting, and return the delays it chose."""
    camera, log = fake_camera(opener, reachable)
    chosen = []

    def wait(delay):
        chosen.append(delay)
        return len(chosen) >= count

    monkeypatch.setattr(camera.stopping, "wait", wait)
    camera._run()
    return chosen, log


def test_delays_grow_and_stay_limited(monkeypatch):
    delays, log = waits(monkeypatch, None, lambda _: False, 8)
    assert delays == [1, 2, 4, 8, 16, 30, 30, 30]
    assert len(log) == 1 and "cannot reach" in log[0]  # one message, not one per try


def test_wrong_password_is_tried_slowly(monkeypatch):
    delays, log = waits(monkeypatch, lambda _: FakeCapture(0, opened=False), lambda _: True, 9)
    assert delays == [5, 10, 20, 40, 80, 160, 300, 300, 300]
    assert "CAMERA_PASSWORD" in log[0] and "secret" not in "".join(log)


def test_delay_resets_after_a_steady_connection(monkeypatch):
    monkeypatch.setattr(live, "STEADY_SECONDS", 0.05)
    tries = iter([False, False, False, True, False])
    delays, _ = waits(monkeypatch, lambda _: FakeCapture(30), lambda _: next(tries), 5)
    assert delays == [1, 2, 4, 1, 2]


def test_frozen_picture_is_noticed(monkeypatch):
    monkeypatch.setattr(live, "STALL_SECONDS", 0.2)
    release = threading.Event()

    class Freezes(FakeCapture):
        def read(self):
            if self.left <= 1:
                release.wait(5)
                return False, None
            return super().read()

    camera, _ = fake_camera(lambda _: Freezes(5))
    camera.start()
    time.sleep(0.6)
    assert camera.status() == "no picture"
    release.set()
    camera.stop()


def test_live_totals_use_clock_minutes_and_record_gaps(tmp_path):
    start = datetime(2026, 1, 5, 10, 0, 30, tzinfo=INDIA).timestamp()
    totals = Totals(SCENE, live=True, start=start)
    for i in range(41):  # first picture 5 s after starting, then 20 s of video
        totals.see_frame(start + 5 + i * 0.5)
    totals.add(Crossing(start + 10, "vehicle", "car", 1, 7))
    totals.see_frame(start + 150)  # back after a long outage
    totals.see_frame(start + 150.5)
    totals.finish(start + 170)  # and lost again until the end
    files = {p.name: list(csv.DictReader(p.open(encoding="utf-8-sig"))) for p in totals.export(tmp_path, "x")}
    rows = files["x_vehicles.csv"]
    assert [(r["minute_start"], r["seconds_covered"], r["total_vehicles"]) for r in rows if r["direction"] == "right"] == [
        ("2026-01-05 10:00", "20.0", "1"), ("2026-01-05 10:01", "0", ""),
        ("2026-01-05 10:02", "0", ""), ("2026-01-05 10:03", "0.5", "0")]
    assert [(g["from"][-8:], g["to"][-8:]) for g in files["x_gaps.csv"]] == [
        ("10:00:30", "10:00:35"), ("10:00:55", "10:03:00"), ("10:03:00", "10:03:20")]


def test_check_clip_plays_at_real_speed_and_is_limited(tmp_path):
    clip = CheckClip(tmp_path, 99, 1000.0)
    assert clip.ends == 1600.0  # never more than 10 minutes
    clip = CheckClip(tmp_path, 0.05, 1000.0)
    for t in (1000.0, 1000.1, 1000.2, 1002.0, 1002.9):  # uneven arrival
        clip.add(np.zeros((720, 1280, 3), np.uint8), t)
    path = clip.close()
    video = cv2.VideoCapture(str(path))
    assert video.get(cv2.CAP_PROP_FRAME_COUNT) / video.get(cv2.CAP_PROP_FPS) == pytest.approx(2.93, abs=0.1)
    video.release()
    assert not list(tmp_path.glob("*.part.mp4"))


def test_only_old_check_clips_are_deleted(tmp_path):
    names = ["check_20260101_100000.mp4", "check_20260101_100000.part.mp4", "check_20260109_100000.mp4",
             "check_20260101_100000_vehicles.csv", "check_holiday.mp4", "road.mp4"]
    for name in names:
        (tmp_path / name).write_text("x")
    assert sorted(delete_old_clips(tmp_path, datetime(2026, 1, 10))) == sorted(names[:2])
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted(names[2:])


class Quiet:
    """A tracker that sees nothing."""

    def update(self, frame):
        return []


def test_a_stuck_window_does_not_stop_counting(tmp_path, monkeypatch, capsys):
    camera, _ = fake_camera(lambda _: FakeCapture(10_000, pause=0.02))
    camera.start()
    args = main.parse_args(["--live", "--output", str(tmp_path)])
    args.recordings = tmp_path
    view = main.LiveView(args, camera, Quiet(), "cpu", Scene(SCENE.vehicle_line, 16 / 9))
    counted = []

    def stuck():  # like a window title bar being held for a second
        before = len(view.processed)
        time.sleep(1)
        counted.append(len(view.processed) - before)
        return True

    monkeypatch.setattr(view, "draw", stuck)
    view.run()
    camera.stop()
    assert counted[0] > 20
    assert list(tmp_path.glob("live_*_vehicles.csv"))


def test_a_problem_while_counting_is_reported_and_results_kept(tmp_path):
    class Breaks(Quiet):
        calls = 0

        def update(self, frame):
            self.calls += 1
            if self.calls > 5:
                raise RuntimeError("graphics card problem")
            return []

    camera, _ = fake_camera(lambda _: FakeCapture(10_000))
    camera.start()
    args = main.parse_args(["--live", "--no-window", "--output", str(tmp_path)])
    args.recordings = tmp_path
    with pytest.raises(RuntimeError, match="graphics card"):
        main.LiveView(args, camera, Breaks(), "cpu", SCENE).run()
    camera.stop()
    assert list(tmp_path.glob("live_*_vehicles.csv"))


@pytest.mark.parametrize("fps, slow", [(25, False), (15, False), (10, True)])
def test_slow_counting_warns_and_is_saved(tmp_path, capsys, monkeypatch, fps, slow):
    camera, _ = fake_camera(None)
    args = main.parse_args(["--live", "--no-window"])
    args.recordings = tmp_path
    view = main.LiveView(args, camera, Quiet(), "cpu", SCENE)
    view.started = 6000.0
    for i in range(fps * 12):
        view.process(np.zeros((90, 160, 3), np.uint8), 6000 + i / fps)
    assert view.too_slow() is slow
    assert ("fast vehicles can be missed" in capsys.readouterr().out) is slow
    assert view.counting.totals.rows("vehicle")[0]["frames_per_second"] == pytest.approx(fps, abs=0.2)


def test_recording_is_never_on_by_default():
    assert main.parse_args(["--live"]).record_minutes == 0
    for bad in (["--video", "x.mp4", "--record-minutes", "5"], ["--live", "--record-minutes", "11"], ["--live", "--video", "x"]):
        with pytest.raises(SystemExit):
            main.parse_args(bad)
