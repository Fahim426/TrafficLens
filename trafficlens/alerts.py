"""Tells Healthchecks.io once a minute that counting is going on.

The laptop cannot report its own power or internet failure. So it only says "still
counting", and the service sends the email when these signals stop, and again when they
come back. A signal is an empty web request: no pictures, counts, names or camera details.
It is off until the user puts a private link in .env.
"""

import re
import threading
import time
import urllib.request
from pathlib import Path

from .clock import stamp
from .live import read_settings

EVERY = 60  # the service allows 5 a minute
LINK = re.compile(r"https://hc-ping\.com/[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")
BAD_LINK = ("ALERT_URL in .env is not right. Copy the ping link from Healthchecks.io again. "
            "It looks like https://hc-ping.com/ and then a long code.")
UNKNOWN_LINK = "Healthchecks.io does not know the link in ALERT_URL. Copy it from the website again."
NOT_SENT = "The alert signal could not be sent. Check the laptop's internet."


def alert_link(env: Path) -> str | None:
    """The private link, or None if alerts are not set up. Raises ValueError without showing the link."""
    link = (read_settings(env) if env.exists() else {}).get("ALERT_URL", "").rstrip("/")
    if link and not LINK.fullmatch(link):
        raise ValueError(BAD_LINK)
    return link or None


def _get(link: str) -> str:
    with urllib.request.urlopen(link, timeout=10) as answer:
        return answer.read(200).decode("utf-8", "replace")


def send(link: str, get=_get):
    """Raises ValueError with a readable message, which never contains the link."""
    try:
        answer = get(link)
    except (OSError, ValueError):
        raise ValueError(NOT_SENT) from None
    if "not found" in answer:  # it still answers "200 OK" then
        raise ValueError(UNKNOWN_LINK)


class Alerts:
    def __init__(self, store, counter, env: Path, send=send):
        self.store, self.counter, self.env, self.send = store, counter, env, send
        self.problem, self.last, self.on = "", None, False
        self.frames = None

    def start(self, stopping: threading.Event):
        """On its own thread, so a slow internet connection holds nothing up."""
        def work():
            while not stopping.wait(EVERY):
                try:
                    self.check()
                except Exception as error:
                    print(f"WARNING: the alert signal failed ({type(error).__name__}). Trying again.")

        self.look_at_link()
        threading.Thread(target=work, daemon=True, name="alerts").start()

    def look_at_link(self) -> str | None:
        try:
            link = alert_link(self.env)  # read every time, so a change needs no restart
        except ValueError as error:
            self.on = True
            self._say(str(error))
            return None
        self.on = link is not None
        if link is None:
            self.problem = ""
        return link

    def check(self):
        link = self.look_at_link()
        if not link or not self.really_counting():
            return
        try:
            self.send(link)
        except ValueError as error:
            return self._say(str(error))
        self.problem, self.last = "", time.time()

    def really_counting(self) -> bool:
        """The camera is connected, and pictures were counted since the last look."""
        before, self.frames = self.frames, self.store.status()[0].get("frames")
        return self.counter.status()["state"] == "counting" and self.frames is not None and self.frames != before

    def _say(self, problem: str):
        if problem != self.problem:
            print(f"WARNING: {problem}")
        self.problem = problem

    def report(self) -> dict:
        return {"on": self.on, "last": self.last and stamp(self.last, "%H:%M")}

    def warnings(self) -> list[str]:
        return [self.problem] if self.problem else []


def test_alert(env: Path, send=send) -> str:
    """Report a failure on purpose, so the email arrives at once. Raises ValueError."""
    link = alert_link(env)
    if link is None:
        raise ValueError("Alerts are not set up. Put your ping link after ALERT_URL= in .env first.")
    send(link + "/fail")
    return ("Sent a test failure. The email should arrive within a few minutes. Look in the spam folder too.\n"
            "The next email, saying it is up again, comes when counting is running.")


test_alert.__test__ = False  # not one of the automated tests
