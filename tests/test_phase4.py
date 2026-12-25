"""Phase 4 checks: stored results, India time, exports, and the dashboard server."""

import csv
import io
import sqlite3
import sys
import time
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

import main
from trafficlens import store as store_module
from trafficlens.clock import INDIA, stamp
from trafficlens.counting import Crossing
from trafficlens.reports import to_csv, to_pdf
from trafficlens.results import Totals
from trafficlens.scene import Line, Scene, WalkLine
from trafficlens.server import CounterProgram, create_app
from trafficlens.store import CountingLock, RunWriter, Store
from trafficlens.summary import gap_rows, minute_rows, summarise

SCENE = Scene(Line((0.2, 0.1), (0.2, 0.9), ("Kochi", "Aluva")), 16 / 9,
              side_line=Line((0.8, 0.1), (0.8, 0.3), ("out", "in")),
              walk_lines=[WalkLine("Left side", Line((0.1, 0.1), (0.1, 0.2), ("Kochi", "Aluva")))])


def at(hour, minute=0, second=0, day=5):
    return datetime(2026, 1, day, hour, minute, second, tzinfo=INDIA).timestamp()


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "data" / "trafficlens.db")


def watch(totals, start, seconds, fps=20):
    for i in range(int(seconds * fps) + 1):
        totals.see_frame(start + i / fps)


def cross(totals, when, direction=0, name="car", place=0, repeat=False, kind="vehicle"):
    totals.add(Crossing(when, kind, name, direction, 1, place, repeat))


def record(store, survey, start, seconds, crossings=(), ended="closed"):
    """One finished run. `crossings` are (seconds after start, options)."""
    totals = Totals(SCENE, live=True, start=start)
    writer = RunWriter(store, SCENE, start, survey)
    watch(totals, start, seconds)
    for after, options in crossings:
        cross(totals, start + after, **options)
    assert writer.save(totals.take_changes(), totals.last_time, start + seconds, ended=ended)
    return totals


def read(text):
    return list(csv.DictReader(io.StringIO(text.lstrip("\ufeff"))))


def test_results_survive_and_repeated_saves_never_double_count(store):
    survey = store.add_survey("Pilot", "survey", active=True)
    start = at(10)
    totals, writer = Totals(SCENE, live=True, start=start), RunWriter(store, SCENE, start, survey)
    for i in range(90):  # saved every second, over a change of minute
        watch(totals, start + i, 1, fps=10)
        if i % 10 == 0:
            cross(totals, start + i + 0.5)
        assert writer.save(totals.take_changes(), totals.last_time, start + i + 1)
    totals.take_back(Crossing(start + 80.5, "vehicle", "car", 0, 1))
    writer.save(totals.take_changes(), totals.last_time, start + 90)
    assert totals.take_changes()[0] == {}  # nothing new, so nothing is written again
    data = summarise(Store(store.path), survey, now=start + 91)
    assert data["vehicles"] == totals.total("vehicle") == 8
    assert data["coverage"]["percent"] == 100 and data["gap_count"] == 0


def test_a_failed_save_is_tried_again(store, monkeypatch, capsys):
    survey = store.add_survey("Pilot", "survey")
    totals, writer = Totals(SCENE, live=True, start=at(10)), RunWriter(store, SCENE, at(10), survey)
    watch(totals, at(10), 5)
    cross(totals, at(10, 0, 2))
    busy = sqlite3.connect(store.path)
    busy.execute("BEGIN IMMEDIATE")  # another program is writing
    connect = sqlite3.connect
    monkeypatch.setattr(store_module.sqlite3, "connect", lambda path, **_: connect(path, timeout=0.05, isolation_level=None))
    changes = totals.take_changes()
    assert not writer.save(changes, totals.last_time, at(10, 0, 5))
    assert "Trying again" in capsys.readouterr().out
    totals.put_back(changes)
    busy.close()
    assert writer.save(totals.take_changes(), totals.last_time, at(10, 0, 5))
    assert summarise(store, survey, now=at(10, 0, 6))["vehicles"] == 1


