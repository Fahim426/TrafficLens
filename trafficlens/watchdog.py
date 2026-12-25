"""Runs TrafficLens unattended. Windows Task Scheduler starts this when the laptop is switched on.

It opens the dashboard program without any window, writes everything it prints to
logs/trafficlens.log, and starts it again if it closes or stops answering. The dashboard
does the same for the counter, see care.py. If this program ends, the dashboard and the
counter save and close too, and Windows starts everything again within 5 minutes.
"""

import argparse
import logging
import os
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from logging.handlers import RotatingFileHandler
from pathlib import Path

from .clock import india
from .health import computer_uptime, keep_awake
from .restarts import RestartLimit
from .store import CountingLock, Store

ROOT = Path(__file__).resolve().parent.parent
ADDRESS = "http://127.0.0.1:8000/api/me"
LOG_BYTES, LOG_FILES = 1_000_000, 10
CHECK_SECONDS = 10
START_SECONDS = 180  # for the first answer
QUIET_SECONDS = 90  # without an answer
CLOSE_SECONDS = 60
JUST_STARTED = 600  # a laptop that is on for less than this was probably restarted


def make_log(folder: Path) -> logging.Logger:
    """A log in India time that never grows beyond about 11 MB."""
    folder.mkdir(parents=True, exist_ok=True)
    log = logging.Logger("trafficlens")
    handler = RotatingFileHandler(folder / "trafficlens.log", maxBytes=LOG_BYTES, backupCount=LOG_FILES, encoding="utf-8")
    form = logging.Formatter("%(asctime)s  %(message)s", "%Y-%m-%d %H:%M:%S")
    form.converter = lambda seconds: india(seconds).timetuple()
    handler.setFormatter(form)
    log.addHandler(handler)
    return log


def answers(address=ADDRESS) -> bool:
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(address, timeout=10):
            return True
    except urllib.error.HTTPError:
        return True  # an answer, even if it is a complaint
    except (OSError, ValueError):
        return False


class Watchdog:
    def __init__(self, command, log, note, answers=answers, limit=None,
                 check=CHECK_SECONDS, start=START_SECONDS, quiet=QUIET_SECONDS, close=CLOSE_SECONDS):
        self.command, self.log, self.note, self.answers = command, log, note, answers
        self.limit = limit or RestartLimit()
        self.check_seconds, self.start_seconds, self.quiet_seconds, self.close_seconds = check, start, quiet, close
        self.told_limit = False

    def run(self, stopping: threading.Event):
        waiting = False
        while not stopping.is_set():
            if self.answers():  # someone opened start.bat. Two copies cannot run together
                if not waiting:
                    waiting = True
                    self.log.info("TrafficLens is already open in a window. Waiting until it is closed.")
                stopping.wait(self.check_seconds)
                continue
            waiting = False
            reason = self._look_after(stopping)
            if stopping.is_set():
                return
            now = time.monotonic()
            wait = self.limit.delay(now)
            if self.limit.reached(now) and not self.told_limit:
                self.told_limit = True
                self.note("limit", f"The dashboard failed {self.limit.most} times within an hour, so the next try is later.")
            self.log.info(f"{reason}. Starting it again in {wait:.0f} seconds.")
            if stopping.wait(wait):
                return
            self.limit.add(time.monotonic())
            self.note("restart", f"{reason}. Starting it again.")

    def _look_after(self, stopping) -> str:
        """Run the dashboard until it ends or must be ended. Returns why."""
        process = subprocess.Popen(
            self.command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            # Survey names can be in Malayalam, which the usual Windows encoding cannot write.
            env={**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8:backslashreplace"},
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        threading.Thread(target=self._copy_output, args=(process.stdout,), daemon=True, name="output").start()
        good, limit = time.monotonic(), self.start_seconds
        last = good
        try:
            while not stopping.wait(self.check_seconds):
                if process.poll() is not None:
                    return f"The dashboard closed unexpectedly (code {process.returncode})"
                now = time.monotonic()
                if self.answers():
                    good, limit = time.monotonic(), self.quiet_seconds
                    self.told_limit = False
                elif now - last > 60 + self.check_seconds:
                    good = now  # the laptop slept, so give it time again
                elif now - good > limit:
                    return "The dashboard stopped answering"
                last = now
            return "Stopped"
        finally:
            self._close(process)

    def _close(self, process):
        """Closing its input asks the dashboard, and through it the counter, to save and finish."""
        process.stdin.close()
        try:
            process.wait(self.close_seconds)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(10)

    def _copy_output(self, output):
        for line in output:
            text = line.decode("utf-8", "replace").rstrip()
            if text:
                self.log.info(text)


def main() -> int:
    parser = argparse.ArgumentParser(description="Runs TrafficLens unattended.")
    parser.add_argument("--root", type=Path, default=ROOT, help=argparse.SUPPRESS)
    root = parser.parse_args().root
    log = make_log(root / "logs")
    try:
        lock = CountingLock(root / "data" / "watchdog.lock", "The watchdog is already running.")
    except ValueError as error:
        print(error)
        return 0

    def note(kind: str, text: str):
        """Keep it for the dashboard. The log has it in any case."""
        try:
            Store(root / "data" / "trafficlens.db").add_event(kind, text)
        except (ValueError, sqlite3.Error) as error:
            log.info(f"WARNING: could not save this event ({type(error).__name__}): {text}")

    keep_awake()
    fresh = computer_uptime() < JUST_STARTED
    text = "TrafficLens started" + (" after the laptop was switched on or restarted." if fresh else " in unattended mode.")
    log.info(text)
    note("start", text)
    command = [sys.executable, str(root / "main.py"), "--dashboard", "--watched", "--no-browser", "--no-window"]
    stopping = threading.Event()
    try:
        Watchdog(command, log, note).run(stopping)
    except KeyboardInterrupt:
        log.info("Stopped with Ctrl+C.")
    except Exception:
        log.exception("The watchdog had an error. Windows starts it again within 5 minutes.")
        return 1
    finally:
        lock.release()
    return 0


if __name__ == "__main__":
    sys.exit(main())
