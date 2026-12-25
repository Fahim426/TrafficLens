"""Keeps the counter counting: starts it again after a crash, or when it stops processing pictures.

This runs inside the dashboard program. watchdog.py looks after the dashboard itself.
"""

import threading
import time

from .restarts import PERIOD, RestartLimit

CHECK_SECONDS = 2
START_SECONDS = 300  # loading the model on a busy laptop just after it was switched on
QUIET_SECONDS = 60  # without a report, or without a new picture being counted
NO_PICTURE_SECONDS = 180  # the camera reader normally reconnects by itself well before this
STOP_SECONDS = 60


class CounterCare:
    def __init__(self, store, counter, health=None, limit=None):
        self.store, self.counter, self.health = store, counter, health
        self.limit = limit or RestartLimit()
        self.last_check = None
        self.trouble, self.since = None, 0.0  # what is wrong now, and since when
        self.frames = None
        self.due = None  # when to start the counter again
        self.told_limit = False
        self.tried_gpu = False

    def run(self, stopping: threading.Event):
        while not stopping.wait(CHECK_SECONDS):
            try:
                self.check(time.monotonic())
            except Exception as error:  # for example a busy disk. Never stop looking after the counter
                print(f"WARNING: checking the counter failed ({type(error).__name__}). Trying again.")

    def check(self, now: float):
        if self.last_check is not None and now - self.last_check > 10 * CHECK_SECONDS:
            self.trouble = None  # the laptop slept, so old times mean nothing
        self.last_check = now
        counter, survey = self.counter, self.store.active_survey()
        if counter.running():
            self.due = None
            wrong, patience = self._wrong(survey)
            if wrong is None:
                self.told_limit = False  # it works again
            if wrong != self.trouble:
                self.trouble, self.since = wrong, now
            if wrong and now - self.since >= patience:
                self.trouble = None
                if survey and not counter.stopping:
                    if self.limit.reached(now):
                        return self._say_limit(survey)
                    self._note(survey, wrong)
                    self.limit.add(now)
                    counter.kill()
                    self._revive(survey)
                else:
                    counter.kill()
            return
        self.trouble = self.frames = None
        if not survey:  # stopped on purpose
            self.due = None
            counter.next_try = None
            return
        if self.due is None:
            wait = self.limit.delay(now)
            self.due = now + wait
            counter.next_try = time.time() + wait
            if self.limit.reached(now):
                self._say_limit(survey)
        elif now >= self.due:
            self._note(survey, counter.reason())
            self.limit.add(now)
            self.due = None
            self._revive(survey)

    def _wrong(self, survey) -> tuple[str | None, float]:
        """(what is wrong or None, seconds to wait before acting)."""
        if self.counter.stopping or not survey:
            return "The counter did not close", STOP_SECONDS
        report, age = self.store.status()
        if "camera" not in report:
            return "The counter did not get ready", START_SECONDS
        frames, self.frames = self.frames, report.get("frames")
        if age > 3 * CHECK_SECONDS + 4:
            return "The counter stopped responding", QUIET_SECONDS
        # A camera that is off, or refuses the password, is not helped by a restart.
        if report["camera"] == "no picture":
            return "The camera picture froze", NO_PICTURE_SECONDS
        if report["camera"] == "connected" and frames == self.frames is not None:
            return "The counter stopped processing pictures", QUIET_SECONDS
        if report.get("gpu_missing") and not self.tried_gpu and self.health \
                and self.health.latest.get("gpu_temperature") is not None:
            self.tried_gpu = True  # once only, because the cause may be the installation
            return "The graphics card was not ready", 0
        return None, 0

    def _revive(self, survey):
        self.counter.next_try = None
        try:
            self.counter.revive(survey["id"])
        except ValueError as error:
            self.counter.problem = str(error)

    def _note(self, survey, reason: str):
        print(f"{reason}. Starting the counter again.")
        self.store.add_event("restart", f"{reason}. Starting the counter again.", survey["id"])

    def _say_limit(self, survey):
        if not self.told_limit:
            self.told_limit = True
            text = f"The counter was started again {self.limit.most} times within {PERIOD / 60:.0f} minutes, so the next try is later."
            print(f"WARNING: {text}")
            self.store.add_event("limit", text, survey["id"])