def test_a_crash_and_restart_adds_up_and_shows_the_gap(store):
    survey = store.add_survey("Pilot", "survey", active=True)
    record(store, survey, at(10), 90, [(5, {}), (70, {})], ended=None)  # power cut at 10:01:30
    record(store, survey, at(10, 1, 50), 60, [(5, {}), (15, {})])  # 10:01 belongs to both runs
    data = summarise(store, survey, now=at(10, 2, 51))
    assert data["vehicles"] == 4
    assert [(g["from"][-8:], g["to"][-8:], g["reason"]) for g in data["gaps"]] == [
        ("10:01:30", "10:01:50", "TrafficLens stopped unexpectedly")]
    rows = [r for r in minute_rows(store, survey, "vehicle", at(10, 2, 51)) if r["road"] == "Main road" and r["direction"] == "Kochi"]
    assert [(r["minute_start"][-5:], r["seconds_covered"], r["total_vehicles"]) for r in rows] == [
        ("10:00", 60.0, 1), ("10:01", 40.0, 2), ("10:02", 50.0, 1)]


def test_missing_time_is_unknown_not_zero(store):
    survey = store.add_survey("Pilot", "survey", active=True)
    record(store, survey, at(10), 600, [(5, {})])
    record(store, survey, at(13), 600)
    data = summarise(store, survey, now=at(13, 10, 1))
    assert [(b["label"], b["vehicles"]) for b in data["buckets"]] == [
        ("10:00", 1), ("11:00", None), ("12:00", None), ("13:00", 0)]
    assert data["coverage"]["percent"] == pytest.approx(100 * 20 / 190, abs=0.1)
    # Later, it should be counting but the app is closed: that is missing time too.
    later = summarise(store, survey, now=at(14, 10))
    assert later["coverage"]["percent"] < data["coverage"]["percent"]
    assert later["gaps"][0]["reason"] == "TrafficLens was closed"
    store.set_active(survey, False)  # stopped on purpose, so the period ends there
    assert summarise(store, survey, now=at(20))["coverage"] == data["coverage"]


def test_days_and_hours_change_at_midnight_in_india(store):
    survey = store.add_survey("Night", "survey")
    record(store, survey, at(23, 59), 120, [(59.5, {}), (60.5, {"direction": 1})])
    midnight = datetime(2026, 1, 5, 18, 30, tzinfo=timezone.utc).timestamp()
    assert stamp(midnight) == "2026-01-06 00:00:00"
    data = summarise(store, survey)
    assert data["days"] == ["2026-01-05", "2026-01-06"]
    assert [(b["day"], b["label"], b["vehicles"]) for b in data["buckets"]] == [
        ("2026-01-05", "23:00", 1), ("2026-01-06", "00:00", 1)]
    for day, ways in (("2026-01-05", [1, 0]), ("2026-01-06", [0, 1])):
        one = summarise(store, survey, day)
        assert one["vehicles"] == 1 and [w["count"] for w in one["lines"][0]["directions"]] == ways
        assert one["coverage"]["expected"] == 60
    with store.open() as db:  # stored as UTC
        assert db.execute("SELECT MIN(minute) FROM minutes").fetchone()[0] * 60 == midnight - 60


def test_dashboard_and_csv_files_agree(store, tmp_path):
    survey = store.add_survey("Same", "survey")
    totals = record(store, survey, at(10, 0, 20), 600, [
        (3, {}), (3, {"place": 1, "direction": 1, "repeat": True}), (100, {"name": "truck", "direction": 1}),
        (200, {"place": 1}), (300, {"kind": "pedestrian", "name": "person"}), (301, {"name": "motorcycle"})])
    files = {p.stem.split("_")[-1]: p.read_text(encoding="utf-8-sig") for p in totals.export(tmp_path, "x")}
    for kind in ("vehicle", "pedestrian"):
        assert read(to_csv(minute_rows(store, survey, kind))) == read(files[f"{kind}s"])
    data = summarise(store, survey)
    rows = read(files["vehicles"])
    assert data["vehicles"] == totals.total("vehicle") == sum(int(r["not_counted_before"]) for r in rows) == 4
    assert [line["total"] for line in data["lines"]] == [3, 2, 1]
    assert sum(b["vehicles"] for b in data["buckets"]) == sum(c["overall"] for c in data["classes"]) == 4
    assert data["pedestrians"] == 1


