"""The whole live program against a pretend RTSP camera on this computer."""

import csv
import time

import cv2
import numpy as np
import pytest

import main
from rtsp_camera import FFMPEG, PretendCamera
from trafficlens.scene import Line, Scene, save_scene
from trafficlens.tracking import Track

pytestmark = pytest.mark.skipif(FFMPEG is None, reason="ffmpeg is not installed")
PASSWORD = "p@ss/w#rd 1"


@pytest.fixture
def setup(tmp_path, monkeypatch):
    """A clip where one white block crosses the middle left to right every 2 seconds."""
    clip = tmp_path / "block.mp4"
    writer = cv2.VideoWriter(str(clip), cv2.VideoWriter_fourcc(*"mp4v"), 15, (640, 360))
    for i in range(30):
        frame = np.full((360, 640, 3), 40, np.uint8)
        x = 40 + i * 19
        cv2.rectangle(frame, (x - 25, 150), (x + 25, 200), (255, 255, 255), -1)
        writer.write(frame)
    writer.release()
    save_scene(Scene(Line((0.5, 0.0), (0.5, 1.0), ("left", "right")), 640 / 360), tmp_path / "live.json")
    camera = PretendCamera(clip, tmp_path, password=PASSWORD)
    env = tmp_path / ".env"
    monkeypatch.setattr(main, "ENV_FILE", env)
    monkeypatch.setattr(main, "ROOT", tmp_path)

    def write(password=PASSWORD):
        env.write_text(f"CAMERA_URL=rtsp://127.0.0.1:{camera.port}/live\nCAMERA_USER=viewer\nCAMERA_PASSWORD={password}\n")

    write()
    yield camera, tmp_path, write
    camera.close()


class BlockTracker:
    """Finds the white block, runs planned events, then presses Ctrl+C."""

    events: list = []
    seconds = 0.0

    def __init__(self, *_):
        self.started, self.track_id, self.x, self.todo = None, 1, 0, list(self.events)

    def update(self, frame):
        if not frame.any():
            return []  # warm-up
        now = time.perf_counter()
        self.started = self.started or now
        while self.todo and now - self.started > self.todo[0][0]:
            self.todo.pop(0)[1]()
        if now - self.started > self.seconds:
            raise KeyboardInterrupt
        columns = np.where(frame[175, :, 0] > 150)[0]
        if not len(columns):
            return []
        x = int(columns.mean())
        if x < self.x - 100:
            self.track_id += 1  # the clip started again, so this is a new vehicle
        self.x = x
        return [Track(self.track_id, "car", 0.9, (x - 25, 150, x + 25, 200))]


def go(monkeypatch, folder, seconds, events=(), *options):
    BlockTracker.seconds, BlockTracker.events = seconds, events
    monkeypatch.setattr(main, "RoadTracker", BlockTracker)
    return main.main(["--live", "--no-window", "--device", "cpu", "--scene", str(folder / "live.json"),
                      "--output", str(folder / "out"), *options])


def read(folder, pattern):
    [path] = folder.glob(pattern)
    return list(csv.DictReader(path.open(encoding="utf-8-sig")))


def test_counts_survive_a_lost_connection(setup, monkeypatch, capsys):
    camera, folder, _ = setup
    assert go(monkeypatch, folder, 11, [(5, camera.drop_viewers)]) == 0
    text = capsys.readouterr().out
    assert "connection lost" in text and text.count("connected (640x360)") == 2
    assert PASSWORD not in text and "p%40ss" not in text
    rows = read(folder, "out/*_vehicles.csv")
    right = sum(int(r["total_vehicles"] or 0) for r in rows if r["direction"] == "right")
    left = sum(int(r["total_vehicles"] or 0) for r in rows if r["direction"] == "left")
    assert 3 <= right <= 6 and left == 0
    assert any(float(g["seconds_missing"]) > 1 for g in read(folder, "out/*_gaps.csv"))
    assert not (folder / "recordings").exists()  # nothing recorded unless asked


def test_clip_and_its_counts_agree(setup, monkeypatch, capsys):
    _, folder, _ = setup
    assert go(monkeypatch, folder, 9, (), "--record-minutes", "0.1") == 0
    assert "RECORDING VIDEO" in capsys.readouterr().out
    [clip] = (folder / "recordings").glob("check_*.mp4")
    video, seen, previous = cv2.VideoCapture(str(clip)), 0, None
    while True:
        ok, frame = video.read()
        if not ok:
            break
        columns = np.where(frame[175, :, 0] > 150)[0]
        x = columns.mean() if len(columns) else previous
        seen += previous is not None and previous < 320 <= x
        previous = x
    video.release()
    counted = sum(int(r["total_vehicles"] or 0) for r in read(folder, "recordings/*_vehicles.csv"))
    assert counted >= 2 and abs(seen - counted) <= 1  # one may be on the line as the clip ends


def test_wrong_password(setup, monkeypatch, capsys):
    camera, folder, write = setup
    write("wrong-one")
    waits = []
    original = main.LiveCamera.wait_newer

    def impatient(self, number, timeout):
        waits.append(1)
        if len(waits) > 12:
            raise KeyboardInterrupt
        return original(self, number, timeout)

    monkeypatch.setattr(main.LiveCamera, "wait_newer", impatient)
    assert go(monkeypatch, folder, 5) == 0
    text = capsys.readouterr().out
    assert "camera refused" in text and "wrong-one" not in text
    assert camera.refused == 1  # not hammering the camera
    assert "No picture was received" in text
