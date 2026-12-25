"""The survey report: what a typical day looks like, and how far the counts can be trusted.

Averages use only valid hours: full hours with at least 95% of the video and 15 frames
per second. Weekdays and weekends are compared over the same hours of the day, and
holidays are kept out of both. Nothing here says that anybody looked at a screen.
"""

import time
from collections import defaultdict
from datetime import date

from .clock import OFFSET_MINUTES, stamp
from .holidays import HOLIDAYS, known
from .results import VEHICLE_CLASSES
from .summary import find_gaps, window
from .tracking import shown_name

VALID_SHARE = 0.95
VALID_FPS = 15
PLANNED_DAYS = 14
GOOD_PERCENT = 10  # the accuracy target
ENOUGH = 200  # vehicles or people counted by hand, for each direction
ENOUGH_CLASS = 30
CONDITIONS = ("daylight", "dusk", "night", "rain")
TYPES = ("weekday", "weekend", "special")


def day_type(day: str, marks: dict) -> tuple[str, str]:
    """(weekday, weekend or special, why). The user's own marks come before the official list."""
    kind, note = marks.get(day, (None, ""))
    if kind == "special":
        return "special", note
    if kind != "normal" and day in HOLIDAYS:
        return "special", HOLIDAYS[day]
    return ("weekend" if date.fromisoformat(day).weekday() >= 5 else "weekday"), ""


def _mean(values):
    return sum(values) / len(values) if values else None


def _change(value, base):
    return round(100 * (value - base) / base, 1) if base else None