def test_lost_video_is_listed_and_exported(store):
    survey = store.add_survey("Gaps", "survey")
    totals, writer = Totals(SCENE, live=True, start=at(10)), RunWriter(store, SCENE, at(10), survey)
    watch(totals, at(10, 0, 5), 20)
    watch(totals, at(10, 1), 5)
    writer.save(totals.take_changes(), totals.last_time, at(10, 1, 30))  # lost again, and still running
    assert [(r["from"][-5:], r["to"][-5:], r["reason"]) for r in gap_rows(store, survey)] == [
        ("00:00", "00:05", "No video from the camera"), ("00:25", "01:00", "No video from the camera"),
        ("01:05", "01:30", "No video from the camera")]
    assert summarise(store, survey)["coverage"]["covered"] == pytest.approx(25)


def test_video_files_are_kept_apart(store):
    totals = Totals(SCENE)
    watch(totals, 0, 70)
    cross(totals, 65)
    writer = RunWriter(store, SCENE, time.time(), name="road.mp4", kind="file")
    writer.save(totals.take_changes(), totals.last_time, time.time(), ended="stopped")
    data = summarise(store, writer.survey_id)
    assert data["survey"]["kind"] == "file" and data["days"] == [] and data["by_day"] == []
    assert [(b["label"], b["vehicles"]) for b in data["buckets"]] == [("0:00", 0), ("0:01", 1)]
    assert minute_rows(store, writer.survey_id, "vehicle")[-1]["video_minute"] == "00:01"
    assert to_pdf(store, writer.survey_id).startswith(b"%PDF")


def test_only_one_survey_and_one_counter(store):
    store.add_survey("A", "survey", active=True)
    with pytest.raises(ValueError, match="Another survey"):
        store.add_survey("B", "survey", active=True)
    lock = CountingLock(store.path.with_name("counting.lock"))
    with pytest.raises(ValueError, match="already counting"):
        CountingLock(store.path.with_name("counting.lock"))
    lock.release()
    CountingLock(store.path.with_name("counting.lock")).release()


def test_upgrades_keep_results_and_make_a_backup(store, monkeypatch):
    survey = store.add_survey("Old", "survey")
    record(store, survey, at(10), 60, [(5, {})])
    monkeypatch.setattr(store_module, "MIGRATIONS", [*store_module.MIGRATIONS, ["ALTER TABLE surveys ADD COLUMN note TEXT"]])
    newer = Store(store.path)
    assert newer.survey(survey)["note"] is None and summarise(newer, survey)["vehicles"] == 1
    assert len(list((store.path.parent.parent / "backups").glob("*.db"))) == 1
    monkeypatch.undo()
    with pytest.raises(ValueError, match="newer TrafficLens"):
        Store(store.path)


def test_backup_command_and_damaged_file(store, tmp_path, capsys):
    survey = store.add_survey("Keep", "survey")
    record(store, survey, at(10), 60, [(5, {})])
    assert main.main(["--backup"]) == main.main(["--backup"]) == 0
    copies = list((tmp_path / "backups").iterdir())
    assert len(copies) == 2 and all(c.suffix == ".db" for c in copies)
    assert summarise(Store(copies[0]), survey)["vehicles"] == 1
    bad = tmp_path / "bad.db"
    bad.write_bytes(b"not a database" * 100)
    with pytest.raises(ValueError, match="Nothing was changed"):
        Store(bad)
    assert bad.read_bytes() == b"not a database" * 100


def test_report_and_csv_are_safe_with_odd_names(store):
    odd = Scene(Line((0.5, 0), (0.5, 1), ("=cmd|x", "<b>കൊച്ചി")), 1.0)
    writer = RunWriter(store, odd, at(10), store.add_survey("A & B <i> കേരളം", "survey"))
    totals = Totals(odd, live=True, start=at(10))
    watch(totals, at(10), 5)
    writer.save(totals.take_changes(), totals.last_time, at(10, 0, 5), ended="stopped")
    assert to_pdf(store, writer.survey_id).startswith(b"%PDF")
    assert "'=cmd|x" in to_csv(minute_rows(store, writer.survey_id, "vehicle"))


