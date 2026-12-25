"""Add up crossings by minute and write anonymous CSV files."""

import csv
import time as clock
from collections import Counter
from pathlib import Path

from .clock import stamp
from .counting import GAP_SECONDS
from .scene import ROAD_NAMES
from .tracking import shown_name

VEHICLE_CLASSES = ("car", "motorcycle", "bus", "truck", "bicycle")


class Totals:
    """Times are seconds: from the start of a video file, or UTC when live. Live times are shown in India time."""

    def __init__(self, scene, live=False, start=0.0):
        self.scene, self.live = scene, live
        self.start = start
        self.counts = Counter()  # (minute, kind, place, direction, class, repeat) -> crossings
        self.sums = Counter()  # the same without minutes, so totals stay fast on long runs
        self.covered = Counter()  # minute -> seconds of video actually seen
        self.frames = Counter()  # minute -> frames counted
        self.missing: list[tuple[float, float]] = []
        self.last_time = start
        self.seen = False
        self.changed_counts, self.changed_minutes = set(), set()  # since the last save to the database
        self.saved_gaps = 0

    def see_frame(self, time: float):
        """Record that video exists up to this time."""
        if time - self.last_time > GAP_SECONDS:
            self.missing.append((self.last_time, time))
        elif time > self.last_time:
            self._cover(self.last_time, time)
        self.last_time = max(time, self.last_time)
        self.frames[int(time // 60)] += 1
        self.changed_minutes.add(int(time // 60))
        self.seen = True

    def finish(self, time: float):
        """Close a live run, so an outage at the very end is recorded too."""
        if time - self.last_time > GAP_SECONDS:
            self.missing.append((self.last_time, time))
            self.last_time = time

    def _cover(self, start: float, end: float):
        edge = (int(start // 60) + 1) * 60
        if end > edge:
            self.covered[int(start // 60)] += edge - start
            self.changed_minutes.add(int(start // 60))
            start = edge
        self.covered[int(start // 60)] += end - start

    def add(self, crossing, amount=1):
        parts = (crossing.kind, crossing.place, crossing.direction, crossing.class_name, crossing.repeat)
        key = (int(crossing.time // 60), *parts)
        self.counts[key] += amount
        self.changed_counts.add(key)
        self.sums[parts] += amount

    def take_back(self, crossing):
        self.add(crossing, -1)

    def take_changes(self):
        """What is new since the last call: (counts, minutes, gaps), with absolute totals."""
        counts = {k: self.counts[k] for k in self.changed_counts}
        minutes = {m: (self.covered[m], self.frames[m]) for m in self.changed_minutes}
        gaps = self.missing[self.saved_gaps:]
        self.changed_counts, self.changed_minutes = set(), set()
        self.saved_gaps = len(self.missing)
        return counts, minutes, gaps

    def put_back(self, changes):
        """Saving failed, so offer these again next time."""
        counts, minutes, gaps = changes
        self.changed_counts |= counts.keys()
        self.changed_minutes |= minutes.keys()
        self.saved_gaps -= len(gaps)

    def total(self, kind: str, direction: int | None = None, class_name: str | None = None,
              place: int | None = None) -> int:
        """Without a place, a vehicle that crossed both road lines counts once."""
        return sum(
            n for (k, p, d, c, repeat), n in self.sums.items()
            if k == kind and direction in (None, d) and class_name in (None, c)
            and (place == p or place is None and not repeat)
        )

    def _fps(self, minute: int) -> float | None:
        """Below about 15, fast vehicles can be missed."""
        seconds = self.covered[minute]
        return round(self.frames[minute] / seconds, 1) if seconds >= 1 else None

    def _minute(self, minute: int) -> dict:
        if self.live:
            return {"minute_start": stamp(minute * 60, "%Y-%m-%d %H:%M")}
        return {"video_minute": f"{minute // 60:02}:{minute % 60:02}"}

    def rows(self, kind: str) -> list[dict]:
        """One row per minute, line and direction, including minutes with no crossings."""
        if not (self.seen or self.live):
            return []
        if kind == "vehicle":
            roads = self.scene.road_lines
            lines = [(i, ROAD_NAMES[i] if len(roads) > 1 else None, r) for i, r in enumerate(roads)]
        else:
            lines = [(i, walk.name, walk.line) for i, walk in enumerate(self.scene.walk_lines)]
        ways = [(place, side, direction, name) for place, side, line in lines
                for direction, name in enumerate(line.directions)]
        rows = []
        for minute in range(int(self.start // 60), int(self.last_time // 60) + 1):
            for place, side, direction, name in ways:
                def count(class_name, repeats=(False, True)):
                    found = sum(self.counts[(minute, kind, place, direction, class_name, r)] for r in repeats)
                    return found if found or self.covered[minute] else None

                row = {
                    **self._minute(minute),
                    "seconds_covered": round(self.covered[minute], 1),
                    "frames_per_second": self._fps(minute),
                    **({"road" if kind == "vehicle" else "footpath": side} if side else {}),
                    "direction": name,
                }
                if kind == "vehicle":
                    row["total_vehicles"] = self._sum(count(c) for c in VEHICLE_CLASSES)
                    if side:  # adding this column up gives the overall total
                        row["not_counted_before"] = self._sum(count(c, (False,)) for c in VEHICLE_CLASSES)
                    row.update({f"{shown_name(c).replace('/', '_or_')}_approx": count(c) for c in VEHICLE_CLASSES})
                else:
                    row["total_pedestrians"] = count("person")
                rows.append(row)
        return rows

    @staticmethod
    def _sum(values):
        """Blank when the whole minute is missing: unknown traffic is not zero traffic."""
        known = [v for v in values if v is not None]
        return sum(known) if known else None

    def gap_rows(self) -> list[dict]:
        return [{"from": stamp(a), "to": stamp(b), "seconds_missing": round(b - a, 1)} for a, b in self.missing]

    def export(self, folder: Path, name: str, final=True) -> list[Path]:
        """Write the CSV files and return their paths.

        While a live run continues (final=False), a file that is open in Excel is
        skipped and tried again next time.
        """
        folder.mkdir(parents=True, exist_ok=True)
        tables = [("vehicles", self.rows("vehicle")), ("pedestrians", self.rows("pedestrian"))]
        if self.live:
            tables.append(("gaps", self.gap_rows()))
        written = [_write(folder / f"{name}_{suffix}.csv", rows, final) for suffix, rows in tables if rows]
        return [path for path in written if path]


def _write(path: Path, rows, final: bool) -> Path | None:
    """Write a complete copy first, so a crash cannot leave half a file."""
    part = path.with_suffix(".part")
    with part.open("w", newline="", encoding="utf-8-sig") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    try:
        return part.replace(path)
    except PermissionError:  # usually open in Excel, which locks the file
        if final:
            return part.replace(path.with_name(f"{path.stem}_{clock.strftime('%H%M%S')}.csv"))
        part.unlink()
        return None
