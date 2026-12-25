"""Phase 6 checks: restarting by itself, the limit on that, the log, laptop warnings and the Windows script."""

import json
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

import main
from test_phase4 import SCENE, client, wait_for
from trafficlens import alerts, health
from trafficlens.alerts import Alerts
from trafficlens.care import CounterCare
from trafficlens.health import Health
from trafficlens.restarts import RestartLimit
from trafficlens.scene import save_scene
from trafficlens.server import CounterProgram
from trafficlens.store import CountingLock, Store
from trafficlens.summary import summarise
from trafficlens.watchdog import Watchdog, make_log

# A counter that counts one vehicle at each start. "dies" ends at once, "deaf" never closes when asked.
COUNTER = """
import os, sys, threading, time
from pathlib import Path
from trafficlens.counting import Crossing
from trafficlens.results import Totals
from trafficlens.scene import load_scene
from trafficlens.store import RunWriter, Store
database, scene, mode, survey = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3], int(sys.argv[-1])
if mode == "dies":
    sys.exit(1)
stop = threading.Event()
threading.Thread(target=lambda: (os.read(0, 1), stop.set()), daemon=True).start()
scene, now = load_scene(scene), time.time()
totals, writer, frames = Totals(scene, True, now), RunWriter(Store(database), scene, now, survey), 0
totals.see_frame(now + 0.01)
totals.add(Crossing(now + 0.01, "vehicle", "car", 0, 1))
while True:
    ended = "closed" if stop.wait(0.05) and mode != "deaf" else None
    frames += 1
    totals.see_frame(time.time())
    writer.save(totals.take_changes(), totals.last_time, time.time(), {"camera": "connected", "frames": frames, "ended": ended}, ended)
    if ended:
        break
"""


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "data" / "trafficlens.db")


@pytest.fixture
def make_counter(store, tmp_path):
    save_scene(SCENE, tmp_path / "scene.json")
    made = []

    def make(mode="good"):
        made.append(CounterProgram(store, [sys.executable, "-c", COUNTER, str(store.path), str(tmp_path / "scene.json"), mode]))
        return made[-1]

    yield make
    for counter in made:
        counter.stop()
        counter.kill(patience=5)


def texts(store):
    return [e["text"] for e in store.events()][::-1]


def until(true, seconds=15):
    ends = time.monotonic() + seconds
    while not true():
        assert time.monotonic() < ends, "this never happened"
        time.sleep(0.05)


# How often

def test_restarts_wait_longer_and_have_a_limit_but_never_end():
    limit, now, waits = RestartLimit(), 1000.0, []
    for _ in range(5):
        waits.append(limit.delay(now))
        now += waits[-1]
        limit.add(now)
    assert waits == [5, 10, 20, 40, 80] and limit.reached(now)
    first = 1005
    assert limit.delay(now) == first + 3600 - now  # the sixth has to wait
    assert not limit.reached(first + 3600)
    assert limit.delay(now + 4000) == 5  # after a good hour it starts fresh


# The counter

def test_a_crashed_counter_is_started_again_without_double_counting(store, make_counter, capsys):
    counter = make_counter()
    survey = store.add_survey("Main", "survey")
    counter.start(survey)
    care = CounterCare(store, counter)
    until(lambda: summarise(store, survey)["vehicles"] == 1)
    care.check(0)
    counter.process.kill()
    counter.process.wait()
    care.check(1)
    assert counter.status()["state"] == "problem" and "Trying again at" in counter.status()["message"]
    care.check(3)
    assert not counter.running()  # it waits 5 seconds first
    care.check(6)
    assert counter.running()
    until(lambda: len(store.runs(survey)) == 2 and summarise(store, survey)["vehicles"] == 2)
    data = summarise(store, survey)
    assert data["vehicles"] == 2 == sum(b["vehicles"] or 0 for b in data["buckets"])  # one from each run
    assert [r["ended"] for r in store.runs(survey)] == [None, None]
    assert texts(store) == ["Counting stopped unexpectedly. Starting the counter again."]