# The server

PRETEND = """
import sys, time
from pathlib import Path
from trafficlens.scene import load_scene
from trafficlens.store import RunWriter, Store
import os, threading
database, scene, survey = sys.argv[1], sys.argv[2], int(sys.argv[-1])
stop = threading.Event()
threading.Thread(target=lambda: (os.read(0, 1), stop.set()), daemon=True).start()
now = time.time()
writer = RunWriter(Store(Path(database)), load_scene(Path(scene)), now, survey)
while True:
    ended = "closed" if stop.wait(0.1) else None
    writer.save(({}, {}, []), time.time(), time.time(), {"camera": "connected", "ended": ended}, ended)
    if ended:
        break
"""


@pytest.fixture
def program(store, tmp_path):
    from trafficlens.scene import save_scene

    save_scene(SCENE, tmp_path / "scene.json")
    counter = CounterProgram(store, [sys.executable, "-c", PRETEND, str(store.path), str(tmp_path / "scene.json")])
    yield counter
    counter.close()


def client(store, counter, tmp_path, **options):
    return TestClient(create_app(store, counter, tmp_path / "backups", tmp_path / "none", **options),
                      base_url="http://127.0.0.1:8000", headers={"X-TrafficLens": "1"})


def wait_for(web, state):
    for _ in range(100):
        now = web.get("/api/status").json()
        if now["state"] == state:
            return now
        time.sleep(0.1)
    raise AssertionError(f"{state} expected, but it is {now}")


def test_start_stop_and_continue_from_the_dashboard(store, program, tmp_path):
    with client(store, program, tmp_path) as web:
        assert web.get("/api/status").json()["state"] == "idle"
        assert web.post("/api/surveys", json={"name": "  ", "kind": "survey"}).status_code == 409
        number = web.post("/api/surveys", json={"name": " Main  junction ", "kind": "survey"}).json()["id"]
        assert wait_for(web, "counting")["survey"]["name"] == "Main junction"
        assert web.post("/api/surveys", json={"name": "Second", "kind": "survey"}).status_code == 409
        web.post("/api/stop")
        wait_for(web, "idle")
        assert not program.running()
        assert store.runs(number)[0]["ended"] == "stopped"
        web.post(f"/api/surveys/{number}/continue")
        wait_for(web, "counting")
    # Closing the app stops the counter, but the survey carries on next time.
    assert not program.running() and store.runs(number)[1]["ended"] == "closed"
    assert store.active_survey()["id"] == number
    with client(store, program, tmp_path) as web:
        wait_for(web, "counting")
        program.process.kill()
        assert "unexpectedly" in wait_for(web, "problem")["message"]
    assert len(store.runs(number)) == 3


def test_a_start_that_cannot_work_is_explained(store, tmp_path):
    def check():
        raise ValueError("Draw the counting line first.")

    counter = CounterProgram(store, ["never"], check)
    with client(store, counter, tmp_path) as web:
        answer = web.post("/api/surveys", json={"name": "A", "kind": "survey"})
        assert answer.status_code == 409 and "Draw the counting line" in answer.json()["detail"]
        assert store.surveys() == []
    store.add_survey("Left running", "survey", active=True)
    with client(store, counter, tmp_path) as web:
        assert "Draw the counting line" in web.get("/api/status").json()["message"]


def test_only_this_computers_own_page_can_use_the_server(store, program, tmp_path):
    with client(store, program, tmp_path) as web:
        assert web.get("/api/status", headers={"Host": "evil.example"}).status_code == 400
        for path in ("/api/surveys", "/api/stop", "/api/backup"):
            assert web.post(path, headers={"X-TrafficLens": ""}, json={"name": "x", "kind": "survey"}).status_code == 403
        assert "default-src 'self'" in web.get("/api/status").headers["Content-Security-Policy"]
        assert web.get("/openapi.json").status_code == 404


