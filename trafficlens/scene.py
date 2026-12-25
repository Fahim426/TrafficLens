"""The counting setup for one camera position: road lines, footpath lines, direction names.

Coordinates are stored as fractions of the frame size, so the same setup works
if the video resolution changes. No picture is stored.
"""

import json
import math
from dataclasses import asdict, dataclass, field
from pathlib import Path

VERSION = 3

ROAD_NAMES = ("Main road", "Side road")


@dataclass
class Line:
    """A finite counting line. Index 0 of `directions` is the way its arrow 1 points."""

    start: tuple[float, float]
    end: tuple[float, float]
    directions: tuple[str, str]

    def is_far(self) -> bool:
        """True near the top of the picture, where vehicles are small and groups blur together."""
        return (self.start[1] + self.end[1]) / 2 < 0.25


@dataclass
class WalkLine:
    """A line across one footpath, such as the one on the left side of the road."""

    name: str
    line: Line


@dataclass
class Scene:
    vehicle_line: Line
    aspect: float  # frame width / height when the setup was drawn
    walk_lines: list[WalkLine] = field(default_factory=list)
    view: dict | None = None  # anonymous feature points, see view_check.py
    side_line: Line | None = None  # across a side road that joins at a junction

    @property
    def road_lines(self) -> list[Line]:
        """The main road, then the side road if there is one. Crossing.place is the index."""
        return [self.vehicle_line, *([self.side_line] if self.side_line else [])]


def match_direction(start, end, road: Line, aspect: float) -> Line:
    """Make a footpath line whose directions mean the same as the road's.

    Which way arrow 1 points depends on which end was clicked first, so the ends are
    swapped if needed.
    """
    def along(a, b):
        return (b[0] - a[0]) * aspect, b[1] - a[1]

    ax, ay = along(start, end)
    bx, by = along(road.start, road.end)
    if ax * bx + ay * by < 0:
        start, end = end, start
    return Line(start, end, road.directions)


def runs_along_path(line: Line, road: Line, aspect: float) -> bool:
    """True if a footpath line points the way people walk, so few people would cross it.

    A good footpath line points roughly the same way as the line across the road.
    """
    def angle(x):
        return math.atan2(x.end[1] - x.start[1], (x.end[0] - x.start[0]) * aspect)

    turn = abs(angle(line) - angle(road)) % math.pi
    return min(turn, math.pi - turn) > math.radians(60)


def save_scene(scene: Scene, path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"version": VERSION, **asdict(scene)}, indent=1), encoding="utf-8")


def load_scene(path: Path) -> Scene:
    """Read a saved setup. Raises ValueError with a readable message."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        version = data.pop("version")
        if version == 1:  # one optional footpath, saved before 2026-12-25
            old = data.get("walk_line")
            data["walk_lines"] = [{"name": "Footpath", "line": old}] if old else []
        elif version not in (2, VERSION):  # version 2 had no side road
            raise ValueError("unknown version")

        def line(value):
            return Line(tuple(value["start"]), tuple(value["end"]), tuple(value["directions"]))

        return Scene(
            vehicle_line=line(data["vehicle_line"]),
            aspect=float(data["aspect"]),
            walk_lines=[WalkLine(str(w["name"]), line(w["line"])) for w in data["walk_lines"]],
            view=data["view"],
            side_line=line(data["side_line"]) if data.get("side_line") else None,
        )
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise ValueError(f"The counting setup {path} cannot be read ({error}). Draw it again with --setup.")
