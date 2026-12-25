"""Count tracked road users when they cross a line.

How one crossing is decided:
1. The point used is the bottom centre of the box, where the object meets the road.
2. A track belongs to a side only once it is outside a small dead zone around the
   line, so a shaking box cannot count.
3. Moving from one stable side to the other counts once, if the path went through
   the drawn segment and not around its end.
4. After counting, a track must travel three times further from the line before a
   return trip counts.
5. If two boxes turn out to be one vehicle, it counts once. When that only becomes
   clear after both were counted, the second count is taken back.
6. A vehicle that crosses both the main road line and the side road line is on one
   trip. Its second crossing is marked `repeat`, so the overall total has it once.
"""

import math
from collections import defaultdict
from dataclasses import dataclass, field

import numpy as np

DEAD_ZONE = 0.008  # share of the frame diagonal, about 18 pixels at 1080p
RETURN_FACTOR = 3
GAP_SECONDS = 1.0  # a longer jump between frames is missing video
FORGET_SECONDS = 60.0
TWIN_OVERLAP = 0.7  # two vehicle boxes this similar are probably one vehicle
TWIN_FRAMES = 5
TWIN_SECONDS = 3.0
RIDEABLE = ("bicycle", "motorcycle")


@dataclass(frozen=True)
class Crossing:
    time: float  # seconds from the start of the video
    kind: str  # "vehicle" or "pedestrian"
    class_name: str
    direction: int  # index into Line.directions
    track_id: int
    place: int = 0  # index into Scene.road_lines, or Scene.walk_lines for pedestrians
    repeat: bool = False  # this trip was already counted on the other road line


@dataclass
class _Side:
    distance: float
    along: float
    time: float
    side: int = 0
    counted: bool = False
    crossed_at: tuple[float, float] | None = None  # (time, position along the line)


class LineWatcher:
    """Follows every track relative to one line, in pixels."""

    def __init__(self, start, end, dead_zone: float):
        self.start = np.array(start, float)
        self.vector = np.array(end, float) - self.start
        self.length = float(np.hypot(*self.vector))
        if self.length < 1:
            raise ValueError("The counting line has no length.")
        self.dead_zone = dead_zone
        self.tracks: dict[int, _Side] = {}

    def _measure(self, point):
        """Signed distance from the line, and position along it (0 = start, 1 = end)."""
        x, y = np.array(point, float) - self.start
        dx, dy = self.vector
        return float(dx * y - dy * x) / self.length, float(dx * x + dy * y) / self.length**2

    def update(self, track_id: int, point, time: float):
        """Return (direction, time, position) when this step completes a crossing."""
        distance, along = self._measure(point)
        state = self.tracks.get(track_id)
        if state is None:
            state = self.tracks[track_id] = _Side(distance, along, time)
        elif (state.distance >= 0) != (distance >= 0):
            part = state.distance / (state.distance - distance)
            state.crossed_at = (
                state.time + part * (time - state.time),
                state.along + part * (along - state.along),
            )
        state.distance, state.along, state.time = distance, along, time

        side = 1 if distance >= 0 else -1
        if side == state.side:
            return None
        needed = self.dead_zone * (RETURN_FACTOR if state.counted else 1)
        if abs(distance) <= needed:
            return None
        first_side = state.side == 0
        state.side = side
        if first_side or state.crossed_at is None:
            return None
        when, position = state.crossed_at
        if not 0 <= position <= 1:
            return None
        state.counted = True
        return (0 if side > 0 else 1), when, position


@dataclass
class _Track:
    votes: dict = field(default_factory=lambda: defaultdict(float))
    frames: int = 0
    riding: int = 0
    last_seen: float = 0.0


def _overlap(a, b) -> float:
    """Intersection over union of two boxes."""
    width = min(a[2], b[2]) - max(a[0], b[0])
    height = min(a[3], b[3]) - max(a[1], b[1])
    if width <= 0 or height <= 0:
        return 0.0
    shared = width * height
    return shared / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - shared)


def _is_riding(person, bikes) -> bool:
    """True if a person's box sits on a motorcycle or bicycle box."""
    left, top, right, bottom = person
    middle = (left + right) / 2
    return any(
        b[0] <= middle <= b[2] and bottom > b[1] and top < b[1] + (b[3] - b[1]) / 2
        and bottom <= b[3] + (b[3] - b[1]) / 4
        for b in bikes
    )