def test_downloads(store, program, tmp_path):
    survey = store.add_survey("Main junction / 1", "survey")
    record(store, survey, at(10), 90, [(5, {})])
    with client(store, program, tmp_path) as web:
        assert [s["name"] for s in web.get("/api/surveys").json()] == ["Main junction / 1"]
        page = web.get(f"/api/surveys/{survey}").json()
        rows = read(web.get(f"/api/surveys/{survey}/vehicles.csv").text)
        assert page["vehicles"] == sum(int(r["not_counted_before"]) for r in rows) == 1
        pdf = web.get(f"/api/surveys/{survey}/report.pdf?day=2026-01-05")
        assert pdf.content.startswith(b"%PDF") and "Main_junction_1_" in pdf.headers["Content-Disposition"]
        assert web.get(f"/api/surveys/{survey}/gaps.csv").status_code == 409  # none, and it says so
        assert web.get("/api/surveys/99").status_code == 404
        assert web.get(f"/api/surveys/{survey}?day=nonsense").status_code == 409
        assert web.post("/api/backup").json()["file"].startswith("backups")


def test_start_bat_options():
    assert main.parse_args(["--dashboard"]).scene.name == "live.json"
    for option in (["--setup"], ["--record-minutes", "5"]):
        args = main.parse_args(["--dashboard", *option])
        assert args.live and not args.dashboard and args.scene.name == "live.json"


# The counter, saving while it runs


class Blocks:
    """One car crossing the main road line, then nothing."""

    x = 0.0

    def update(self, frame):
        from trafficlens.tracking import Track

        self.x += 4
        return [Track(1, "car", 0.9, (int(self.x) - 10, 30, int(self.x) + 10, 50))] if self.x < 150 else []


def live_run(store, tmp_path, monkeypatch, tracker, draw):
    import numpy as np

    from trafficlens import live

    class Frames:
        def isOpened(self):
            return True

        def read(self):
            time.sleep(0.01)
            return True, np.zeros((90, 160, 3), np.uint8)

        def release(self):
            pass

    survey = store.add_survey("Live", "survey", active=True)
    camera = live.LiveCamera(live.CameraSettings("rtsp://secret", "cam", 554), lambda _: Frames(), lambda _: True,
                             lambda _: None).start()
    args = main.parse_args(["--live", "--survey", str(survey), "--output", str(tmp_path / "out")])
    args.recordings = tmp_path
    view = main.LiveView(args, camera, tracker, "cpu", SCENE, RunWriter(store, SCENE, time.time(), survey))
    monkeypatch.setattr(view, "draw", lambda: draw(view))
    try:
        view.run()
    finally:
        camera.stop()
        assert not (tmp_path / "out").exists()  # surveys are exported from the dashboard
    return survey


def test_pressing_q_ends_the_survey_and_saves_everything(store, tmp_path, monkeypatch):
    live_run(store, tmp_path, monkeypatch, Blocks(), lambda view: len(view.processed) > 60)
    [survey] = store.surveys()
    assert not survey["active"] and store.runs(survey["id"])[0]["ended"] == "stopped"
    assert summarise(store, survey["id"])["vehicles"] == 1
    report, _ = store.status()
    assert report["ended"] == "stopped" and "secret" not in str(report)


def test_a_problem_keeps_the_survey_and_its_counts(store, tmp_path, monkeypatch):
    class Breaks(Blocks):
        def update(self, frame):
            if self.x > 160:
                raise RuntimeError("graphics card problem")
            return super().update(frame)

    with pytest.raises(RuntimeError, match="graphics card"):
        live_run(store, tmp_path, monkeypatch, Breaks(), lambda view: False)
    survey = store.active_survey()  # still active, so it can be tried again
    assert store.runs(survey["id"])[0]["ended"] == "failed"
    assert summarise(store, survey["id"])["vehicles"] == 1


def test_a_counted_video_file_reaches_the_dashboard(tmp_path):
    counting = main.Counting(SCENE, 160, 90)
    counting.next_check = 99
    tracker = Blocks()
    for i in range(60):
        counting.update(None, tracker.update(None), i / 20)
    main.save_file_test(main.argparse.Namespace(database=main.DATABASE, video=tmp_path / "road.mp4"), counting)
    store = Store(main.DATABASE)
    [survey] = store.surveys()
    assert (survey["name"], survey["kind"]) == ("road.mp4", "file")
    assert summarise(store, survey["id"])["vehicles"] == counting.totals.total("vehicle") == 1
