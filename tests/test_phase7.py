"""Phase 7 checks: the survey report, hand counts, special days, check clips during a survey, and restore."""

import io
import subprocess
import sys
import time

import numpy as np
import pytest

import main
from test_phase4 import SCENE, Blocks, at, client, record
from trafficlens import holidays, live
from trafficlens.clock import day_start
from trafficlens.fieldreport import field_report
from trafficlens.reports import to_field_pdf
from trafficlens.results import Totals
from trafficlens.scene import save_scene
from trafficlens.server import CounterProgram
from trafficlens.store import RunWriter, Store

HOUR = 3600
MAIN, OTHER = "vehicle|Main road|Kochi", "vehicle|Main road|Aluva"


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "data" / "trafficlens.db")


def fill(store, survey, start, hours, traffic, covered=lambda hour: 3600, fps=25):
    """One run with `traffic(day, hour)` vehicles on the main road in each hour, without simulating frames."""
    writer = RunWriter(store, SCENE, start, survey)
    counts, minutes, gaps = {}, {}, []
    for n in range(hours):
        begins = start + n * HOUR
        clock = main.stamp(begins, "%Y-%m-%d"), int(main.stamp(begins, "%H"))
        first, seconds = int(begins // 60), covered(n)
        if seconds:
            counts[first, "vehicle", 0, 0, "car", False] = traffic(*clock)
            counts[first, "pedestrian", 0, 1, "person", False] = 3
        if seconds < 3600:
            gaps.append((begins + seconds, begins + 3600))
        for m in range(60):
            left = max(0, min(60, seconds - 60 * m))
            if left:
                minutes[first + m] = (left, int(left * fps))
    end = start + hours * HOUR
    assert writer.save((counts, minutes, gaps), end, end, ended="stopped")


def measure(report, key="vehicles"):
    return next(m for m in report["measures"] if m["key"] == key)


def typical(day, hour):
    weekend = time.strptime(day, "%Y-%m-%d").tm_wday >= 5
    return (50 if weekend else 100) + (200 if hour == 18 else hour)


# Averages. 2026-01-05 is a Monday, and has no holidays in the built-in list

def test_fourteen_days(store):
    survey = store.add_survey("Two weeks", "survey")
    fill(store, survey, at(0), 14 * 24, typical)
    report = field_report(store, survey)
    assert report["monitoring"]["valid_hours"] == report["monitoring"]["full_hours"] == 336
    assert report["monitoring"]["missing"] == 0 and report["valid_days"] == {"weekday": 10, "weekend": 4, "special": 0}
    base = sum(range(24)) - 18 + 200
    found = measure(report)
    assert found["day"] == {"weekday": 2400 + base, "weekend": 1200 + base, "special": None}
    assert found["matching"] == {"weekday": 2400 + base, "weekend": 1200 + base,
                                 "change": round(-120000 / (2400 + base), 1)}
    assert found["peak"]["weekday"] == (300, 18) and found["highest"] == (300, "2026-01-05", 18)
    assert measure(report, MAIN)["day"] == found["day"] and measure(report, OTHER)["day"]["weekday"] == 0
    assert measure(report, "pedestrians")["day"]["weekday"] == 72
    assert not any("not the final report" in n for n in report["notes"])


def test_only_matching_valid_hours_are_compared(store):
    survey = store.add_survey("Gaps", "survey")
    # Friday from 10:00 to Saturday 24:00. Friday's 12:00 hour lost 10 minutes, Saturday's 15:00 is gone.
    lost = {2: 3000, 29: 0}
    fill(store, survey, at(10, day=9), 38, lambda day, hour: 100, covered=lambda n: lost.get(n, 3600))
    report = field_report(store, survey)
    assert report["matching_hours"] == [h for h in range(10, 24) if h not in (12, 15)]
    found = measure(report)
    assert found["matching"] == {"weekday": 1200, "weekend": 1200, "change": 0}
    assert found["hours"]["weekday"][12] is None and found["hours"]["weekend"][15] is None  # unknown, not zero
    assert found["day"] == {"weekday": None, "weekend": None, "special": None}
    assert report["monitoring"]["valid_hours"] == 36 and report["monitoring"]["missing"] == 4200
    assert report["monitoring"]["reasons"] == [{"reason": "No video from the camera", "seconds": 4200, "count": 2}]


def test_part_hours_and_slow_hours_are_not_valid(store):
    survey = store.add_survey("Short", "survey")
    record(store, survey, at(10, 20), 60, [(5, {})])  # far less than an hour
    assert field_report(store, survey)["monitoring"]["valid_hours"] == 0
    slow = store.add_survey("Slow", "survey")
    fill(store, slow, at(0), 5, typical, fps=9)
    report = field_report(store, slow)
    assert report["monitoring"]["valid_hours"] == 0 and any("5 full hours had fewer" in n for n in report["notes"])


def test_holidays_and_marked_days_are_kept_out(store):
    survey = store.add_survey("Republic Day week", "survey")
    start = day_start("2027-01-25")  # a Monday
    fill(store, survey, start, 3 * 24, lambda day, hour: 1000 if day == "2027-01-26" else 10)
    report = field_report(store, survey)
    assert [(d["type"], d["note"]) for d in report["days"]] == [("weekday", ""), ("special", "Republic Day"), ("weekday", "")]
    assert measure(report)["day"] == {"weekday": 240, "weekend": None, "special": 24000}
    store.mark_day("2027-01-26", "normal")
    assert measure(field_report(store, survey))["day"]["weekday"] == pytest.approx((240 * 2 + 24000) / 3)
    store.mark_day("2027-01-26", None)
    store.mark_day("2027-01-27", "special", "Hartal")
    assert [d["type"] for d in field_report(store, survey)["days"]] == ["weekday", "special", "special"]


def test_the_holiday_list_is_sound():
    from datetime import date
    for day in holidays.HOLIDAYS:
        assert date.fromisoformat(day).isoformat() == day and holidays.known(day)
    weekday = lambda d: date.fromisoformat(d).strftime("%A")  # as printed in the Gazette
    assert [weekday(f"2027-{d}") for d in ("01-26", "03-10", "04-15", "09-12", "10-28")] == [
        "Tuesday", "Wednesday", "Thursday", "Sunday", "Thursday"]
    assert not holidays.known("2028-01-01")


# Hand counts

def app_count(kochi, aluva, cars):
    return {"lines": [{"kind": "vehicle", "name": "Main road", "directions": [{"name": "Kochi", "count": kochi}, {"name": "Aluva", "count": aluva}]}],
            "classes": {"car": cars, "motorcycle": 0, "bus": 0, "truck": 0, "bicycle": 0}}


def test_accuracy_is_kept_apart_by_condition(store):
    survey = store.add_survey("Checks", "survey")
    ids = [store.add_check(survey, f"check_{i}", at(10) + i * 600, at(10) + i * 600 + 600, app)
           for i, app in enumerate([app_count(95, 50, 40), app_count(97, 60, 30), app_count(30, 80, 5)])]
    first = field_report(store, survey)["accuracy"]
    assert first["results"] == [] and first["missing"] == ["daylight", "dusk", "night", "rain"]
    assert all(c["app"] is None for c in first["clips"])  # hidden, so it cannot influence the person counting
    store.save_hand_count(ids[0], "daylight", {"lines": [[100, None]], "classes": {"car": 41}})
    store.save_hand_count(ids[1], "daylight", {"lines": [[102, 100]], "classes": {"car": 31}})
    store.save_hand_count(ids[2], "night", {"lines": [[200, 82]], "classes": {"truck": 40}})
    found = field_report(store, survey)["accuracy"]
    assert [(r["condition"], r["direction"], r["hand"], r["app"], r["change"], r["verdict"]) for r in found["results"]] == [
        ("daylight", "Kochi", 202, 192, -5.0, "good"), ("daylight", "Aluva", 100, 60, -40.0, "too few"),
        ("night", "Kochi", 200, 30, -85.0, "not good"), ("night", "Aluva", 82, 80, -2.4, "too few")]
    assert found["missing"] == ["dusk", "rain"]
    assert {c["name"]: c["verified"] for c in found["classes"]} == {
        "car": True, "motorcycle": False, "bus": False, "auto/truck": False, "bicycle": False}


# The planned screen

def test_visibility_needs_a_distance_and_a_speed_with_their_source(store):
    survey = store.add_survey("Screen", "survey")
    fill(store, survey, at(0), 14 * 24, typical)
    look = lambda **site: store.set_site(survey, site) or field_report(store, survey)["visibility"]
    known = {"distance": 60, "distance_how": "tape", "speed": 40, "speed_how": "timed 30 vehicles"}
    assert look()["seconds"] is None and look()["passing"] is None
    for missing in known:
        assert look(**{k: v for k, v in known.items() if k != missing})["seconds"] is None, missing
    assert look(**known)["seconds"] == 5.4  # the example in the guide
    day = look(direction=MAIN, opens=17, closes=20)["passing"]
    assert day["weekday"] == 117 + 300 + 119 and day["weekend"] == 67 + 250 + 69 and day["hours"] == 3
    assert look(direction=MAIN, opens=22, closes=2)["passing"]["weekday"] == 122 + 123 + 100 + 101  # past midnight


def test_the_report_never_claims_views(store):
    from trafficlens import reports

    survey = store.add_survey("A & B <i> കേരളം", "survey")
    fill(store, survey, at(0), 14 * 24, typical)
    store.set_site(survey, {"distance": 60, "distance_how": "tape", "speed": 40, "speed_how": "timed", "direction": MAIN, "opens": 6, "closes": 22})
    store.save_hand_count(store.add_check(survey, "check_1", at(10), at(10, 10), app_count(9, 9, 9)), "rain", {"lines": [[10, 9]], "classes": {"car": 9}})
    said = []
    plain = reports._Page.text
    reports._Page.text = lambda self, value, style="BodyText": said.append(str(value)) or plain(self, value, style)
    try:
        assert to_field_pdf(field_report(store, survey)).startswith(b"%PDF")
    finally:
        reports._Page.text = plain
    words = " ".join(said)
    assert "not advertisement views" in words and "5.4 seconds" in words and "NOT VERIFIED" in words
    for claim in ("impressions", "viewers", "audience", "ad views", "people saw"):
        assert claim not in words.lower()
    empty = store.add_survey("Nothing yet", "survey")
    assert to_field_pdf(field_report(store, empty)).startswith(b"%PDF")


# The server

def test_report_over_the_web(store, tmp_path):
    survey = store.add_survey("Main", "survey")
    fill(store, survey, at(0), 48, typical)
    check = store.add_check(survey, "check_1", at(10), at(10, 10), app_count(9, 8, 7))
    clip = store.add_survey("clip.mp4", "file")
    with client(store, CounterProgram(store, ["never"]), tmp_path) as web:
        path = f"/api/surveys/{survey}"
        assert web.get(f"{path}/field").json()["monitoring"]["valid_hours"] == 48
        assert web.get(f"{path}/field.pdf").content.startswith(b"%PDF")
        assert web.get(f"/api/surveys/{clip}/field").status_code == 409
        post = lambda where, **body: web.post(where, json=body).status_code
        assert post(f"{path}/site", direction=MAIN, opens=6, closes=22, distance=60, speed=40, distance_how="tape", speed_how=" ") == 200
        assert web.get(f"{path}/field").json()["visibility"]["seconds"] is None  # a space is not an explanation
        assert post(f"{path}/site", distance=-5) == 422 and post(f"{path}/site", opens=6, closes=6) == 409
        assert post("/api/days", day="2026-01-06", kind="special", note=" ") == 409
        assert post("/api/days", day="nonsense", kind="special", note="x") == 409
        assert post("/api/days", day="2026-01-06", kind="special", note="Hartal") == 200
        assert web.get(f"{path}/field").json()["days"][1]["note"] == "Hartal"
        where = f"/api/checks/{check}"
        assert post(where, condition="fog", lines=[[1, 2]]) == 422 and post(where, condition="dusk", lines=[[1]]) == 409
        assert post(where, condition="dusk", lines=[[-1, 2]]) == 422 and post(where, condition="dusk", lines=[[1, 2]], classes={"tank": 1}) == 409
        assert post(where, condition="dusk", lines=[[10, None]], classes={"car": 7}) == 200
        assert web.get(f"{path}/field").json()["accuracy"]["results"][0]["change"] == -10
        assert post(where, condition="dusk", lines=[[None, None]]) == 200  # emptied again
        assert web.get(f"{path}/field").json()["accuracy"]["results"] == []
        assert post("/api/checks/99", condition="dusk", lines=[[1, 2]]) == 409
        assert "only be recorded while counting" in web.post("/api/clip").json()["detail"]


# Check clips during a survey

class Waits(Blocks):
    """The car drives only while the clip is being recorded."""

    def update(self, frame):
        return super().update(frame) if self.view.clip else []


def counted(store, tmp_path, monkeypatch, break_clip=False):
    class Frames:
        def isOpened(self):
            return True

        def read(self):
            time.sleep(0.01)
            return True, np.zeros((90, 160, 3), np.uint8)

        def release(self):
            pass

    survey = store.add_survey("Live", "survey", active=True)
    camera = live.LiveCamera(live.CameraSettings("rtsp://secret", "cam", 554), lambda _: Frames(), lambda _: True, lambda _: None).start()
    args = main.parse_args(["--live", "--survey", str(survey)])
    args.recordings = tmp_path / "recordings"
    tracker = Waits()
    view = tracker.view = main.LiveView(args, camera, tracker, "cpu", SCENE, RunWriter(store, SCENE, time.time(), survey))
    monkeypatch.setattr(main, "MAX_MINUTES", 1 / 60)  # one second
    if break_clip:
        monkeypatch.setattr(main.CheckClip, "add", lambda *_: (_ for _ in ()).throw(ValueError("The check clip could not be created.")))
    seen = []

    def draw():
        seen.append(view.report_status(view.now(), None))
        if view.frames > 5 and len(seen) and not getattr(view, "asked", False):
            view.asked = True
            view.clip_wanted.set()
        return view.frames > 250

    monkeypatch.setattr(view, "draw", draw)
    try:
        view.run()
    finally:
        camera.stop()
    return survey, seen


def test_a_clip_does_not_interrupt_the_survey(store, tmp_path, monkeypatch):
    survey, seen = counted(store, tmp_path, monkeypatch)
    assert len(store.runs(survey)) == 1 and store.gaps(survey) == []
    [check] = store.checks(survey)
    assert (tmp_path / "recordings" / f"{check['clip']}.mp4").exists()
    assert 0.8 < check["ended"] - check["started"] <= 1.01
    assert sum(w["count"] for line in check["app"]["lines"] for w in line["directions"]) == check["app"]["classes"]["car"] == 1
    assert {s["recording"] for s in seen} == {True, False}
    assert any("being recorded until" in w for s in seen for w in s["warnings"])


def test_a_clip_that_fails_does_not_stop_the_survey(store, tmp_path, monkeypatch):
    survey, seen = counted(store, tmp_path, monkeypatch, break_clip=True)
    assert store.runs(survey)[0]["ended"] == "stopped" and store.checks(survey) == []
    assert "could not be created" in seen[-1]["warnings"][-1]


def test_nothing_is_recorded_unless_asked(store, tmp_path, monkeypatch):
    code = ("import main, threading, sys; wanted = threading.Event(); main.stop_with_parent(5, wanted).wait(20); "
            "print(wanted.is_set()); sys.stdout.flush()")
    for typed, answer in ((b"", b"False"), (b"x", b"False"), (b"r", b"True")):
        done = subprocess.run([sys.executable, "-c", code], input=typed, capture_output=True, cwd=main.ROOT, timeout=60)
        assert done.stdout.strip() == answer


def test_recording_is_asked_through_the_counters_input(store, tmp_path, monkeypatch):
    class Process:
        stdin = io.BytesIO()

        def poll(self):
            return None

    counter = CounterProgram(store, ["never"])
    counter.process = Process()
    store.set_status({"camera": "connected", "recording": True})
    with pytest.raises(ValueError, match="already"):
        counter.record()
    store.set_status({"camera": "connected", "recording": False})
    counter.record()
    assert Process.stdin.getvalue() == b"r"
    counter.process = None


# Backup and restore

def test_restore_brings_results_back_and_keeps_the_newer_ones(store, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("socket.socket.connect_ex", lambda *_: 1)  # as if no dashboard is open
    survey = store.add_survey("First", "survey", active=True)
    record(store, survey, at(10), 60, [(5, {})])
    removed = store.add_device("Lost phone", "me", "viewer", False, "hash")
    copy = store.backup(main.BACKUPS)
    store.remove_device(removed)
    store.add_survey("Second", "survey")
    assert main.main(["--restore", str(copy)]) == 0
    again = Store(store.path)
    assert [s["name"] for s in again.surveys()] == ["First"] and again.active_survey() is None
    assert again.devices() == []  # a removed phone does not get back in
    newest = max(main.BACKUPS.glob("*.db"), key=lambda p: (p.stat().st_mtime, p.name))
    assert len(list(main.BACKUPS.glob("*.db"))) == 2 and newest != copy
    assert {s["name"] for s in Store(newest).surveys()} == {"First", "Second"}


def test_restore_refuses_bad_files_and_a_running_app(store, tmp_path, monkeypatch, capsys):
    store.add_survey("Keep", "survey")
    bad = tmp_path / "bad.db"
    bad.write_bytes(b"nonsense" * 200)
    monkeypatch.setattr("socket.socket.connect_ex", lambda *_: 1)
    for wrong in (bad, tmp_path / "missing.db"):
        assert main.main(["--restore", str(wrong)]) == 2
    good = store.backup(tmp_path / "copies")
    monkeypatch.setattr("socket.socket.connect_ex", lambda *_: 0)
    assert main.main(["--restore", str(good)]) == 2
    assert "Close TrafficLens first" in capsys.readouterr().err
    assert [s["name"] for s in store.surveys()] == ["Keep"]


def test_restore_works_when_the_current_file_is_damaged(store, monkeypatch):
    monkeypatch.setattr("socket.socket.connect_ex", lambda *_: 1)
    store.add_survey("Keep", "survey")
    copy = store.backup(main.BACKUPS)
    store.path.write_bytes(b"broken" * 500)
    assert main.main(["--restore", str(copy)]) == 0
    assert Store(store.path).surveys()[0]["name"] == "Keep"
    assert len(list(store.path.parent.glob("damaged_*.db"))) == 1