def test_a_counter_that_always_fails_reaches_the_limit(store, make_counter):
    counter = make_counter("dies")
    counter.start(store.add_survey("Main", "survey"))
    care, now, starts = CounterCare(store, counter), 0.0, []
    add = care.limit.add
    care.limit.add = lambda when: (starts.append(when), add(when))
    while now < 7500:  # two hours
        counter.process.wait()
        care.check(now)
        now += 10
        if now == 1500:
            assert len(starts) == 5 and "Trying again at" in counter.status()["message"]
    assert len(starts) > 10  # it never gives up completely
    assert all(sum(t <= other < t + 3600 for other in starts) <= 5 for t in starts)
    assert sum("5 times" in t for t in texts(store)) == 1  # said once, not every time


def test_stopping_on_purpose_is_never_undone(store, make_counter):
    counter = make_counter()
    survey = store.add_survey("Main", "survey")
    counter.start(survey)
    care = CounterCare(store, counter)
    until(lambda: counter.status()["state"] == "counting")
    store.set_active(survey, False)
    counter.stop()
    counter.process.wait(10)
    for now in range(0, 60, 2):
        care.check(now)
    counter.revive(survey)  # even if care.py was just about to
    assert not counter.running() and store.events() == [] and store.runs(survey)[0]["ended"] == "stopped"
    store.set_active(survey, True)
    counter.closed = True  # the dashboard is closing
    counter.revive(survey)
    assert not counter.running()


class Pretend:
    """A running counter with a status that the test chooses."""

    def __init__(self, store):
        self.store, self.stopping, self.next_try, self.problem = store, False, None, ""
        self.actions = []

    def running(self):
        return True

    def kill(self):
        self.actions.append("kill")

    def revive(self, survey_id):
        self.actions.append("start")


def watch(store, monkeypatch, report, seconds, age=1.0, health=None, step=2):
    counter = Pretend(store)
    care = CounterCare(store, counter, health)
    frames = iter(range(10**6))
    monkeypatch.setattr(store, "status", lambda: (report(next(frames)), age))
    now = 0
    while now <= seconds and not counter.actions:
        care.check(now)
        now += step
    return counter.actions, now


def test_a_counter_that_stands_still_is_replaced(store, monkeypatch):
    store.add_survey("Main", "survey", active=True)
    still = lambda n: {"camera": "connected", "frames": 7}
    moving = lambda n: {"camera": "connected", "frames": n}
    assert watch(store, monkeypatch, moving, 1000)[0] == []
    actions, after = watch(store, monkeypatch, still, 1000)
    assert actions == ["kill", "start"] and 60 <= after <= 70
    actions, after = watch(store, monkeypatch, moving, 1000, age=30)  # no reports at all
    assert actions == ["kill", "start"] and 60 <= after <= 70
    actions, after = watch(store, monkeypatch, lambda n: {}, 1000)  # never got ready
    assert actions == ["kill", "start"] and after >= 300
    assert watch(store, monkeypatch, still, 1000, step=60)[0] == []  # the laptop slept between checks


def test_a_camera_problem_is_left_to_the_camera_reader(store, monkeypatch):
    store.add_survey("Main", "survey", active=True)
    for state in ("cannot reach camera", "camera refused", "connecting"):
        assert watch(store, monkeypatch, lambda n: {"camera": state, "frames": 7}, 1000)[0] == [], state
    actions, after = watch(store, monkeypatch, lambda n: {"camera": "no picture", "frames": 7}, 1000)
    assert actions == ["kill", "start"] and after >= 180


def test_a_late_graphics_card_is_tried_again_once(store, monkeypatch, tmp_path):
    store.add_survey("Main", "survey", active=True)
    laptop = Health(tmp_path)
    report = lambda n: {"camera": "connected", "frames": n, "gpu_missing": True}
    assert watch(store, monkeypatch, report, 100, health=laptop)[0] == []  # there is no such card
    laptop.latest = {"gpu_temperature": 50}
    counter = Pretend(store)
    care = CounterCare(store, counter, laptop)
    for now in range(0, 200, 2):
        care.check(now)
    assert counter.actions == ["kill", "start"]


