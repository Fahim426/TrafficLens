"""Notice when the camera has moved since the counting line was drawn.

The setup stores a few hundred anonymous feature points, not a picture.
"""

import cv2
import numpy as np

WIDTH = 960  # frames are compared at this width
MAX_SHIFT = 0.015  # of the frame width, about 29 pixels at 1080p
MIN_MATCHES = 25


def _features(frame):
    height, width = frame.shape[:2]
    small = cv2.resize(frame, (WIDTH, round(height * WIDTH / width)))
    grey = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    return cv2.ORB_create(800).detectAndCompute(grey, None)


def describe_view(frame) -> dict:
    points, codes = _features(frame)
    if codes is None:
        return {"points": [], "codes": ""}
    return {"points": [[round(v, 1) for v in p.pt] for p in points], "codes": codes.tobytes().hex()}


class ViewChecker:
    """Compares frames with the saved view. Two bad checks in a row are needed to warn."""

    def __init__(self, scene):
        view = scene.view or {"points": [], "codes": ""}
        self.points = np.array(view["points"], np.float32).reshape(-1, 2)
        self.codes = np.frombuffer(bytes.fromhex(view["codes"]), np.uint8).reshape(-1, 32)
        size = np.array([WIDTH, WIDTH / scene.aspect], np.float32)
        lines = [*scene.road_lines, *(walk.line for walk in scene.walk_lines)]
        ends = [end for line in lines for end in (line.start, line.end)]
        self.ends = np.array(ends, np.float32) * size
        self.previous = "ok"
        self.status = "ok"

    def measure(self, frame) -> float | None:
        """How far the lines have shifted, as a share of frame width. None if unclear."""
        points, codes = _features(frame)
        if codes is None or len(self.codes) < MIN_MATCHES:
            return None
        matches = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=True).match(self.codes, codes)
        matches = [m for m in matches if m.distance < 50]
        if len(matches) < MIN_MATCHES:
            return None
        old = self.points[[m.queryIdx for m in matches]]
        new = np.array([points[m.trainIdx].pt for m in matches], np.float32)
        move, good = cv2.estimateAffinePartial2D(old, new, ransacReprojThreshold=3)
        if move is None or good.sum() < MIN_MATCHES:
            return None
        moved = self.ends @ move[:, :2].T + move[:, 2]
        return float(np.linalg.norm(moved - self.ends, axis=1).max() / WIDTH)

    def check(self, frame) -> str:
        """Return "ok", "moved" or "unclear"."""
        shift = self.measure(frame)
        now = "unclear" if shift is None else "moved" if shift > MAX_SHIFT else "ok"
        if now == "ok" or self.previous != "ok":
            self.status = now
        self.previous = now
        return self.status
