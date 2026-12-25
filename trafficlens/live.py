"""Read a live RTSP camera on its own thread and keep only the newest frame."""

import socket
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote, urlsplit, urlunsplit

import cv2

OPEN_TIMEOUT_MS = 20000  # some cameras send a full picture only every 10 seconds or so
READ_TIMEOUT_MS = 5000  # OpenCV gives up on a frozen stream after about three times this
STALL_SECONDS = 4.0  # no new frame for this long is shown as a problem
FIRST_DELAY = 1.0
MAX_DELAY = 30.0  # between tries while the camera cannot be reached
MAX_REFUSED_DELAY = 300.0  # many cameras lock the account after repeated wrong passwords
STEADY_SECONDS = 10.0  # a connection this long resets the delay


@dataclass
class CameraSettings:
    url: str = field(repr=False)  # includes the password, so it is never printed
    host: str
    port: int


def read_settings(path: Path) -> dict[str, str]:
    """The names and values in .env."""
    values = {}
    for text in path.read_text(encoding="utf-8-sig").splitlines():
        name, found, value = text.partition("=")
        if found and not name.strip().startswith("#"):
            value = value.strip()
            if len(value) > 1 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            values[name.strip()] = value
    return values


def load_camera(path: Path) -> CameraSettings:
    """Read the camera address from .env. Raises ValueError without revealing secrets."""
    if not path.exists():
        raise ValueError("No camera is set up yet. Copy .env.example to .env and fill it in.")
    values = read_settings(path)
    address = values.get("CAMERA_URL", "")
    help_text = "CAMERA_URL in .env must look like rtsp://192.168.1.50:554/path"
    try:
        parts = urlsplit(address)
        host, port = parts.hostname, parts.port or 554
    except ValueError:
        raise ValueError(help_text) from None
    if parts.scheme not in ("rtsp", "rtsps") or not host or "your/camera/path" in address:
        raise ValueError(help_text)
    if "@" in parts.netloc:
        raise ValueError("Move the user name and password out of CAMERA_URL in .env and into "
                         "CAMERA_USER and CAMERA_PASSWORD.")
    login = ""
    if values.get("CAMERA_USER"):
        login = f"{quote(values['CAMERA_USER'], safe='')}:{quote(values.get('CAMERA_PASSWORD', ''), safe='')}@"
    return CameraSettings(urlunsplit(parts._replace(netloc=login + parts.netloc)), host, port)


def _open(url: str):
    return cv2.VideoCapture(url, cv2.CAP_FFMPEG, [
        cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, OPEN_TIMEOUT_MS, cv2.CAP_PROP_READ_TIMEOUT_MSEC, READ_TIMEOUT_MS])


def _reachable(settings: CameraSettings) -> bool:
    try:
        socket.create_connection((settings.host, settings.port), timeout=3).close()
        return True
    except OSError:
        return False


class LiveCamera:
    """Connects, reads and reconnects in the background.

    Only the newest frame is kept, so slow processing never builds up a delay.
    """

    def __init__(self, settings: CameraSettings, opener=_open, reachable=_reachable, log=print):
        self.settings, self.opener, self.reachable, self.log = settings, opener, reachable, log
        self.news = threading.Condition()
        self.frame = None
        self.number = 0  # of frames received
        self.arrived = 0.0  # time.perf_counter() when the newest frame came in
        self.state = "connecting"
        self.stopping = threading.Event()
        self.times = deque(maxlen=120)
        self.thread = threading.Thread(target=self._run, daemon=True, name="camera")

    def start(self):
        self.thread.start()
        return self

    def stop(self):
        self.stopping.set()
        self.thread.join(timeout=12)

    def wait_newer(self, number: int, timeout: float):
        """Return (frame, number, arrival time) newer than `number`, or None."""
        with self.news:
            if not self.news.wait_for(lambda: self.number > number, timeout):
                return None
            return self.frame, self.number, self.arrived

    def last_frame_age(self) -> float | None:
        return time.perf_counter() - self.arrived if self.number else None

    def incoming_fps(self) -> float:
        now = time.perf_counter()
        with self.news:
            recent = [t for t in self.times if now - t <= 3]
        return (len(recent) - 1) / (recent[-1] - recent[0]) if len(recent) > 2 else 0.0

    def status(self) -> str:
        """"connected", "connecting", "no picture", "cannot reach camera" or "camera refused"."""
        age = self.last_frame_age()
        if self.state == "connected" and age is not None and age > STALL_SECONDS:
            return "no picture"
        return self.state

    def _run(self):
        delay = FIRST_DELAY
        while not self.stopping.is_set():
            if not self.reachable(self.settings):
                self._problem("cannot reach camera",
                              "Check that it is on and on the same network, and check the address in .env.")
                delay = min(delay, MAX_DELAY)
            else:
                steady = self._read()
                if steady is None:
                    self._problem("camera refused",
                                  "Check CAMERA_USER, CAMERA_PASSWORD and the end of CAMERA_URL in .env. "
                                  "Tries are slowed down so the camera does not lock your account.")
                    delay = max(delay, 5.0)
                elif steady >= STEADY_SECONDS:
                    delay = FIRST_DELAY
            if self.stopping.wait(delay):
                return
            limit = MAX_REFUSED_DELAY if self.state == "camera refused" else MAX_DELAY
            delay = min(delay * 2, limit)

    def _problem(self, state: str, advice: str):
        if self.state != state:
            self.log(f"Camera: {state}. {advice}")
        self.state = state

    def _read(self) -> float | None:
        """Read until the connection fails. Returns its length in seconds, or None if refused."""
        capture = self.opener(self.settings.url)
        started = time.perf_counter()
        frames = 0
        try:
            if not capture.isOpened():
                return None
            while not self.stopping.is_set():
                ok, frame = capture.read()
                if not ok:
                    break
                frames += 1
                with self.news:
                    self.frame, self.arrived = frame, time.perf_counter()
                    self.number += 1
                    self.times.append(self.arrived)
                    self.news.notify_all()
                if self.state != "connected":
                    self.state = "connected"
                    self.log(f"Camera: connected ({frame.shape[1]}x{frame.shape[0]}).")
        finally:
            capture.release()
        if not self.stopping.is_set():
            self.state = "connecting"
            self.log("Camera: connection lost. Reconnecting.")
        return time.perf_counter() - started if frames else 0.0
