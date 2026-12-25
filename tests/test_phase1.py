"""Phase 1 checks. Run with: .\\.venv\\Scripts\\python.exe -m pytest"""

import shutil
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import main
from trafficlens.display import draw
from trafficlens.tracking import CLASSES, MODELS_DIR, RoadTracker, Track, choose_device


def write_clip(path, frames, fps=15):
    height, width = frames[0].shape[:2]
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (width, height))
    assert writer.isOpened()
    for frame in frames:
        writer.write(frame)
    writer.release()
    return path


class FakeTracker:
    def __init__(self, *_):
        self.calls = 0

    def update(self, frame):
        self.calls += 1
        return [Track(1, "car", 0.9, (10, 10, 60, 40))]


def test_missing_file_gives_clear_error(capsys):
    assert main.main(["--video", "inputs/does-not-exist.mp4"]) == 2
    assert "Video not found" in capsys.readouterr().err


def test_file_that_is_not_a_video_gives_clear_error(tmp_path, capsys):
    fake = tmp_path / "road.mp4"
    fake.write_text("this is not a video")
    assert main.main(["--video", str(fake)]) == 2
    assert "could not be read as a video" in capsys.readouterr().err


def test_every_frame_is_processed_once(tmp_path):
    frames = [np.full((120, 160, 3), i * 10, np.uint8) for i in range(12)]
    capture, first = main.open_video(write_clip(tmp_path / "clip.mp4", frames))
    tracker = FakeTracker()
    count, _, finished = main.play(capture, first, tracker, "cpu", show=False)
    capture.release()
    assert (count, tracker.calls, finished) == (12, 12, True)


def test_q_stops_playback(tmp_path, monkeypatch):
    frames = [np.zeros((120, 160, 3), np.uint8)] * 12
    capture, first = main.open_video(write_clip(tmp_path / "clip.mp4", frames))
    monkeypatch.setattr(main.cv2, "imshow", lambda *_: None)
    monkeypatch.setattr(main.cv2, "waitKey", lambda _: ord("q"))
    count, _, finished = main.play(capture, first, FakeTracker(), "cpu", show=True)
    capture.release()
    assert (count, finished) == (1, False)


def test_gpu_is_used_when_available(monkeypatch):
    import torch

    monkeypatch.setattr(torch.cuda, "is_available", lambda: True)
    monkeypatch.setattr(torch.cuda, "get_device_name", lambda _: "Test GPU")
    assert choose_device() == ("cuda:0", "Using GPU: Test GPU")
    assert choose_device("cpu")[0] == "cpu"


@pytest.mark.parametrize(
    "torch_cuda, nvidia_smi, expected",
    [
        (None, "nvidia-smi.exe", "CPU-only build"),
        ("12.6", "nvidia-smi.exe", "Update the NVIDIA driver"),
        (None, None, "No NVIDIA GPU"),
    ],
)
def test_cpu_fallback_says_why(monkeypatch, torch_cuda, nvidia_smi, expected):
    import torch

    monkeypatch.setattr(torch.cuda, "is_available", lambda: False)
    monkeypatch.setattr(torch.version, "cuda", torch_cuda)
    monkeypatch.setattr(shutil, "which", lambda _: nvidia_smi)
    device, message = choose_device()
    assert device == "cpu"
    assert "WARNING" in message and expected in message


@pytest.mark.parametrize("class_name", CLASSES.values())
def test_every_class_can_be_drawn(class_name):
    frame = np.zeros((1080, 1920, 3), np.uint8)
    draw(frame, [Track(7, class_name, 0.8, (100, 0, 400, 300))], 25.0, "cpu")
    assert frame.any()


def test_detail_depends_on_the_computer(monkeypatch):
    import ultralytics

    monkeypatch.setattr(ultralytics, "YOLO", lambda _: None)
    sizes = [RoadTracker("yolo11s", *options).size for options in
             (("cuda:0",), ("cpu",), ("cuda:0", "normal"), ("cpu", "high"))]
    assert sizes == [960, 640, 640, 960]


@pytest.mark.skipif(not (MODELS_DIR / "yolo11s.pt").exists(), reason="yolo11s not downloaded yet")
def test_real_model_keeps_ids_while_the_scene_moves(tmp_path):
    """Pan slowly across a real street photo; the bus must keep a single ID."""
    from ultralytics.utils import ASSETS

    photo = cv2.imread(str(ASSETS / "bus.jpg"))
    height, width = photo.shape[:2]
    frames = [photo[: height // 2 * 2, x : x + width - 80].copy() for x in range(0, 80, 4)]
    capture, frame = main.open_video(write_clip(tmp_path / "street.mp4", frames))
    tracker = RoadTracker("yolo11s", choose_device()[0])
    bus_ids, people = set(), 0
    ok, seen = True, 0
    while ok:
        tracks = tracker.update(frame)
        bus_ids |= {t.track_id for t in tracks if t.class_name == "bus"}
        people = max(people, sum(t.class_name == "person" for t in tracks))
        seen += 1
        ok, frame = capture.read()
    capture.release()

    from ultralytics.utils.events import events

    assert not events.enabled, "usage analytics must stay off"
    assert seen == len(frames)
    assert len(bus_ids) == 1
    assert people >= 3
