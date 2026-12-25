"""TrafficLens: count road users crossing a line, from a local video or a live camera."""

import argparse
import os
import sys
import threading
import time
from collections import deque
from dataclasses import replace
from pathlib import Path

from trafficlens.display import COLORS, WHITE, draw, text_box  # first, because it quietens OpenCV

import cv2
import numpy as np

from trafficlens.alerts import test_alert
from trafficlens.clock import stamp
from trafficlens.editor import edit_scene
from trafficlens.live import LiveCamera, load_camera
from trafficlens.preview import WIDTH as PREVIEW_WIDTH, share_pictures
from trafficlens.recording import KEEP_DAYS, MAX_MINUTES, CheckClip, delete_old_clips
from trafficlens.results import VEHICLE_CLASSES, Totals
from trafficlens.scene import ROAD_NAMES, load_scene, save_scene
from trafficlens.session import WARNINGS, Counting, video_clock, wall_clock
from trafficlens.store import CountingLock, RunWriter, Store, restore
from trafficlens.tracking import MODEL_NAMES, ROOT, RoadTracker, choose_device

WINDOW = "TrafficLens"
ENV_FILE = ROOT / ".env"
DATABASE = ROOT / "data" / "trafficlens.db"
BACKUPS = ROOT / "backups"
STORE_SECONDS = 2  # how often live results are saved to the database
SAVE_SECONDS = 60
CLOSE_SECONDS = 40  # a program that was asked to close and has not is ended after this
LOW_FPS = 14  # tests on a real road clip: 15 FPS missed 1 vehicle in 11, 10 FPS missed 4
DRAW_SECONDS = 1 / 12  # the live window is redrawn less often, to leave time for counting


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--video", type=Path, help="path to a local video file")
    source.add_argument("--live", action="store_true", help="use the RTSP camera set in .env")
    source.add_argument("--dashboard", action="store_true",
                        help="open the dashboard, which starts and stops the camera counting")
    source.add_argument("--backup", action="store_true", help="save a copy of all results, then exit")
    source.add_argument("--restore", type=Path, metavar="FILE",
                        help="go back to a saved copy of the results, then exit")
    source.add_argument("--test-alert", action="store_true", help="send a test alert email, then exit")
    parser.add_argument("--survey", type=int, help=argparse.SUPPRESS)  # used by the dashboard
    parser.add_argument("--watched", action="store_true", help=argparse.SUPPRESS)  # used by watchdog.py
    parser.add_argument("--no-browser", action="store_true",
                        help="with --dashboard, do not open the web browser")
    parser.add_argument("--setup", action="store_true", help="draw the counting line, then exit")
    parser.add_argument("--scene", type=Path,
                        help="where the counting setup is saved "
                             "(default: scenes/road.json for videos, scenes/live.json for the camera)")
    parser.add_argument("--record-minutes", type=float, default=0, metavar="N",
                        help=f"with --live, also save a clip of up to {MAX_MINUTES} minutes for a hand "
                             f"count. It is deleted after {KEEP_DAYS} days.")
    parser.add_argument("--output", type=Path, default=ROOT / "outputs",
                        help="folder for the CSV files (default: outputs)")
    parser.add_argument("--database", type=Path,
                        help="file for the dashboard's results (default: data/trafficlens.db)")
    parser.add_argument("--model", choices=MODEL_NAMES, default=MODEL_NAMES[0],
                        help="yolo11s is more accurate, yolo11n is faster (default: %(default)s)")
    parser.add_argument("--detail", choices=("auto", "high", "normal"), default="auto",
                        help="high separates vehicles that are close together, normal is faster "
                             "(auto: high on an NVIDIA GPU, normal on CPU)")
    parser.add_argument("--device", choices=("auto", "cpu"), default="auto",
                        help="auto uses the NVIDIA GPU when it works (default: %(default)s)")
    parser.add_argument("--no-window", action="store_true",
                        help="process without showing the video")
    args = parser.parse_args(argv)
    if args.dashboard and (args.setup or args.record_minutes):
        args.dashboard, args.live = False, True  # start.bat --setup and --record-minutes
    if args.record_minutes and not args.live:
        parser.error("--record-minutes only works with --live")
    if not 0 <= args.record_minutes <= MAX_MINUTES:
        parser.error(f"--record-minutes must be between 0 and {MAX_MINUTES}")
    if args.scene is None:
        args.scene = ROOT / "scenes" / ("road.json" if args.video else "live.json")
    return args


