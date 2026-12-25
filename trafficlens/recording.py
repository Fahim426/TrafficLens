"""Short local clips for checking live counts by hand. Used only when asked for."""

import re
import shutil
from datetime import datetime, timedelta
from pathlib import Path

import cv2

from .clock import INDIA, stamp

MAX_MINUTES = 10
KEEP_DAYS = 7
FPS = 15
WIDTH = 1280
MIN_FREE_BYTES = 3 * 1024**3
NAME = re.compile(r"check_(\d{8}_\d{6})\.(?:mp4|part\.mp4)")


def delete_old_clips(folder: Path, now: datetime | None = None) -> list[str]:
    """Delete this app's own check clips once they are over KEEP_DAYS old."""
    now = now or datetime.now(INDIA).replace(tzinfo=None)
    deleted = []
    for path in folder.glob("check_*.mp4") if folder.exists() else []:
        match = NAME.fullmatch(path.name)
        if match and now - datetime.strptime(match[1], "%Y%m%d_%H%M%S") > timedelta(days=KEEP_DAYS):
            try:
                path.unlink()
                deleted.append(path.name)
            except OSError:
                pass  # open in a player, so it is tried again later
    return deleted


class CheckClip:
    """Records what the counter sees, without boxes, with the clock time in the corner."""

    def __init__(self, folder: Path, minutes: float, started: float):
        folder.mkdir(parents=True, exist_ok=True)
        if shutil.disk_usage(folder).free < MIN_FREE_BYTES:
            raise ValueError("Less than 3 GB of disk space is free, so no clip was recorded.")
        self.started, self.ends = started, started + min(minutes, MAX_MINUTES) * 60
        self.stem = stamp(started, "check_%Y%m%d_%H%M%S")
        self.path = folder / f"{self.stem}.mp4"
        self.part = folder / f"{self.stem}.part.mp4"
        self.writer = None
        self.written = 0

    def add(self, frame, now: float):
        height, width = frame.shape[:2]
        size = (min(WIDTH, width) // 2 * 2, round(height * min(WIDTH, width) / width) // 2 * 2)
        if self.writer is None:
            self.writer = cv2.VideoWriter(str(self.part), cv2.VideoWriter_fourcc(*"mp4v"), FPS, size)
            if not self.writer.isOpened():
                raise ValueError("The check clip could not be created.")
        image = cv2.resize(frame, size)
        text = stamp(now)
        for color, thickness in (((0, 0, 0), 4), ((255, 255, 255), 1)):
            cv2.putText(image, text, (8, size[1] - 10), cv2.FONT_HERSHEY_SIMPLEX, 0.6, color, thickness, cv2.LINE_AA)
        # Repeat frames where needed, so the clip plays at real speed.
        due = int((min(now, self.ends) - self.started) * FPS) + 1
        for _ in range(due - self.written):
            self.writer.write(image)
        self.written = max(self.written, due)

    def close(self) -> Path | None:
        if self.writer is None:
            return None
        self.writer.release()
        self.writer = None
        self.part.replace(self.path)
        return self.path
