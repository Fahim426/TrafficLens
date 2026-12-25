"""Draw tracking and counting results on top of a frame."""

import cv2
import numpy as np

from .tracking import shown_name

# Blue, green, red order, as OpenCV expects.
COLORS = {
    "person": (80, 200, 255),
    "bicycle": (255, 200, 80),
    "motorcycle": (255, 120, 200),
    "car": (90, 220, 90),
    "bus": (80, 120, 255),
    "truck": (230, 230, 90),
}
WHITE, RED, LINE = (240, 240, 240), (80, 80, 255), (0, 220, 255)
FONT = cv2.FONT_HERSHEY_SIMPLEX


def text_box(frame, text, x, y, color, scale):
    """Dark text on a coloured strip whose bottom-left corner is (x, y). Returns its height."""
    thickness = max(1, round(scale * 2))
    (width, height), base = cv2.getTextSize(text, FONT, scale, thickness)
    y = max(y, height + base + 2)
    x = max(0, min(x, frame.shape[1] - width - 6))
    cv2.rectangle(frame, (x, y - height - base - 2), (x + width + 6, y), color, -1)
    cv2.putText(frame, text, (x + 3, y - base), FONT, scale, (20, 20, 20), thickness, cv2.LINE_AA)
    return height + base + 2


def draw_line(frame, line, numbers=False, flash=False, title="", title_color=COLORS["person"]):
    """Draw a counting line with an arrow for each direction, and a title if given."""
    height, width = frame.shape[:2]
    size = np.array([width, height], float)
    start, end = np.array(line.start) * size, np.array(line.end) * size
    along = end - start
    normal = np.array([-along[1], along[0]]) / max(np.hypot(*along), 1)
    unit = min(width, height)
    thickness = max(2, unit // 360)
    point = lambda p: tuple(int(v) for v in p)
    cv2.line(frame, point(start), point(end), WHITE if flash else LINE, thickness * (3 if flash else 1))
    for number, (sign, spot) in enumerate(((1, 0.4), (-1, 0.6))):
        base = start + spot * along
        tip = base + sign * normal * unit * 0.07
        cv2.arrowedLine(frame, point(base), point(tip), LINE, thickness, cv2.LINE_AA, tipLength=0.35)
        label = str(number + 1) if numbers and line.directions[number] in "12" else line.directions[number]
        scale = max(0.5, unit / 1080 * 0.8)
        (text_width, text_height), _ = cv2.getTextSize(label, FONT, scale, max(1, round(scale * 2)))
        # Put the label beyond the arrow tip, whichever way the arrow points.
        way = sign * normal
        x, y = point(tip + way * unit * 0.02)
        x -= int((1 - way[0]) / 2 * (text_width + 6))
        y += int((1 + way[1]) / 2 * (text_height + 8))
        text_box(frame, label, x, y, LINE, scale)
    if title:
        top = start if start[1] < end[1] else end
        text_box(frame, title, *point(top), title_color, max(0.5, unit / 1080 * 0.8))


def draw(frame, tracks, fps: float, device: str, counted=(), panel=(), warning="",
         keys="Space pauses, Q quits"):
    """Add boxes, class names, temporary IDs, processing FPS and running totals."""
    scale = max(0.5, frame.shape[0] / 1080 * 0.8)
    line = max(2, round(scale * 3))
    for track in tracks:
        color = COLORS[track.class_name]
        left, top, right, bottom = track.box
        done = track.track_id in counted
        cv2.rectangle(frame, (left, top), (right, bottom), color, line * 2 if done else line)
        label = f"{shown_name(track.class_name)} #{track.track_id}{' COUNTED' if done else ''}"
        text_box(frame, label, left, top, color, scale)
    status = f"Processing {fps:.1f} FPS on {'GPU' if device.startswith('cuda') else 'CPU'} | {keys}"
    y = text_box(frame, status, 0, 0, WHITE, scale)
    for text in panel:
        y += int(36 * scale) + 4
        text_box(frame, text, 0, y, WHITE, scale)
    if warning:
        text_box(frame, warning, 0, frame.shape[0] - 4, RED, scale * 1.2)
    return frame