def open_video(path: Path):
    """Return (capture, first_frame). Raises ValueError with a readable message."""
    if not path.is_file():
        raise ValueError(f"Video not found: {path.resolve()}")
    capture = cv2.VideoCapture(str(path))
    ok, frame = capture.read()
    if not ok:
        capture.release()
        raise ValueError(f"This file could not be read as a video: {path.resolve()}")
    return capture, frame


def open_window(frame):
    """Open a resizable window that fits a laptop screen."""
    height, width = frame.shape[:2]
    scale = min(1.0, 1280 / width, 720 / height)
    cv2.namedWindow(WINDOW, cv2.WINDOW_NORMAL | cv2.WINDOW_KEEPRATIO)
    cv2.resizeWindow(WINDOW, int(width * scale), int(height * scale))


def quit_requested(wait_ms: int, can_pause=True) -> bool:
    """True after Q is pressed or the window is closed. Space pauses until pressed again.

    A wait of 0 checks the keyboard without waiting.
    """
    key = (cv2.waitKey(wait_ms) if wait_ms else cv2.pollKey()) & 0xFF
    while can_pause and key == ord(" "):
        paused = 0xFF
        while paused == 0xFF:
            if cv2.getWindowProperty(WINDOW, cv2.WND_PROP_VISIBLE) < 1:
                return True
            paused = cv2.waitKey(50) & 0xFF
        key = 0xFF if paused == ord(" ") else paused
    return key in (ord("q"), ord("Q")) or cv2.getWindowProperty(WINDOW, cv2.WND_PROP_VISIBLE) < 1


def play(capture, frame, tracker, device: str, show: bool, counting: Counting | None = None):
    """Process every frame in order. Returns (frames, average FPS, finished)."""
    video_fps = capture.get(cv2.CAP_PROP_FPS)
    frame_time = 1 / video_fps if 1 <= video_fps <= 240 else 1 / 30
    frames, busy, fps, finished = 0, 0.0, 0.0, True
    seconds = capture.get(cv2.CAP_PROP_POS_MSEC) / 1000  # of the frame just read
    ok = True
    try:
        while ok:
            started = time.perf_counter()
            tracks = tracker.update(frame)
            elapsed = time.perf_counter() - started
            frames += 1
            if frames > 1:  # the first frame includes one-off model warm-up
                busy += elapsed
                fps = 1 / elapsed if frames == 2 else 0.9 * fps + 0.1 / elapsed
            if counting:
                counting.update(frame, tracks, seconds)
            if show:
                if counting:
                    counting.draw_lines(frame, seconds)
                    draw(frame, tracks, fps, device, counting.counter.counted_ids,
                         [f"Video time {video_clock(seconds)}", *counting.summary()],
                         WARNINGS[counting.view_status])
                else:
                    draw(frame, tracks, fps, device)
                cv2.imshow(WINDOW, frame)
                # Wait so that fast computers do not play the clip too quickly.
                spare = frame_time - (time.perf_counter() - started)
                if quit_requested(max(1, int(spare * 1000))):
                    finished = False
                    break
            ok, frame = capture.read()
            if ok:
                stamp = capture.get(cv2.CAP_PROP_POS_MSEC) / 1000
                # A file without usable timestamps falls back to its frame rate.
                seconds = stamp if stamp > seconds else seconds + frame_time
    except KeyboardInterrupt:
        finished = False  # Ctrl+C: keep what was counted
    return frames, (frames - 1) / busy if busy else 0.0, finished