class TrafficCounter:
    """Turns tracks into vehicle and pedestrian crossings for one scene."""

    def __init__(self, scene, width: int, height: int):
        def pixels(point):
            return point[0] * width, point[1] * height

        dead_zone = DEAD_ZONE * math.hypot(width, height)
        self.roads = [LineWatcher(pixels(r.start), pixels(r.end), dead_zone) for r in scene.road_lines]
        self.walkers = [
            LineWatcher(pixels(w.line.start), pixels(w.line.end), dead_zone) for w in scene.walk_lines
        ]
        self.tracks: dict[int, _Track] = {}
        self.pairs: dict[tuple[int, int], int] = defaultdict(int)
        self.recent: list[Crossing] = []
        self.corrections: list[Crossing] = []  # counts to take back after the latest update
        self.counted_ids: set[int] = set()
        self.passed: dict[int, int] = {}  # track -> road line of its latest unpaired crossing
        self.last_time: float | None = None

    def class_of(self, track_id: int) -> str:
        """The label with the most support so far. Close, confident views weigh more."""
        votes = self.tracks[track_id].votes
        return max(votes, key=votes.get)

    def update(self, tracks, time: float) -> list[Crossing]:
        """Return new crossings. Also see `corrections`, which is often empty."""
        self.corrections = []
        if self.last_time is not None:
            if time <= self.last_time:
                return []  # repeated frame
            if time - self.last_time > GAP_SECONDS:
                # Objects may have moved anywhere while video was missing.
                for watcher in (*self.roads, *self.walkers):
                    watcher.tracks.clear()
                self.passed.clear()
        self.last_time = time

        bikes = [t.box for t in tracks if t.class_name in RIDEABLE]
        for track in tracks:
            memory = self.tracks.setdefault(track.track_id, _Track())
            memory.votes[track.class_name] += track.confidence * (track.box[3] - track.box[1])
            memory.frames += 1
            memory.last_seen = time
            if track.class_name == "person":
                memory.riding += _is_riding(track.box, bikes)
        self._remember_twins([t for t in tracks if t.class_name != "person"])

        crossings = []
        for track in tracks:
            left, _, right, bottom = track.box
            point = ((left + right) / 2, bottom)
            for crossing in (*self._vehicle(track.track_id, point, time),
                             *self._walker(track.track_id, point, time)):
                crossings.append(crossing)
                self.recent.append(crossing)
                self.counted_ids.add(track.track_id)
        self._forget(time)
        return crossings

    def _vehicle(self, track_id, point, time):
        name = self.class_of(track_id)
        found = []
        for place, watcher in enumerate(self.roads):
            crossed = watcher.update(track_id, point, time)
            if not crossed or name == "person":
                continue
            direction, when, _ = crossed
            if any(
                other.kind == "vehicle"
                and other.place == place
                and other.direction == direction
                and other.track_id != track_id
                and when - other.time <= TWIN_SECONDS
                and self._are_twins(track_id, other.track_id)
                for other in self.recent
            ):
                continue  # the same vehicle, tracked twice
            found.append(Crossing(when, "vehicle", name, direction, track_id, place,
                                  self._is_repeat(track_id, place)))
        return found

    def _are_twins(self, a, b) -> bool:
        return self.pairs.get(tuple(sorted((a, b))), 0) >= TWIN_FRAMES

    def _is_repeat(self, track_id, place) -> bool:
        """True if this vehicle's trip was already counted on the other road line."""
        for other, where in self.passed.items():
            if where != place and (other == track_id or self._are_twins(other, track_id)):
                del self.passed[other]
                return True
        self.passed[track_id] = place
        return False

    def _walker(self, track_id, point, time):
        memory = self.tracks[track_id]
        walking = self.class_of(track_id) == "person" and memory.riding <= memory.frames / 2
        found = []
        for place, watcher in enumerate(self.walkers):
            crossed = watcher.update(track_id, point, time)
            if crossed and walking:
                direction, when, _ = crossed
                found.append(Crossing(when, "pedestrian", "person", direction, track_id, place))
        return found

    def _remember_twins(self, vehicles):
        for i, a in enumerate(vehicles):
            for b in vehicles[i + 1:]:
                if _overlap(a.box, b.box) >= TWIN_OVERLAP:
                    pair = tuple(sorted((a.track_id, b.track_id)))
                    self.pairs[pair] += 1
                    if self.pairs[pair] == TWIN_FRAMES:
                        self._take_back(pair)

    def _take_back(self, pair):
        """Undo the second of two recent counts that belong to the same vehicle."""
        both = [c for c in self.recent if c.kind == "vehicle" and c.track_id in pair]
        for i, first in enumerate(both):
            for second in both[i + 1:]:
                if (
                    first.track_id != second.track_id
                    and first.place == second.place
                    and first.direction == second.direction
                    and abs(first.time - second.time) <= TWIN_SECONDS
                ):
                    self.recent.remove(second)
                    self.counted_ids.discard(second.track_id)
                    self.corrections.append(second)
                    return

    def _forget(self, time):
        """Drop old tracks so that long runs do not use more and more memory."""
        self.recent = [c for c in self.recent if time - c.time <= 2 * TWIN_SECONDS]
        old = {i for i, t in self.tracks.items() if time - t.last_seen > FORGET_SECONDS}
        if not old:
            return
        for track_id in old:
            del self.tracks[track_id]
            self.passed.pop(track_id, None)
            for watcher in (*self.roads, *self.walkers):
                watcher.tracks.pop(track_id, None)
        self.counted_ids -= old
        for pair in [p for p in self.pairs if old & set(p)]:
            del self.pairs[pair]
