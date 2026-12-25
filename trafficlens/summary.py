"""Turn stored minutes into the figures shown on the dashboard, CSV files and PDF report."""

import time

from .clock import OFFSET_MINUTES, day_start, stamp
from .counting import GAP_SECONDS
from .results import VEHICLE_CLASSES
from .tracking import shown_name

FRESH_SECONDS = 10  # a running counter reports every 2 seconds
REASONS = {
    "stopped": "Counting was stopped",
    "closed": "TrafficLens was closed",
    "failed": "Counting stopped because of a problem",
    None: "TrafficLens stopped unexpectedly",
}


def window(survey: dict, runs: list[dict], now: float) -> tuple[float, float]:
    """The period that should have been counted."""
    if not runs:
        return 0.0, 0.0
    if survey["kind"] == "file":
        return 0.0, max(r["last_frame"] for r in runs)
    end = max(r["last_seen"] for r in runs)
    if survey["active"] and now - end > FRESH_SECONDS:
        end = now  # it should be counting, but is not
    return min(r["started"] for r in runs), end


def find_gaps(survey: dict, runs: list[dict], stored: list[dict], now: float) -> list[dict]:
    """Every period without counting: lost video, and the time between runs."""
    lost = "No video from the camera"
    gaps = [(g["start"], g["end"], lost) for g in stored]
    if survey["kind"] != "file":
        for i, run in enumerate(runs):
            if run["last_seen"] - run["last_frame"] > GAP_SECONDS:
                gaps.append((run["last_frame"], run["last_seen"], lost))
            following = runs[i + 1]["started"] if i + 1 < len(runs) else window(survey, runs, now)[1]
            if following - run["last_seen"] > GAP_SECONDS:
                gaps.append((run["last_seen"], following, REASONS[run["ended"]]))
    return [{"start": a, "end": b, "seconds": b - a, "reason": why} for a, b, why in sorted(gaps)]