class LiveView:
    """Counts a live camera until the user stops it.

    Counting runs on its own thread. The window belongs to the main thread, so
    dragging it or a slow redraw cannot make the counter miss vehicles.
    """

    def __init__(self, args, camera, tracker, device: str, scene, writer=None, stopping=None):
        self.args, self.camera, self.tracker, self.device, self.scene = args, camera, tracker, device, scene
        self.show = not args.no_window
        self.window_open = False
        # Clock time that can never jump backwards, even if Windows corrects its clock.
        self.offset = time.time() - time.perf_counter()
        self.started = self.now()
        self.name = stamp(self.started, "live_%Y-%m-%d_%H%M%S")
        if writer:
            writer.started = self.started
        self.writer = writer  # saves to the database
        self.next_store = 0.0
        self.counting = self.size = self.picture = None
        self.fps = 0.0
        self.previewed = None  # time of the last preview picture
        self.frames = 0  # counted so far. watched by care.py, which acts if this stands still
        self.processed = deque(maxlen=300)  # when recent frames were counted
        self.tracks, self.seconds = [], self.started
        self.lock = threading.Lock()  # guards the results while the window reads them
        self.stopping = stopping or threading.Event()
        self.failure = None
        self.slow_since = None
        self.warned_slow = False
        self.clip = self.clip_totals = None
        self.clip_wanted = threading.Event()  # the dashboard asks for a check clip
        self.clip_problem = ""
        self.told_moved = False
        self.next_save = self.started + SAVE_SECONDS

    def now(self) -> float:
        return self.offset + time.perf_counter()

    def run(self):
        worker = threading.Thread(target=self._count, name="counting")
        worker.start()
        ended = "closed"
        try:
            while not self.stopping.wait(DRAW_SECONDS):
                if self.show and self.draw():
                    ended = "stopped"
                    break
                if time.perf_counter() >= self.next_store:
                    self.store()
                    self.next_store = time.perf_counter() + STORE_SECONDS
        except KeyboardInterrupt:
            pass
        self.stopping.set()
        worker.join()
        failed = self.failure and not isinstance(self.failure, KeyboardInterrupt)
        if self.counting:
            self.counting.totals.finish(self.now())
        self.store("failed" if failed else ended)
        if failed:
            if self.counting:
                self.finish()  # keep what was counted before the problem
            raise self.failure
        print("\nStopping.")
        self.finish()

    def store(self, ended=None):
        """Save new results to the database. Counting carries on during the writing."""
        if not self.writer or not (self.counting or self.writer.survey_id):
            return
        now = self.now()
        with self.lock:
            totals = self.counting and self.counting.totals
            changes = totals.take_changes() if totals else ({}, {}, [])
            last_frame = totals.last_time if totals else self.started
            status = self.report_status(now, ended)
            moved = self.counting and self.counting.view_status == "moved"
        if moved and not self.told_moved and self.args.survey is not None:
            self.told_moved = True
            self.writer.store.add_event("moved", "The camera view moved. Counts may be wrong until the line is drawn again.",
                                        self.args.survey)
        for _ in range(3 if ended else 1):
            if self.writer.save(changes, last_frame, max(now, last_frame), status, ended):
                return
        if totals:
            totals.put_back(changes)

    def report_status(self, now: float, ended) -> dict:
        """For the dashboard. Never contains the camera address."""
        warnings, connected = [], self.camera.status() == "connected"
        if self.counting and WARNINGS[self.counting.view_status]:
            warnings.append(WARNINGS[self.counting.view_status].removeprefix("WARNING: ").capitalize())
        if connected and self.too_slow():
            warnings.append(f"Only {self.counting_fps():.0f} frames per second are being counted. "
                            "Fast vehicles can be missed.")
        if self.counting and self.scene.vehicle_line.is_far():
            warnings.append("The main road line is too far from the camera, so vehicles will be missed.")
        if self.clip:
            warnings.append(f"A check clip is being recorded until {stamp(self.clip.ends, '%H:%M')}.")
        if self.clip_problem:
            warnings.append(self.clip_problem)
        return {"camera": self.camera.status(), "frames": self.frames, "recording": self.clip is not None,
                "gpu_missing": self.device == "cpu" and self.args.device == "auto", "incoming_fps": round(self.camera.incoming_fps(), 1),
                "counting_fps": round(self.counting_fps(), 1) if connected else 0.0, "warnings": warnings, "ended": ended,
                "last_frame": stamp(self.seconds) if self.counting else None}

    def _count(self):
        number = 0
        try:
            while not self.stopping.is_set():
                news = self.camera.wait_newer(number, timeout=0.25)
                if news:
                    frame, number, arrived = news
                    self.process(frame, self.offset + arrived)
                self.housekeeping()
        except BaseException as error:  # shown by run(), on the main thread
            self.failure = error
        finally:
            self.stopping.set()

    def process(self, frame, seconds: float):
        if self.counting is None:
            height, width = frame.shape[:2]
            check_shape(self.scene, width, height)
            self.size = (width, height)
            # Time since the start counts as a gap if the camera was slow to connect.
            self.counting = Counting(self.scene, width, height, live=True, start=self.started)
            if self.args.record_minutes:
                self.start_clip(seconds)
        if (frame.shape[1], frame.shape[0]) != self.size:
            frame = cv2.resize(frame, self.size)  # the camera changed quality
        started = time.perf_counter()
        tracks = self.tracker.update(frame)
        speed = 1 / (time.perf_counter() - started)
        self.fps = 0.9 * self.fps + 0.1 * speed if self.fps else speed
        with self.lock:
            crossings = self.counting.update(frame, tracks, seconds)
            self.processed.append(seconds)
            self.frames += 1
            self.check_speed(seconds)
            self.picture, self.tracks, self.seconds = frame, tracks, seconds
        if self.args.survey is None:
            self.record(frame, seconds, crossings)
            return
        try:
            if self.clip_wanted.is_set():
                self.clip_wanted.clear()
                if not self.clip:
                    self.clip_problem = ""
                    self.start_clip(seconds)
            self.record(frame, seconds, crossings)
        except (ValueError, OSError, cv2.error) as error:  # a clip must never stop a survey
            self.clip = None
            self.clip_problem = str(error) if type(error) is ValueError else "The check clip could not be saved."
            print(f"WARNING: {self.clip_problem}")

    def record(self, frame, seconds: float, crossings):
        """Add this frame and its crossings to the check clip, if there is one."""
        if self.clip:
            if seconds < self.clip.ends:
                self.clip.add(frame, seconds)
                self.clip_totals.see_frame(seconds)
                for crossing in crossings:
                    if crossing.time >= self.clip.started:
                        self.clip_totals.add(crossing)
                for crossing in self.counting.counter.corrections:
                    if crossing.time >= self.clip.started:
                        self.clip_totals.take_back(crossing)
            else:
                self.finish_clip()

    def counting_fps(self) -> float:
        """Frames really counted per second, over the last 5 seconds."""
        recent = [t for t in self.processed if self.processed[-1] - t <= 5]
        return (len(recent) - 1) / (recent[-1] - recent[0]) if len(recent) > 2 else 0.0

    def check_speed(self, seconds: float):
        """Notice when counting has been too slow for 5 seconds."""
        if self.counting_fps() >= LOW_FPS:
            self.slow_since = None
        elif self.slow_since is None:
            self.slow_since = seconds
        if self.too_slow() and not self.warned_slow:
            self.warned_slow = True
            print(f"WARNING: only {self.counting_fps():.0f} frames per second are being counted, so fast "
                  f"vehicles can be missed. The camera sends {self.camera.incoming_fps():.0f}. Raise the camera's "
                  "frame rate, close other programs, or try --detail normal.")

    def too_slow(self) -> bool:
        return self.slow_since is not None and self.processed[-1] - self.slow_since > 5

    def start_clip(self, seconds: float):
        minutes = self.args.record_minutes or MAX_MINUTES
        self.clip = CheckClip(self.args.recordings, minutes, seconds)
        self.clip_totals = Totals(self.scene, live=True, start=seconds)
        print(f"\n*** RECORDING VIDEO for {minutes:g} minutes to {self.clip.path}\n"
              f"*** It stays on this computer and is deleted after {KEEP_DAYS} days, "
              "the next time TrafficLens runs.\n")

    def finish_clip(self):
        clip, self.clip = self.clip, None
        path = clip.close()
        if path:
            print(f"Recording finished: {path}")
            for saved in self.clip_totals.export(self.args.recordings, clip.stem):
                print(f"Counts for the same time: {saved}")
            if self.writer and self.writer.survey_id is not None:
                self.writer.store.add_check(self.writer.survey_id, clip.stem, clip.started,
                                            min(self.clip_totals.last_time, clip.ends), clip_counts(self.clip_totals))

    def housekeeping(self):
        """Save often, so a crash or power cut loses a minute at most."""
        if self.now() >= self.next_save:
            self.next_save = self.now() + SAVE_SECONDS
            delete_old_clips(self.args.recordings)
            if self.counting and self.args.survey is None:  # surveys are exported from the dashboard
                self.counting.totals.export(self.args.output, self.name, final=False)

    def small_picture(self, width: int, height: int):
        """The newest picture with its lines, made smaller, and the boxes at that size."""
        with self.lock:
            picture, tracks, seconds = self.picture, self.tracks, self.seconds
        scale = min(1.0, width / picture.shape[1], height / picture.shape[0])
        frame = cv2.resize(picture, (int(picture.shape[1] * scale), int(picture.shape[0] * scale)))
        self.counting.draw_lines(frame, seconds)
        return frame, [replace(t, box=tuple(int(v * scale) for v in t.box)) for t in tracks], seconds

    def preview_picture(self) -> bytes | None:
        """A small JPEG for the dashboard's live preview, or None if there is nothing new."""
        if self.picture is None or self.seconds == self.previewed or self.camera.status() != "connected":
            return None
        frame, tracks, seconds = self.small_picture(PREVIEW_WIDTH, PREVIEW_WIDTH)
        self.previewed = seconds
        for track in tracks:
            cv2.rectangle(frame, track.box[:2], track.box[2:], COLORS[track.class_name], 1)
        text_box(frame, stamp(seconds), 0, frame.shape[0], WHITE, 0.5)
        ok, data = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 60])
        return data.tobytes() if ok else None

    def draw(self) -> bool:
        """Show the newest picture. Returns True if the user wants to stop."""
        if self.picture is None:
            return False  # not connected yet, so there is no window: Ctrl+C stops
        status = self.camera.status()
        with self.lock:
            speed, slow = self.counting_fps(), self.too_slow()
            totals, counted = self.counting.summary(), set(self.counting.counter.counted_ids)
        if not self.window_open:
            self.window_open = True
            open_window(self.picture)
        # A smaller picture and pollKey (which does not wait) keep this quick.
        frame, tracks, _ = self.small_picture(1280, 720)
        warning = WARNINGS[self.counting.view_status]
        if slow:
            warning = f"TOO SLOW: {speed:.0f} frames per second. Fast vehicles can be missed."
        if status != "connected":
            warning = f"NOT COUNTING: {status}. Trying again automatically."
        panel = [wall_clock(self.now()),
                 f"Camera: {status} | incoming {self.camera.incoming_fps():.1f} FPS | "
                 f"counting {speed:.1f} FPS | last frame {self.camera.last_frame_age():.1f} s ago", *totals]
        clip = self.clip
        if clip:
            panel.insert(0, f"RECORDING VIDEO, {max(0, clip.ends - self.now()):.0f} s left")
        draw(frame, tracks if status == "connected" else [], self.fps, self.device, counted,
             panel, warning, keys="Q quits")
        cv2.imshow(WINDOW, frame)
        return quit_requested(0, can_pause=False)

    def finish(self):
        if self.counting is None:
            print("No picture was received, so nothing was counted.")
            if self.args.survey is not None:
                return
            totals = Totals(self.scene, live=True, start=self.started)
            totals.finish(self.now())
            totals.export(self.args.output, self.name)
            return
        if self.clip:
            self.finish_clip()
        self.counting.totals.finish(self.now())
        self.counting.report(None if self.args.survey is not None else self.args.output, self.name)


