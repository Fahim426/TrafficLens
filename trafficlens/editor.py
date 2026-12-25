"""Draw the counting setup by clicking on a paused frame."""

import cv2
import numpy as np

from .display import LINE, draw_line, text_box
from .scene import ROAD_NAMES, Line, Scene, WalkLine, match_direction, runs_along_path
from .view_check import describe_view

WINDOW = "TrafficLens setup"
ENTER, ESC, BACKSPACE = (10, 13), 27, 8
MIN_LINE = 0.03  # of the frame, so a double click cannot make a tiny line

HELP = {
    "road_line": ("MAIN ROAD: click one edge of the road, then the opposite edge. Choose a place close to the "
                  "camera, where vehicles look big.",
                  "N = later frame, Esc = cancel"),
    "road_name_1": ("Type a name for traffic going the way of arrow 1, then press Enter.",
                    "Backspace = draw the road line again"),
    "road_name_2": ("Type a name for traffic going the way of arrow 2, then press Enter.", ""),
    "side_line": ("SIDE ROAD, if there is a junction: click one edge of the side road, then the other edge.",
                  "Enter = no side road, Backspace = draw the main road again"),
    "side_name_1": ("SIDE ROAD: type a name for traffic going the way of arrow 1, then press Enter.",
                    "Backspace = draw the side road line again"),
    "side_name_2": ("SIDE ROAD: type a name for traffic going the way of arrow 2, then press Enter.", ""),
    "left_line": ("LEFT SIDE PEDESTRIANS: click 2 points, from the road edge to the outer edge of the path.",
                  "People must walk over the line. Enter = skip this side, Backspace = go back"),
    "right_line": ("RIGHT SIDE PEDESTRIANS: click 2 points, from the road edge to the outer edge of the path.",
                   "People must walk over the line. Enter = skip this side, Backspace = go back"),
    "review": ("Check the drawing.", "Enter = save, Backspace = go back, R = start again, Esc = cancel"),
}

SIDES = {"left_line": "Left side", "right_line": "Right side"}
NEXT = {"side_line": "left_line", "left_line": "right_line", "right_line": "review"}  # may be skipped