def field_report(store, survey_id: int, now: float | None = None) -> dict:
    """Raises NoSurvey, or ValueError for a video file."""
    now = now or time.time()
    survey, runs = store.survey(survey_id), store.runs(survey_id)
    if survey["kind"] == "file":
        raise ValueError("The survey report is only for counts from the camera.")
    start, end = window(survey, runs, now)
    marks, lines = store.day_marks(), store.lines(survey_id)
    counts, covered, _ = store.grouped(survey_id, 60, OFFSET_MINUTES)

    # What can be counted: all vehicles once, all pedestrians, and each direction of each line.
    measures = [{"key": "vehicles", "name": "All vehicles, each once", "kind": "vehicle"}]
    if any(kind == "pedestrian" for kind, _, _ in lines):
        measures.append({"key": "pedestrians", "name": "All pedestrians", "kind": "pedestrian"})
    keys = {}
    for kind, line, names in lines:
        for name in names:
            keys[kind, line, name] = key = f"{kind}|{line}|{name}"
            measures.append({"key": key, "name": f"{'Pedestrians, ' if kind == 'pedestrian' else ''}{line}: {name}", "kind": kind})
    values = defaultdict(lambda: dict.fromkeys((m["key"] for m in measures), 0))
    for (group, kind, line, name, _, repeat), n in counts.items():
        values[group][keys[kind, line, name]] += n
        if kind == "pedestrian":
            values[group]["pedestrians"] += n
        elif not repeat:
            values[group]["vehicles"] += n

    days, valid = {}, defaultdict(lambda: defaultdict(list))  # valid[type][hour] = [values of one hour]
    full_hours = valid_hours = slow_hours = 0
    highest = {}
    if end > start:
        for group in range(int(start // 60 + OFFSET_MINUTES) // 60, int(end // 60 + OFFSET_MINUTES) // 60 + 1):
            begins = (group * 60 - OFFSET_MINUTES) * 60
            expected = min(end, begins + 3600) - max(start, begins)
            if expected <= 0:
                continue
            day, hour = stamp(begins, "%Y-%m-%d"), group % 24
            kind, note = day_type(day, marks)
            row = days.setdefault(day, {"day": day, "weekday": stamp(begins, "%a"), "type": kind, "note": note,
                                        "official": day in HOLIDAYS, "marked": day in marks, "expected": 0, "covered": 0,
                                        "valid_hours": 0, "vehicles": 0, "pedestrians": 0})
            seconds, frames = covered.get(group, (0, 0))
            row["expected"] += expected
            row["covered"] += min(seconds, expected)
            row["vehicles"] += values[group]["vehicles"]
            row["pedestrians"] += values[group].get("pedestrians", 0)
            full_hours += expected >= 3600
            if seconds < VALID_SHARE * 3600:
                continue
            if frames < VALID_FPS * seconds:
                slow_hours += 1
                continue
            valid_hours += 1
            row["valid_hours"] += 1
            valid[kind][hour].append(values[group])
            for key, n in values[group].items():
                if n and n > highest.get(key, (0,))[0]:
                    highest[key] = (n, day, hour)
    for row in days.values():
        if not row["covered"]:
            row["vehicles"] = row["pedestrians"] = None  # unknown, not zero

    def average(kind, hour, key):
        return _mean([v[key] for v in valid[kind][hour]])

    both = [h for h in range(24) if valid["weekday"][h] and valid["weekend"][h]]
    for measure in measures:
        key = measure["key"]
        measure["hours"] = {t: [average(t, h, key) for h in range(24)] for t in TYPES}
        measure["day"] = {t: sum(found) if None not in (found := measure["hours"][t]) else None for t in TYPES}
        measure["peak"] = {t: max(((n, h) for h, n in enumerate(measure["hours"][t]) if n), default=None, key=lambda x: x[0]) for t in TYPES}
        measure["highest"] = highest.get(key)
        same = {t: sum(measure["hours"][t][h] for h in both) if both else None for t in ("weekday", "weekend")}
        measure["matching"] = {**same, "change": _change(same["weekend"], same["weekday"]) if both else None}

    downtime = defaultdict(lambda: [0.0, 0])
    for gap in find_gaps(survey, runs, store.gaps(survey_id), now):
        downtime[gap["reason"]][0] += gap["seconds"]
        downtime[gap["reason"]][1] += 1
    expected, seen = sum(d["expected"] for d in days.values()), sum(d["covered"] for d in days.values())
    notes = []
    if end - start < PLANNED_DAYS * 86400:
        notes.append(f"The survey covers {(end - start) / 86400:.1f} of {PLANNED_DAYS} days, so this is not the final report.")
    if not valid["weekday"] or not valid["weekend"]:
        notes.append("There are no valid hours yet for both a weekday and a weekend, so they cannot be compared.")
    unknown = [d for d in days if not known(d)]
    if unknown:
        notes.append(f"TrafficLens has no holiday list for {unknown[0][:4]}, so mark holidays by hand.")
    moved = [stamp(e["time"], "%Y-%m-%d %H:%M") for e in store.events(1000) if e["kind"] == "moved" and e["survey_id"] == survey_id]
    if moved:
        notes.append(f"The camera view moved, first noticed {moved[-1]}. Counts after that may be wrong.")
    if slow_hours:
        notes.append(f"{slow_hours} full hours had fewer than {VALID_FPS} frames per second, so they are not used in averages.")
    return {
        "survey": {"id": survey["id"], "name": survey["name"], "kind": survey["kind"],
                   "from": stamp(start) if runs else None, "to": stamp(end) if runs else None},
        "notes": notes,
        "monitoring": {"expected": expected, "covered": seen, "missing": max(0.0, expected - seen),
                       "full_hours": full_hours, "valid_hours": valid_hours,
                       "reasons": [{"reason": r, "seconds": s, "count": n}
                                   for r, (s, n) in sorted(downtime.items(), key=lambda x: -x[1][0])]},
        "days": list(days.values()),
        "valid_days": {t: sum(d["type"] == t and d["valid_hours"] > 0 for d in days.values()) for t in TYPES},
        "matching_hours": both,
        "measures": measures,
        "accuracy": accuracy(store.checks(survey_id)),
        "visibility": visibility(store.site(survey_id), measures),
    }


def accuracy(checks: list[dict]) -> dict:
    """Hand counts against the app, kept apart for each kind of light and weather."""
    rows, classes = {}, {c: [0, 0] for c in VEHICLE_CLASSES}
    clips = []
    for check in checks:
        hand, app = check["hand"], check["app"]
        clips.append({"id": check["id"], "clip": check["clip"] + ".mp4", "from": stamp(check["started"]),
                      "minutes": round((check["ended"] - check["started"]) / 60, 1), "condition": check["condition"],
                      "lines": [{"kind": line["kind"], "name": line["name"], "directions": [w["name"] for w in line["directions"]]}
                                for line in app["lines"]],
                      # The app's own count stays hidden until the hand count is saved, so it cannot influence it.
                      "hand": hand, "app": app if hand else None})
        if not hand:
            continue
        for line, typed in zip(app["lines"], hand["lines"]):
            for way, n in zip(line["directions"], typed):
                if n is not None:
                    row = rows.setdefault((check["condition"], line["kind"], line["name"], way["name"]), [0, 0])
                    row[0] += n
                    row[1] += way["count"]
        for name, n in hand["classes"].items():
            if n is not None:
                classes[name][0] += n
                classes[name][1] += app["classes"][name]
    results = []
    for (condition, kind, line, way), (hand, app) in sorted(rows.items(), key=lambda x: CONDITIONS.index(x[0][0])):
        change = _change(app, hand)
        verdict = "too few" if hand < ENOUGH else "good" if abs(change) <= GOOD_PERCENT else "not good"
        results.append({"condition": condition, "kind": kind, "line": line, "direction": way,
                        "hand": hand, "app": app, "change": change, "verdict": verdict})
    done = {r["condition"] for r in results}
    return {
        "clips": clips, "results": results, "missing": [c for c in CONDITIONS if c not in done],
        "classes": [{"key": c, "name": shown_name(c), "hand": hand, "app": app, "change": _change(app, hand),
                     "verified": hand >= ENOUGH_CLASS and abs(_change(app, hand)) <= GOOD_PERCENT}
                    for c, (hand, app) in classes.items()],
    }


def visibility(site: dict, measures: list[dict]) -> dict:
    """How long the screen could be in view for one vehicle. Not how long anybody looks at it."""
    found = {"site": site, "seconds": None, "passing": None}
    if all(site.get(k) for k in ("distance", "distance_how", "speed", "speed_how")):
        found["seconds"] = round(site["distance"] / (site["speed"] / 3.6), 1)
    measure = next((m for m in measures if m["key"] == site.get("direction")), None)
    if measure and site.get("opens") is not None and site.get("closes") is not None:
        opens, closes = site["opens"], site["closes"]
        hours = list(range(opens, closes)) if opens < closes else [*range(opens, 24), *range(closes)]
        passing = {}
        for kind in ("weekday", "weekend"):
            needed = [measure["hours"][kind][h] for h in hours]
            passing[kind] = sum(needed) if None not in needed else None
        found["passing"] = {"name": measure["name"], "hours": len(hours), **passing}
    return found