def clip_counts(totals: Totals) -> dict:
    """What the app counted during a check clip, for the accuracy worksheet."""
    lines = [("vehicle", i, ROAD_NAMES[i], line) for i, line in enumerate(totals.scene.road_lines)]
    lines += [("pedestrian", i, walk.name, walk.line) for i, walk in enumerate(totals.scene.walk_lines)]
    return {"lines": [{"kind": kind, "name": name, "directions": [
                {"name": way, "count": totals.total(kind, direction, place=place)} for direction, way in enumerate(line.directions)]}
                for kind, place, name, line in lines],
            "classes": {c: totals.total("vehicle", class_name=c, place=0) for c in VEHICLE_CLASSES}}


def check_shape(scene, width: int, height: int):
    if abs(width / height / scene.aspect - 1) > 0.02:
        raise ValueError("This picture has a different shape from the one the counting line was "
                         "drawn on. Draw it again with --setup.")


def run_command(args, extra="") -> str:
    source = ".\\start.bat" if args.live else f'.\\run.bat --video "{args.video}"'
    return source + extra


def set_up(args, frame, later_frame) -> int:
    """Draw and save the counting line."""
    scene = edit_scene(frame, later_frame)
    if scene is None:
        print("Setup cancelled. Nothing was saved.")
        return 1
    save_scene(scene, args.scene)
    print(f"Saved the counting setup to {args.scene}\nNow run: {run_command(args)}")
    return 0