class SceneEditor:
    """Holds the setup steps. It has no window of its own, so tests can drive it."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.step = "road_line"
        self.points: list[tuple[float, float]] = []
        self.road_line: Line | None = None
        self.side_line: Line | None = None
        self.walk_lines: list[WalkLine] = []
        self.text = ""
        self.message = ""
        self.done = self.cancelled = False

    @property
    def typing(self) -> bool:
        return "name" in self.step

    def click(self, x: float, y: float, aspect: float = 16 / 9):
        """A click, as fractions of the frame."""
        self.message = ""
        point = (min(max(x, 0.0), 1.0), min(max(y, 0.0), 1.0))
        if self.step not in ("road_line", "side_line", *SIDES):
            return
        self.points.append(point)
        if len(self.points) < 2:
            return
        start, end = self.points
        self.points = []
        if np.hypot(end[0] - start[0], end[1] - start[1]) < MIN_LINE:
            self.message = "That line is too short. Click both ends again."
        elif self.step == "road_line":
            self.road_line = Line(start, end, ("1", "2"))
            self.step = "road_name_1"
            if self.road_line.is_far():
                self.message = ("TOO FAR AWAY: groups of motorcycles will be missed here. "
                                "Press Backspace and draw it closer to the camera.")
        elif self.step == "side_line":
            self.side_line = Line(start, end, ("1", "2"))
            self.step = "side_name_1"
        else:
            line = match_direction(start, end, self.road_line, aspect)
            self.walk_lines.append(WalkLine(SIDES[self.step], line))
            if runs_along_path(line, self.road_line, aspect):
                self.message = (f"{SIDES[self.step]}: this line seems to run along the path, so few people "
                                "would cross it. Backspace = draw it again.")
            self.step = NEXT[self.step]

    def key(self, key: int):
        if key == ESC:
            self.cancelled = True
        elif self.typing:
            self._type(key)
        elif key == BACKSPACE:
            self._go_back()
        elif self.step in NEXT:
            if key in ENTER:
                self.points = []
                self.message = ""
                self.step = NEXT[self.step]
        elif self.step == "review":
            if key in ENTER:
                self.done = True
            elif key in (ord("r"), ord("R")):
                self.reset()

    def _go_back(self):
        """Undo the last click, or return to the previous line and remove it."""
        self.message = ""
        if self.points:
            self.points.pop()
        elif self.step == "side_line":
            self.road_line = None
            self.step = "road_line"
        elif self.step == "left_line":
            self.side_line = None
            self.step = "side_line"
        elif self.step in ("right_line", "review"):
            self.step = "left_line" if self.step == "right_line" else "right_line"
            self.walk_lines = [w for w in self.walk_lines if w.name != SIDES[self.step]]

    def _type(self, key: int):
        self.message = ""
        side = self.step.startswith("side")
        if key == BACKSPACE and not self.text and self.step.endswith("1"):
            if side:
                self.side_line, self.step = None, "side_line"
            else:
                self.road_line, self.step = None, "road_line"
        elif key == BACKSPACE:
            self.text = self.text[:-1]
        elif 32 <= key < 127 and len(self.text) < 24:
            self.text += chr(key)
        elif key in ENTER:
            name = self.text.strip()
            if not name:
                self.message = "Type a name first."
                return
            line = self.side_line if side else self.road_line
            second = self.step.endswith("2")
            if second and name.lower() == line.directions[0].lower():
                self.message = "Use a different name for each direction."
                return
            self.text = ""
            if second:
                line.directions = (line.directions[0], name)
                self.step = "left_line" if side else "side_line"
            else:
                line.directions = (name, line.directions[1])
                self.step = self.step[:-1] + "2"

    def draw(self, frame):
        height, width = frame.shape[:2]
        view = frame.copy()
        if self.road_line:
            draw_line(view, self.road_line, numbers=True)
        if self.side_line:
            draw_line(view, self.side_line, numbers=True, title=ROAD_NAMES[1], title_color=LINE)
        for walk in self.walk_lines:
            draw_line(view, walk.line, title=walk.name)
        for x, y in self.points:
            cv2.circle(view, (int(x * width), int(y * height)), 5, (0, 0, 255), -1)
        title, keys = HELP[self.step]
        lines = [title, keys, f"> {self.text}_" if self.typing else "", self.message]
        y = 26
        for text in filter(None, lines):
            text_box(view, text, 8, y, (240, 240, 240), 0.55)
            y += 26
        return view

    def scene(self, frame) -> Scene:
        return Scene(
            vehicle_line=self.road_line,
            aspect=frame.shape[1] / frame.shape[0],
            walk_lines=self.walk_lines,
            view=describe_view(frame),
            side_line=self.side_line,
        )


def edit_scene(frame, later_frame) -> Scene | None:
    """Open the drawing window. Returns None if the user cancels.

    later_frame() returns a newer frame, or None if there is none.
    """
    editor = SceneEditor()
    height, width = frame.shape[:2]
    scale = min(1.0, 1280 / width, 720 / height)
    size = (int(width * scale), int(height * scale))

    def on_mouse(event, x, y, *_):
        if event == cv2.EVENT_LBUTTONDOWN:
            editor.click(x / size[0], y / size[1], width / height)

    cv2.namedWindow(WINDOW, cv2.WINDOW_AUTOSIZE)
    cv2.setMouseCallback(WINDOW, on_mouse)
    try:
        while not (editor.done or editor.cancelled):
            cv2.imshow(WINDOW, editor.draw(cv2.resize(frame, size)))
            key = cv2.waitKey(30) & 0xFF
            if cv2.getWindowProperty(WINDOW, cv2.WND_PROP_VISIBLE) < 1:
                return None
            if key in (ord("n"), ord("N")) and editor.step == "road_line" and not editor.points:
                later = later_frame()
                if later is None:
                    editor.message = "There is no later frame."
                else:
                    frame = later
            elif key != 0xFF:
                editor.key(key)
        return editor.scene(frame) if editor.done else None
    finally:
        cv2.destroyAllWindows()
