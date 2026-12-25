"""One counting run: joins the counter, totals and camera-view check."""

from collections import defaultdict

from .clock import stamp
from .counting import TrafficCounter
from .display import LINE, draw_line
from .results import VEHICLE_CLASSES, Totals
from .scene import ROAD_NAMES
from .tracking import shown_name
from .view_check import ViewChecker

VIEW_CHECK_SECONDS = 5
WARNINGS = {
    "ok": "",
    "moved": "WARNING: the camera view has moved. Counts may be wrong. Draw the line again.",
    "unclear": "WARNING: the camera view cannot be confirmed (dark, blocked or changed).",
}


def video_clock(seconds: float) -> str:
    return f"{int(seconds // 60)}:{seconds % 60:04.1f}"


def wall_clock(seconds: float) -> str:
    return stamp(seconds)


class Counting:
    """Counts one video file or live camera with one scene."""

    def __init__(self, scene, width: int, height: int, live=False, start=0.0):
        self.scene = scene
        self.clock = wall_clock if live else video_clock
        self.counter = TrafficCounter(scene, width, height)
        self.totals = Totals(scene, live, start)
        self.view = ViewChecker(scene)
        self.view_status = "ok"
        self.problems = {}  # view status -> first time seen
        self.next_check = start
        self.flash_until = defaultdict(lambda: -1.0)  # (kind, place) -> time

    def update(self, frame, tracks, seconds: float):
        """Count one frame and return its crossings."""
        if seconds >= self.next_check:
            self.next_check = seconds + VIEW_CHECK_SECONDS
            self.view_status = self.view.check(frame)
            if self.view_status != "ok" and self.view_status not in self.problems:
                self.problems[self.view_status] = seconds
                print(f"{WARNINGS[self.view_status]} First seen at {self.clock(seconds)}.")
        self.totals.see_frame(seconds)
        crossings = self.counter.update(tracks, seconds)
        for crossing in crossings:
            self.totals.add(crossing)
            self.flash_until[crossing.kind, crossing.place] = seconds + 0.3
        for crossing in self.counter.corrections:
            self.totals.take_back(crossing)
        return crossings

    def draw_lines(self, frame, seconds: float):
        roads = self.scene.road_lines
        for place, line in enumerate(roads):
            draw_line(frame, line, flash=seconds < self.flash_until["vehicle", place],
                      title=ROAD_NAMES[place] if len(roads) > 1 else "", title_color=LINE)
        for place, walk in enumerate(self.scene.walk_lines):
            draw_line(frame, walk.line, flash=seconds < self.flash_until["pedestrian", place], title=walk.name)

    def summary(self) -> list[str]:
        """The running totals shown on the video and printed at the end."""
        totals, lines = self.totals, []
        roads = self.scene.road_lines
        if len(roads) == 1:
            for direction, name in enumerate(roads[0].directions):
                lines.append(f"{name}: {totals.total('vehicle', direction)} vehicles")
        else:
            for place, road in enumerate(roads):
                ways = ", ".join(f"{name} {totals.total('vehicle', direction, place=place)}"
                                 for direction, name in enumerate(road.directions))
                lines.append(f"{ROAD_NAMES[place]}: {totals.total('vehicle', place=place)} vehicles ({ways})")
        kinds = [f"{shown_name(c)} {totals.total('vehicle', class_name=c)}" for c in VEHICLE_CLASSES]
        if self.scene.vehicle_line.is_far():
            lines.append("ROAD LINE IS TOO FAR AWAY: vehicles will be missed. Run --setup and draw it closer.")
        once = ", each counted once" if len(roads) > 1 else ""
        lines.append(f"All vehicles{once}: {totals.total('vehicle')} (approx: {', '.join(kinds)})")
        for place, walk in enumerate(self.scene.walk_lines):
            ways = ", ".join(f"{name} {totals.total('pedestrian', direction, place=place)}"
                             for direction, name in enumerate(walk.line.directions))
            lines.append(f"Pedestrians, {walk.name}: {totals.total('pedestrian', place=place)} ({ways})")
        if not self.scene.walk_lines:
            lines.append("Pedestrians: not set up")
        return lines

    def report(self, folder, name: str):
        """Print totals and write the CSV files, unless folder is None."""
        print("\nTotals")
        for text in self.summary():
            print(f"  {text}")
        shown = self.totals.missing[-10:]
        if len(shown) < len(self.totals.missing):
            print(f"  {len(self.totals.missing)} gaps in the video. The last {len(shown)}:")
        for start, end in shown:
            print(f"  Missing video from {self.clock(start)} to {self.clock(end)}. "
                  "Traffic then is unknown, not zero.")
        if "moved" in self.problems:
            print("  The camera view moved, so do not trust these counts until the line is redrawn.")
        for path in self.totals.export(folder, name) if folder else []:
            print(f"Saved {path}")
