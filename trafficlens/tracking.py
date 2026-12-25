"""Choose the processor, load YOLO and track road users from frame to frame."""

import os
import shutil
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODELS_DIR = ROOT / "models"

# Must be set before ultralytics is imported. Settings stay inside this project,
# and ultralytics may not install packages by itself.
os.environ.setdefault("YOLO_CONFIG_DIR", str(ROOT / ".ultralytics"))
os.environ.setdefault("YOLO_AUTOINSTALL", "false")

MODEL_NAMES = ("yolo11s", "yolo11n")

# Frames are shrunk to this width before detection. At 640, motorcycles riding side by
# side can blur into one. 960 separates them and still runs at about 30 FPS on a GTX 1650.
DETAIL = {"high": 960, "normal": 640}

# COCO class numbers used by the standard YOLO models.
CLASSES = {
    0: "person",
    1: "bicycle",
    2: "car",
    3: "motorcycle",
    5: "bus",
    7: "truck",
}

# The model has no autorickshaw class and usually calls autos "truck".
# Real trucks land in the same group, so the shown name covers both.
SHOWN_NAMES = {"truck": "auto/truck"}


def shown_name(class_name: str) -> str:
    return SHOWN_NAMES.get(class_name, class_name)


@dataclass(frozen=True)
class Track:
    """One tracked road user in one frame. Coordinates are pixels."""

    track_id: int
    class_name: str
    confidence: float
    box: tuple[int, int, int, int]  # left, top, right, bottom


def choose_device(requested: str = "auto") -> tuple[str, str]:
    """Return (device, message). Falls back to CPU and says why."""
    if requested == "cpu":
        return "cpu", "Using CPU because you asked for it."

    import torch

    if torch.cuda.is_available():
        return "cuda:0", f"Using GPU: {torch.cuda.get_device_name(0)}"

    if torch.version.cuda is None and shutil.which("nvidia-smi"):
        reason = "PyTorch is the CPU-only build. Run setup.bat again to install the CUDA build."
    elif shutil.which("nvidia-smi"):
        reason = "PyTorch cannot use the NVIDIA GPU. Update the NVIDIA driver and restart."
    else:
        reason = "No NVIDIA GPU was found."
    return "cpu", f"WARNING: using CPU, which is slower. {reason}"


class RoadTracker:
    """YOLO detection plus ByteTrack. Use one instance per video."""

    def __init__(self, model_name: str, device: str, detail: str = "auto"):
        if detail == "auto":
            detail = "high" if device.startswith("cuda") else "normal"
        self.size = DETAIL[detail]
        # Turn usage analytics off before importing YOLO, which reads this setting once.
        from ultralytics import settings

        if settings.get("sync"):
            settings.update({"sync": False})
        from ultralytics import YOLO

        MODELS_DIR.mkdir(exist_ok=True)
        weights = MODELS_DIR / f"{model_name}.pt"
        if not weights.exists():
            print(
                f"Downloading the {model_name} model once from the official Ultralytics "
                f"GitHub releases to {weights}. Your video is not uploaded."
            )
        self.model = YOLO(str(weights))
        self.device = device

    def update(self, frame) -> list[Track]:
        """Process the next frame and return the road users being tracked."""
        result = self.model.track(
            frame,
            persist=True,
            tracker="bytetrack.yaml",
            classes=list(CLASSES),
            device=self.device,
            imgsz=self.size,
            verbose=False,
        )[0]
        boxes = result.boxes
        if boxes is None or boxes.id is None:
            return []
        return [
            Track(int(track_id), CLASSES[int(cls)], float(conf), tuple(int(v) for v in xyxy))
            for track_id, cls, conf, xyxy in zip(
                boxes.id.tolist(), boxes.cls.tolist(), boxes.conf.tolist(), boxes.xyxy.tolist()
            )
        ]