def test_a_counter_that_will_not_close_is_ended(store, make_counter):
    counter = make_counter("deaf")
    survey = store.add_survey("Main", "survey")
    counter.start(survey)
    until(lambda: store.runs(survey))
    counter.kill(patience=0.5)
    assert not counter.running()
    until(lambda: counter.status()["state"] == "problem", 3)


def test_a_stuck_program_ends_itself_when_its_parent_is_gone():
    code = "import main, time; main.stop_with_parent(0.5); time.sleep(60)"
    stuck = subprocess.Popen([sys.executable, "-c", code], stdin=subprocess.PIPE, cwd=main.ROOT)
    stuck.stdin.close()
    assert stuck.wait(30) == 3


def test_a_new_counter_waits_for_the_old_one(store):
    args = main.argparse.Namespace(database=store.path)
    old = CountingLock(store.path.with_name("counting.lock"))
    with pytest.raises(ValueError, match="already counting"):
        main.lock_camera(args, None)  # from PowerShell it says so at once
    threading.Timer(0.5, old.release).start()
    main.lock_camera(args, threading.Event()).release()


def test_page_shows_the_laptop_and_events(store, make_counter, tmp_path):
    counter = make_counter()
    with client(store, counter, tmp_path, care=True) as web:
        web.post("/api/surveys", json={"name": "Main", "kind": "survey"})
        now = wait_for(web, "counting")
        assert now["health"]["computer_uptime"] > 0 and now["health"]["app_uptime"] < 100
        counter.process.kill()
        until(lambda: any("Starting the counter again" in e["text"] for e in web.get("/api/events").json()), 20)
        wait_for(web, "counting")
    assert not counter.running()


# The laptop

def test_laptop_warnings(tmp_path):
    laptop = Health(tmp_path)
    assert laptop.warnings() == []
    laptop.latest = {"gpu_temperature": 70, "disk_free_gb": 80.0, "battery": None}
    assert laptop.warnings() == []
    laptop.latest = {"gpu_temperature": 88, "disk_free_gb": 1.2, "battery": 40}
    assert [any(word in w for w in laptop.warnings()) for word in ("40%", "1.2 GB", "88 °C")] == [True] * 3


def test_a_laptop_without_an_nvidia_card(monkeypatch, tmp_path):
    monkeypatch.setattr(health.shutil, "which", lambda _: None)
    laptop = Health(tmp_path)
    laptop.look()
    assert laptop.report()["gpu_temperature"] is None and laptop.report()["disk_free_gb"] > 0


# The watchdog

DASHBOARD = """
import os, sys, time
from pathlib import Path
folder, mode = Path(sys.argv[1]), sys.argv[2]
starts = len(list(folder.glob("start*")))
(folder / f"start{starts}").touch()
print("Continuing the survey 'കേരളം'")
if mode == "dies" or mode == "dies once" and starts == 0:
    sys.exit(1)
(folder / "answering").touch()
if mode == "freezes once" and starts == 0:
    time.sleep(0.5)
    (folder / "answering").unlink()
    time.sleep(60)
os.read(0, 1)
(folder / "answering").unlink()
(folder / f"closed{starts}").touch()
"""


@pytest.fixture
def guard(tmp_path):
    stopping, threads = threading.Event(), []

    def start(mode, limit=None):
        notes = []
        log = make_log(tmp_path / "logs")
        dog = Watchdog([sys.executable, "-c", DASHBOARD, str(tmp_path), mode], log, lambda *n: notes.append(n),
                       answers=(tmp_path / "answering").exists, limit=limit or RestartLimit(first_wait=0.1),
                       check=0.1, start=10, quiet=0.5, close=2)
        threads.append(threading.Thread(target=dog.run, args=(stopping,)))
        threads[-1].start()
        return notes

    yield start, stopping
    stopping.set()
    for thread in threads:
        thread.join(15)


