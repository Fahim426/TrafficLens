"""A short live picture for someone who asks for it. Nothing is written to disk.

The counter only makes these small pictures while the dashboard keeps asking, and
the dashboard only asks while a permitted person has the preview open. Each preview
ends after 60 seconds, whatever the browser does.
"""

import os
import secrets
import threading
import time
from dataclasses import dataclass
from multiprocessing import AuthenticationError
from multiprocessing.connection import Client, Listener

SECONDS = 60  # one preview
IDLE_SECONDS = 5  # the page was closed or lost its connection
LEASE_SECONDS = 3  # the counter stops this soon after the last request
PAUSE = 0.2  # about 5 pictures per second
WIDTH = 640
WAIT_SECONDS = 2
ADDRESS, KEY = "TRAFFICLENS_PREVIEW", "TRAFFICLENS_PREVIEW_KEY"


class PreviewEnded(Exception):
    pass


@dataclass
class _Session:
    who: int
    name: str
    started: float
    used: float


class PreviewHub:
    """The dashboard's side: decides who sees pictures, and for how long."""

    def __init__(self):
        self.listener = None
        self.link = None
        self.news = threading.Condition()
        self.picture: bytes | None = None
        self.number = 0
        self.sessions: dict[str, _Session] = {}
        self.asked = 0.0

    def environment(self) -> dict:
        """Settings that let the counter connect privately to this program."""
        if self.listener is None:
            self.key = secrets.token_bytes(32)
            self.listener = Listener(authkey=self.key)
            threading.Thread(target=self._accept, daemon=True, name="preview").start()
        return {ADDRESS: self.listener.address, KEY: self.key.hex()}

    def _accept(self):
        while True:
            try:
                link = self.listener.accept()
            except (OSError, EOFError, AuthenticationError):
                time.sleep(0.2)
                continue
            self.link = link
            threading.Thread(target=self._receive, args=(link,), daemon=True, name="pictures").start()

    def _receive(self, link):
        try:
            while True:
                picture = link.recv_bytes(4_000_000)
                with self.news:
                    self._tidy()
                    if self.sessions:  # otherwise nobody is watching any more
                        self.picture = picture
                        self.number += 1
                        self.news.notify_all()
        except (OSError, EOFError):
            if self.link is link:
                self.link = None

    def _tidy(self):
        now = time.monotonic()
        self.sessions = {t: s for t, s in self.sessions.items()
                         if now - s.started < SECONDS and now - s.used < IDLE_SECONDS}
        if not self.sessions:
            self.picture = None  # keep no picture when nobody is watching

    def _tell(self, word: bytes):
        link = self.link
        try:
            if link:
                link.send_bytes(word)
        except (OSError, ValueError):
            pass

    def start(self, who: int, name: str) -> tuple[str, int]:
        """Returns a ticket, and the number of the last picture before this preview."""
        if self.link is None:
            raise ValueError("There is no live picture now. It works while a count started from this page is running.")
        now, ticket = time.monotonic(), secrets.token_urlsafe(16)
        with self.news:
            self.sessions = {t: s for t, s in self.sessions.items() if s.who != who}
            self.sessions[ticket] = _Session(who, name, now, now)
            return ticket, self.number

    def frame(self, ticket: str, who: int, after: int):
        """Wait for a newer picture. Returns (number, picture or None, seconds left)."""
        def mine():
            self._tidy()
            session = self.sessions.get(ticket)
            if session is None or session.who != who:
                raise PreviewEnded("The live picture has stopped.")
            return session

        with self.news:
            session = mine()
            session.used = now = time.monotonic()
            ask = now - self.asked >= 1
            if ask:
                self.asked = now
        if ask:
            self._tell(b"watch")
        with self.news:
            self.news.wait_for(lambda: self.number > after, min(WAIT_SECONDS, SECONDS - (now - session.started)))
            session = mine()
            left = SECONDS - (time.monotonic() - session.started)
            return self.number, self.picture if self.number > after else None, left

    def stop(self, ticket: str, who: int):
        with self.news:
            session = self.sessions.get(ticket)
            if session and session.who == who:
                del self.sessions[ticket]
            self._tidy()
            nobody = not self.sessions
        if nobody:
            self._tell(b"stop")
            self.asked = 0.0

    def watching(self) -> list[str]:
        with self.news:
            self._tidy()
            return [s.name for s in self.sessions.values()]


def share_pictures(take_picture):
    """The counter's side. `take_picture` gives a small JPEG, or None if there is nothing new."""
    address, key = os.environ.pop(ADDRESS, None), os.environ.pop(KEY, "")
    if address:
        threading.Thread(target=_share, args=(take_picture, address, bytes.fromhex(key)), daemon=True,
                         name="preview").start()


def _share(take_picture, address, key):
    until = 0.0
    try:
        link = Client(address, authkey=key)
        while True:
            wanted = time.monotonic() < until
            if link.poll(PAUSE if wanted else None):  # sleeps until someone asks
                until = time.monotonic() + LEASE_SECONDS if link.recv_bytes(100) == b"watch" else 0.0
            elif wanted:
                picture = take_picture()
                if picture:
                    link.send_bytes(picture)
    except (OSError, EOFError, AuthenticationError):
        pass  # the dashboard closed, or it cannot be reached. Counting is not affected.