def stop_with_parent(limit: float, clip_wanted: threading.Event | None = None) -> threading.Event:
    """Set when the program that started this one asks for a stop, or disappears: both close our input.

    If this program is stuck and cannot finish within `limit` seconds, it is ended, so
    that a new one can take over the camera. The letter r asks for a check clip.
    """
    event = threading.Event()

    def wait():
        try:
            while word := os.read(0, 1):
                if word == b"r" and clip_wanted:
                    clip_wanted.set()
        except OSError:
            pass
        event.set()
        time.sleep(limit)
        os._exit(3)

    threading.Thread(target=wait, daemon=True, name="parent").start()
    return event


def lock_camera(args, stopping) -> CountingLock:
    """For a survey, first wait for an earlier counter that is still saving."""
    tries = CLOSE_SECONDS + 10 if stopping else 0
    while True:
        try:
            return CountingLock(args.database.with_name("counting.lock"))
        except ValueError:
            if tries <= 0 or stopping.wait(1):
                raise
            tries -= 1


def check_camera_setup(args):
    """Raises ValueError if the camera or its counting line is not set up yet."""
    load_camera(ENV_FILE)
    if not args.scene.exists():
        raise ValueError("Draw the counting line for this camera first. In PowerShell: .\\start.bat --setup")
    load_scene(args.scene)