@pytest.mark.parametrize("mode, reason", [("dies once", "closed unexpectedly"), ("freezes once", "stopped answering")])
def test_the_dashboard_is_started_again(guard, tmp_path, mode, reason):
    start, stopping = guard
    notes = start(mode)
    until(lambda: (tmp_path / "start1").exists() and (tmp_path / "answering").exists())
    assert [kind for kind, _ in notes] == ["restart"] and reason in notes[0][1]
    stopping.set()  # asks it to close properly
    until(lambda: (tmp_path / "closed1").exists())
    assert "കേരളം" in (tmp_path / "logs" / "trafficlens.log").read_text(encoding="utf-8")


def test_a_dashboard_that_always_fails_reaches_the_limit(guard, tmp_path):
    start, _ = guard
    notes = start("dies", RestartLimit(most=2, first_wait=0.1))
    until(lambda: notes and notes[-1][0] == "limit")
    time.sleep(0.5)
    assert [kind for kind, _ in notes] == ["restart", "restart", "limit"]
    assert len(list(tmp_path.glob("start*"))) == 3


def test_it_waits_while_the_dashboard_is_open_in_a_window(guard, tmp_path):
    start, _ = guard
    (tmp_path / "answering").touch()
    start("good")
    time.sleep(0.5)
    assert not (tmp_path / "start0").exists()
    (tmp_path / "answering").unlink()
    until(lambda: (tmp_path / "start0").exists())


def test_the_log_cannot_fill_the_disk(tmp_path, monkeypatch):
    monkeypatch.setattr("trafficlens.watchdog.LOG_BYTES", 2000)
    log = make_log(tmp_path)
    for i in range(1000):
        log.info(f"line {i} with 100% of something")
    files = list(tmp_path.iterdir())
    assert len(files) == 11 and sum(f.stat().st_size for f in files) < 11 * 2100
    assert (tmp_path / "trafficlens.log").read_text().splitlines()[-1].endswith("line 999 with 100% of something")
    log.handlers[0].close()


def test_the_log_never_names_the_camera(tmp_path, monkeypatch, capsys):
    env = tmp_path / ".env"
    env.write_text("CAMERA_URL=rtsp://192.168.7.7:554/secretpath\nCAMERA_USER=u\nCAMERA_PASSWORD=hunter2\n")
    monkeypatch.setattr(main, "ENV_FILE", env)
    save_scene(SCENE, tmp_path / "s.json")
    monkeypatch.setattr(main, "stop_with_parent", lambda *_: threading.Event())

    def fail(*_):
        raise RuntimeError("rtsp://u:hunter2@192.168.7.7")

    monkeypatch.setattr(main, "choose_device", lambda _: ("cpu", ""))
    monkeypatch.setattr(main, "RoadTracker", lambda *_: type("T", (), {"update": lambda *_: None})())
    monkeypatch.setattr(main, "LiveCamera", fail)
    with pytest.raises(RuntimeError):
        main.main(["--live", "--survey", "1", "--no-window", "--scene", str(tmp_path / "s.json")])
    out = capsys.readouterr()
    status = json.dumps(Store(main.DATABASE).status()[0])
    for secret in ("192.168.7.7", "hunter2", "secretpath"):
        assert secret not in out.out + out.err + status
    assert "RuntimeError" in status


# Alerts. No test sends anything to the internet

CODE = "https://hc-ping.com/01234567-89ab-cdef-0123-456789abcdef"


class Counting:
    state = "counting"

    def status(self):
        return {"state": self.state}


@pytest.fixture
def signals(store, tmp_path):
    env = tmp_path / ".env"
    env.write_text(f"CAMERA_URL=rtsp://cam/x\nALERT_URL={CODE}\n")
    sent = []
    made = Alerts(store, Counting(), env, sent.append)
    return made, sent, env


def test_signals_are_sent_only_while_pictures_are_counted(store, signals):
    alert, sent, _ = signals

    def look(frames, state="counting"):
        store.set_status({"camera": "connected", "frames": frames})
        alert.counter.state = state
        before = len(sent)
        alert.check()
        return len(sent) - before

    assert look(100) == 1 and look(200) == 1 and sent[0] == CODE
    assert look(200) == 0  # stands still
    for state in ("no_video", "problem", "starting", "stopping", "idle"):
        assert look(300 + len(state), state) == 0, state
    assert look(5) == 1  # started again, so the service sees that it recovered
    assert alert.report()["on"] and alert.report()["last"] and alert.warnings() == []