def summarise(store, survey_id: int, day: str | None = None, now: float | None = None) -> dict:
    """All dashboard figures for a whole survey or one day in India. Raises NoSurvey or ValueError."""
    now = now or time.time()
    survey = store.survey(survey_id)
    runs = store.runs(survey_id)
    is_file = survey["kind"] == "file"
    size, offset = (1, 0) if is_file else (60, OFFSET_MINUTES)
    whole = start, end = window(survey, runs, now)
    days = []
    if not is_file and runs:
        at = day_start(stamp(start, "%Y-%m-%d"))
        while at < end or not days:
            days.append(stamp(at, "%Y-%m-%d"))
            at += 86400
    if day and not is_file:
        midnight = day_start(day)
        start, end = max(start, midnight), min(end, midnight + 86400)
        limits = midnight // 60, midnight // 60 + 1440
    else:
        limits = -1e12, 1e12
    counts, covered, slow = store.grouped(survey_id, size, offset, *limits)
    lines = store.lines(survey_id)

    def group_of(seconds):
        return (int(seconds // 60) + offset) // size

    buckets, by_day = [], {}
    if end > start:
        last = group_of(end)
        if last > group_of(start) and (last * size - offset) * 60 >= end:
            last -= 1  # the period ended exactly on the hour
        for group in range(group_of(start), last + 1):
            begins = (group * size - offset) * 60
            expected = min(end, begins + size * 60) - max(start, begins)
            seconds = min(covered.get(group, (0, 0))[0], expected)
            buckets.append({
                "label": f"{group // 60}:{group % 60:02}" if is_file else stamp(begins, "%H:%M"),
                "day": None if is_file else stamp(begins, "%Y-%m-%d"),
                "expected": expected, "covered": seconds,
                "vehicles": 0, "pedestrians": 0, "lines": [[0] * len(names) for _, _, names in lines],
                "group": group,
            })
    by_group = {b["group"]: b for b in buckets}
    spots = {(kind, line, name): (i, j) for i, (kind, line, names) in enumerate(lines) for j, name in enumerate(names)}
    totals = [[0] * len(names) for _, _, names in lines]
    classes = {c: {"name": shown_name(c), "overall": 0, "lines": [[0] * len(n) for k, _, n in lines if k == "vehicle"]}
               for c in VEHICLE_CLASSES}
    vehicles = pedestrians = 0
    for (group, kind, line, name, class_name, repeat), n in counts.items():
        i, j = spots[kind, line, name]
        totals[i][j] += n
        bucket = by_group.get(group)
        if bucket:
            bucket["lines"][i][j] += n
        if kind == "vehicle":
            classes[class_name]["lines"][i][j] += n  # roads come first in `lines`
            if not repeat:
                vehicles += n
                classes[class_name]["overall"] += n
                if bucket:
                    bucket["vehicles"] += n
        else:
            pedestrians += n
            if bucket:
                bucket["pedestrians"] += n
    for bucket in buckets:
        del bucket["group"]
        if bucket["day"]:
            total = by_day.setdefault(bucket["day"], {
                "label": bucket["day"], "expected": 0, "covered": 0, "vehicles": 0, "pedestrians": 0,
                "lines": [[0] * len(names) for _, _, names in lines]})
            for name in ("expected", "covered", "vehicles", "pedestrians"):
                total[name] += bucket[name]
            for i, line in enumerate(bucket["lines"]):
                for j, n in enumerate(line):
                    total["lines"][i][j] += n
    for bucket in (*buckets, *by_day.values()):
        bucket["percent"] = _percent(bucket["covered"], bucket["expected"])
        if not bucket["covered"] and not bucket["vehicles"] and not bucket["pedestrians"]:
            # Unknown traffic is never zero traffic.
            bucket.update(vehicles=None, pedestrians=None, lines=[[None] * len(n) for _, _, n in lines])
    expected, seen = sum(b["expected"] for b in buckets), sum(b["covered"] for b in buckets)
    full = [b for b in buckets if b["vehicles"]]
    busiest = max(full, key=lambda b: b["vehicles"]) if len(buckets) > 1 and full else None
    gaps = [g for g in find_gaps(survey, runs, store.gaps(survey_id), now) if g["end"] > start and g["start"] < end]
    running = sum(max(0, min(end, r["last_seen"]) - max(start, r["started"])) for r in runs)
    return {
        "survey": {"id": survey["id"], "name": survey["name"], "kind": survey["kind"], "active": bool(survey["active"]),
                   "from": None if is_file or not runs else stamp(whole[0]),
                   "to": None if is_file or not runs else stamp(whole[1])},
        "day": day if not is_file else None, "days": days,
        "vehicles": vehicles, "pedestrians": pedestrians,
        "lines": [{"kind": kind, "name": line, "total": sum(totals[i]),
                   "directions": [{"name": n, "count": totals[i][j]} for j, n in enumerate(names)]}
                  for i, (kind, line, names) in enumerate(lines)],
        "classes": list(classes.values()),
        "buckets": buckets, "by_day": list(by_day.values()),
        "busiest": busiest and {"label": busiest["label"], "day": busiest["day"], "vehicles": busiest["vehicles"]},
        "coverage": {"expected": expected, "covered": seen, "percent": _percent(seen, expected),
                     "running": seen if is_file else min(running, expected), "slow_minutes": slow},
        "gap_count": len(gaps),
        "gaps": [{**_gap_text(g, is_file), "seconds": round(g["seconds"], 1), "reason": g["reason"]}
                 for g in gaps[::-1][:50]],
    }


def _percent(seen: float, expected: float) -> float | None:
    """Never shows 100 unless it is really complete."""
    if expected <= 0:
        return None
    share = 100 * min(1.0, seen / expected)
    return 99.9 if 99.9 < share < 99.995 else round(share, 1)


def _gap_text(gap: dict, is_file: bool) -> dict:
    if is_file:
        clock = lambda s: f"{int(s // 60)}:{s % 60:04.1f}"
        return {"from": clock(gap["start"]), "to": clock(gap["end"])}
    return {"from": stamp(gap["start"]), "to": stamp(gap["end"])}


def minute_rows(store, survey_id: int, kind: str, now: float | None = None) -> list[dict]:
    """The same table as the CSV files in `outputs`, for a whole survey."""
    survey, runs = store.survey(survey_id), store.runs(survey_id)
    if not runs:
        return []
    is_file = survey["kind"] == "file"
    start, end = window(survey, runs, now or time.time())
    counts, covered, _ = store.grouped(survey_id)
    lines = [(line, names) for k, line, names in store.lines(survey_id) if k == kind]
    labelled = kind == "pedestrian" or len(lines) > 1
    rows = []
    for minute in range(int(start // 60), int(end // 60) + 1):
        seconds, frames = covered.get(minute, (0, 0))
        when = {"video_minute": f"{minute // 60:02}:{minute % 60:02}"} if is_file \
            else {"minute_start": stamp(minute * 60, "%Y-%m-%d %H:%M")}
        for line, names in lines:
            for name in names:
                def count(class_name, repeats=(0, 1)):
                    found = sum(counts.get((minute, kind, line, name, class_name, r), 0) for r in repeats)
                    return found if found or seconds else None

                def add(values):
                    known = [v for v in values if v is not None]
                    return sum(known) if known else None

                row = {**when, "seconds_covered": round(seconds, 1),
                       "frames_per_second": round(frames / seconds, 1) if seconds >= 1 else None}
                if labelled:
                    row["road" if kind == "vehicle" else "footpath"] = line
                row["direction"] = name
                if kind == "vehicle":
                    row["total_vehicles"] = add(count(c) for c in VEHICLE_CLASSES)
                    if labelled:
                        row["not_counted_before"] = add(count(c, (0,)) for c in VEHICLE_CLASSES)
                    row.update({f"{shown_name(c).replace('/', '_or_')}_approx": count(c) for c in VEHICLE_CLASSES})
                else:
                    row["total_pedestrians"] = count("person")
                rows.append(row)
    return rows


def gap_rows(store, survey_id: int, now: float | None = None) -> list[dict]:
    survey, runs = store.survey(survey_id), store.runs(survey_id)
    found = find_gaps(survey, runs, store.gaps(survey_id), now or time.time())
    return [{**_gap_text(g, survey["kind"] == "file"), "seconds_missing": round(g["seconds"], 1),
             "reason": g["reason"]} for g in found]