def run_dashboard(args) -> int:
    import socket
    import webbrowser

    try:
        import uvicorn

        from trafficlens.server import HOST, PORT, STATIC, CounterProgram, create_app
        import reportlab  # noqa: F401  for the PDF report
    except ImportError as error:
        raise ValueError(f"A new part is missing ({error.name}). Run .\\setup.bat again. It keeps your results.")
    if not (STATIC / "index.html").exists():
        raise ValueError(f"The dashboard page is missing from {STATIC}. Copy the whole TrafficLens folder again.")
    address = f"http://{HOST}:{PORT}"
    with socket.socket() as test:
        test.settimeout(1)
        if test.connect_ex((HOST, PORT)) == 0:
            raise ValueError(f"Port {PORT} is already in use. If TrafficLens is already open, go to {address}")
    store = Store(args.database)
    command = [sys.executable, str(Path(__file__).resolve()), "--live", "--model", args.model, "--detail", args.detail,
               "--device", args.device, "--scene", str(args.scene.resolve()), "--database", str(args.database.resolve())]
    if args.no_window:
        command.append("--no-window")
    app = create_app(store, CounterProgram(store, command, lambda: check_camera_setup(args)), BACKUPS, care=True,
                     env=ENV_FILE)
    print(f"Dashboard: {address}")
    if not args.watched:
        print("Keep this window open. Press Ctrl+C here to close TrafficLens.")
    if not args.no_browser:
        opener = threading.Timer(1.5, webbrowser.open, [address])
        opener.daemon = True
        opener.start()
    server = uvicorn.Server(uvicorn.Config(app, host=HOST, port=PORT, log_level="warning", access_log=False,
                                           proxy_headers=False, server_header=False, timeout_graceful_shutdown=5))
    if args.watched:
        def close():
            stopping.wait()
            server.should_exit = True

        stopping = stop_with_parent(CLOSE_SECONDS + 15)  # its counter gets the first 40
        threading.Thread(target=close, daemon=True, name="close").start()
    try:
        server.run()
    except KeyboardInterrupt:
        pass
    if not server.started:
        return 3
    survey = store.active_survey()
    print("TrafficLens is closed." + (f" The survey '{survey['name']}' continues when you run .\\start.bat again."
                                      if survey else ""))
    return 0


def run_restore(args) -> int:
    """Refuses while TrafficLens is open, because it would write into the restored results."""
    import socket

    with socket.socket() as test:
        test.settimeout(1)
        if test.connect_ex(("127.0.0.1", 8000)) == 0:
            raise ValueError("Close TrafficLens first: press Ctrl+C in its window, or run .\\unattended.bat off")
    lock = CountingLock(args.database.with_name("counting.lock"))
    try:
        kept = restore(args.restore, args.database, BACKUPS)
    finally:
        lock.release()
    print(f"The results from {args.restore.name} are back.")
    if kept:
        print(f"The results from before are kept in {kept}")
    print("Open .\\start.bat, choose the survey and press Continue. Pair your phones again.")
    return 0