def test_alerts_are_off_until_a_link_is_given(store, signals, capsys):
    alert, sent, env = signals
    store.set_status({"camera": "connected", "frames": 1})
    for text in ("", "ALERT_URL=\n"):
        env.write_text(text)
        alert.check()
        assert not alert.report()["on"] and alert.warnings() == []
    for wrong in ("https://example.com/01234567-89ab-cdef-0123-456789abcdef", CODE + "/fail", CODE.replace("https", "http"), "secretcode"):
        env.write_text(f"ALERT_URL={wrong}\n")
        alert.check()
        assert "Copy the ping link" in alert.warnings()[0] and wrong not in alert.warnings()[0]
    env.unlink()
    alert.check()
    assert sent == [] and capsys.readouterr().out.count("WARNING") == 1  # said once


def test_a_signal_that_fails_is_explained_without_the_link(store, signals, capsys):
    alert, _, _ = signals

    def no_internet(link):
        raise OSError(f"cannot open {link}")

    for number, (get, words) in enumerate([(no_internet, "laptop's internet"), (lambda _: "OK (not found)", "does not know")]):
        alert.send = lambda link: alerts.send(link, get)
        store.set_status({"camera": "connected", "frames": number})
        alert.check()
        assert words in alert.warnings()[0]
    alert.send = lambda link: alerts.send(link, lambda _: "OK")
    store.set_status({"camera": "connected", "frames": 9})
    alert.check()
    assert alert.warnings() == []
    assert "hc-ping" not in capsys.readouterr().out


def test_a_signal_is_empty(monkeypatch):
    """Only the link itself leaves the laptop, without even the name of this program."""
    seen = []

    class Answer:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def read(self, _):
            return b"OK"

    monkeypatch.setattr(alerts.urllib.request, "urlopen", lambda asked, timeout: seen.append(asked) or Answer())
    alerts.send(CODE)
    assert seen == [CODE]


def test_the_test_alert_command(signals, monkeypatch, capsys):
    _, sent, env = signals
    assert "should arrive" in alerts.test_alert(env, sent.append) and sent == [CODE + "/fail"]
    env.write_text("CAMERA_URL=rtsp://cam/x\n")
    monkeypatch.setattr(main, "ENV_FILE", env)
    assert main.main(["--test-alert"]) == 2
    assert "not set up" in capsys.readouterr().err


def test_page_shows_the_alerts(store, make_counter, tmp_path):
    (tmp_path / ".env").write_text("ALERT_URL=wrong\n")
    with client(store, make_counter(), tmp_path, env=tmp_path / ".env") as web:
        now = web.get("/api/status").json()
        assert now["alerts"]["on"] and "Copy the ping link" in now["warnings"][0]


# Windows

def test_the_windows_task_is_right_for_long_runs():
    """Builds the task without adding it to Windows."""
    script = Path(main.ROOT, "trafficlens", "unattended.ps1")
    ask = (f". '{script}' -Action load; $t = New-TrafficLensTask; "
           "@{battery=$t.Settings.DisallowStartIfOnBatteries -or $t.Settings.StopIfGoingOnBatteries; "
           "limit=$t.Settings.ExecutionTimeLimit; twice=\"$($t.Settings.MultipleInstances)\"; "
           "triggers=@($t.Triggers | % { $_.CimClass.CimClassName }); account=\"$($t.Principal.LogonType)\"; "
           "run=$t.Actions[0].Arguments; folder=$t.Actions[0].WorkingDirectory} | ConvertTo-Json")
    done = subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ask],
                          capture_output=True, text=True, timeout=60)
    task = json.loads(done.stdout)
    assert not task["battery"] and task["limit"] == "PT0S" and task["twice"] == "IgnoreNew"
    assert task["triggers"] == ["MSFT_TaskBootTrigger", "MSFT_TaskTimeTrigger"] and task["account"] == "S4U"
    assert task["run"] == "-m trafficlens.watchdog" and Path(task["folder"]) == main.ROOT