def run_live(args) -> int:
    settings = load_camera(ENV_FILE)
    for name in delete_old_clips(args.recordings):
        print(f"Deleted {name}, which was over {KEEP_DAYS} days old.")
    if not args.setup and not args.scene.exists():
        raise ValueError(f"Draw the counting line for this camera first: {run_command(args, ' --setup')}")
    scene = None if args.setup else load_scene(args.scene)
    if not args.setup:
        clip_wanted = threading.Event()
        stopping = stop_with_parent(CLOSE_SECONDS, clip_wanted) if args.survey is not None else None
        lock = lock_camera(args, stopping)
        device, message = choose_device(args.device)
        print(message)
        tracker = RoadTracker(args.model, device, args.detail)
        tracker.update(np.zeros((720, 1280, 3), np.uint8))  # the slow first run, before counting
    print("Connecting to the camera." if args.survey is not None  # this goes into the log file
          else f"Connecting to the camera at {settings.host}. Press Ctrl+C to stop.")
    camera = LiveCamera(settings).start()
    try:
        if not args.setup:
            writer = RunWriter(Store(args.database), scene, time.time(), args.survey, "Camera test")
            view = LiveView(args, camera, tracker, device, scene, writer, stopping)
            view.clip_wanted = clip_wanted
            share_pictures(view.preview_picture)
            view.run()
            return 0
        latest = lambda: (camera.wait_newer(camera.number, 5) or [None])[0]
        news = camera.wait_newer(0, 30)
        if news is None:
            raise ValueError("No picture arrived within 30 seconds. See the camera message above.")
        return set_up(args, news[0], latest)
    except KeyboardInterrupt:
        return 1
    finally:
        camera.stop()
        if not args.setup:
            lock.release()


def run_file(args) -> int:
    capture, frame = open_video(args.video)
    try:
        if args.setup:
            def later_frame():
                newest = None
                for _ in range(60):
                    ok, image = capture.read()
                    if not ok:
                        break
                    newest = image
                return newest

            return set_up(args, frame, later_frame)

        counting = None
        if args.scene.exists():
            scene = load_scene(args.scene)
            height, width = frame.shape[:2]
            check_shape(scene, width, height)
            counting = Counting(scene, width, height)
        else:
            print(f"No counting line yet, so this run only tracks. Draw one with: {run_command(args, ' --setup')}")

        device, message = choose_device(args.device)
        print(message)
        tracker = RoadTracker(args.model, device, args.detail)
        if not args.no_window:
            open_window(frame)
        frames, fps, finished = play(capture, frame, tracker, device, not args.no_window, counting)
    finally:
        capture.release()
    print(f"{'Finished' if finished else 'Stopped'}: {frames} frames, "
          f"{fps:.1f} FPS average detection and tracking speed ({args.model}).")
    if counting:
        counting.report(args.output, args.video.stem)
        save_file_test(args, counting)
    return 0


def save_file_test(args, counting):
    """Keep this result for the dashboard, apart from the field surveys."""
    totals = counting.totals
    try:
        writer = RunWriter(Store(args.database), counting.scene, time.time(), name=args.video.name[:60], kind="file")
    except ValueError as error:
        print(f"WARNING: this result is not on the dashboard. {error}")
        return
    if writer.save(totals.take_changes(), totals.last_time, time.time(), ended="stopped"):
        print("Also saved for the dashboard, under video file tests. Open it with .\\start.bat")


def main(argv=None) -> int:
    args = parse_args(argv)
    args.recordings = ROOT / "recordings"
    args.database = args.database or DATABASE
    try:
        if args.backup:
            print(f"Saved a copy of all results: {Store(args.database).backup(BACKUPS)}")
            return 0
        if args.restore:
            return run_restore(args)
        if args.test_alert:
            print(test_alert(ENV_FILE))
            return 0
        if args.dashboard:
            return run_dashboard(args)
        return run_live(args) if args.live else run_file(args)
    except ValueError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        if args.survey is not None:
            Store(args.database).set_status({"problem": str(error)})
        return 2
    except Exception as error:
        if args.survey is not None:  # only the kind of error, because its text could name the camera
            Store(args.database).set_status({"problem": f"The counter had an error ({type(error).__name__})"})
        raise
    finally:
        if not args.no_window and not args.dashboard and not args.backup and not args.test_alert and not args.restore:
            cv2.destroyAllWindows()


if __name__ == "__main__":
    sys.exit(main())
