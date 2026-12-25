"""The dashboard: a web page, and control of the counter.

It only listens on this computer. Other devices reach it through Tailscale Serve, and
every request is checked here, whatever the page shows. See access.py for the roles.

Counting runs in its own program. A busy or broken page cannot slow it down, and a
problem in the counter cannot close the page.
"""

import mimetypes
import os
import re
import subprocess
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import tailscale
from .access import CODE_MINUTES, COOKIE, COOKIE_DAYS, LOCAL_HOSTS, Access, Person, Refused
from .alerts import Alerts
from .care import CounterCare
from .clock import day_start, stamp
from .fieldreport import CONDITIONS, field_report
from .health import Health
from .preview import SECONDS as PREVIEW_SECONDS, PreviewEnded, PreviewHub
from .reports import to_csv, to_field_pdf, to_pdf
from .results import VEHICLE_CLASSES
from .store import NoSurvey
from .summary import FRESH_SECONDS, gap_rows, minute_rows, summarise

HOST, PORT = "127.0.0.1", 8000
STATIC = Path(__file__).parent / "static"
STOP_SECONDS = 30
# Some Windows computers list .js files as plain text, and browsers then refuse to run them.
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/css", ".css")


class CounterProgram:
    """Starts and stops the counting program."""

    def __init__(self, store, command, check=lambda: None):
        self.store, self.command, self.check = store, command, check
        self.process: subprocess.Popen | None = None
        self.stopping = False
        self.restarting = self.closed = False
        self.problem = ""
        self.next_try: float | None = None  # when care.py starts it again
        self.lock = threading.Lock()
        self.preview = PreviewHub()

    def running(self) -> bool:
        return self.process is not None and self.process.poll() is None

    def start(self, survey_id: int):
        """Raises ValueError with a readable message."""
        with self.lock:
            if self.running():
                raise ValueError("Counting is already running." if not self.stopping
                                 else "Counting is still stopping. Try again in a few seconds.")
            self.check()
            self.store.set_active(survey_id, True)
            self._launch(survey_id)

    def revive(self, survey_id: int):
        """Start again after a problem, unless someone stopped the survey meanwhile."""
        with self.lock:
            survey = self.store.active_survey()
            if self.closed or self.running() or not survey or survey["id"] != survey_id:
                return
            self.check()
            self._launch(survey_id)

    def _launch(self, survey_id: int):
        self.stopping, self.problem, self.next_try = False, "", None
        self.store.set_status({})
        # Its own group, so Ctrl+C reaches only the dashboard, which then stops it properly.
        self.process = subprocess.Popen(
            [*self.command, "--survey", str(survey_id)], stdin=subprocess.PIPE,
            env={**os.environ, **self.preview.environment()},
            creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))

    def stop(self):
        """Ask the counter to save and finish. It does the same if this program disappears."""
        with self.lock:
            if self.running() and not self.stopping:
                self.stopping = True
                self.process.stdin.close()

    def record(self):
        """Ask the running counter for a check clip. Only used when a permitted person asks for it."""
        with self.lock:
            report, age = self.store.status()
            if not self.running() or self.stopping or age > FRESH_SECONDS or report.get("camera") != "connected":
                raise ValueError("A check clip can only be recorded while counting.")
            if report.get("recording"):
                raise ValueError("A check clip is being recorded already.")
            self.process.stdin.write(b"r")
            self.process.stdin.flush()

    def kill(self, patience=STOP_SECONDS):
        """End a counter that is in trouble. It first gets a chance to save."""
        process = self.process
        if process is None:
            return
        self.restarting = True
        try:
            with self.lock:
                if not process.stdin.closed:
                    process.stdin.close()
            try:
                process.wait(patience)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(10)
        finally:
            self.restarting = False

    def close(self):
        self.stop()
        with self.lock:
            self.closed = True
        self.kill()

    def reason(self) -> str:
        """Why the counter is not running, without a full stop at the end."""
        report, _ = self.store.status()
        return (self.problem or report.get("problem") or "Counting stopped unexpectedly").rstrip(".")

    def status(self) -> dict:
        """What to show at the top of the page."""
        report, age = self.store.status()
        survey = self.store.active_survey()
        fresh = age < FRESH_SECONDS and "camera" in report
        running = self.running()
        if running and self.restarting:
            state, message = "starting", "The counter had a problem and is being started again."
        elif running and self.stopping:
            state, message = "stopping", "Saving and stopping."
        elif running and not fresh:
            state, message = "starting", "Starting. Loading the model takes up to a minute."
            if "camera" in report:
                state, message = "problem", "The counter is not responding. Check its window."
        elif fresh and not report.get("ended") and (running or not survey):
            if not running:
                state, message = "other", "Counting was started from PowerShell, so stop it there."
            elif report["camera"] == "connected":
                state, message = "counting", "Counting."
            else:
                state, message = "no_video", f"Not counting: {report['camera']}. Trying again automatically."
        elif survey:
            state = "problem"
            message = f"{self.reason()}."
            if self.next_try:
                message += f" Trying again at {stamp(self.next_try, '%H:%M:%S')}."
        else:
            state, message = "idle", "Not counting."
        live = report if state in ("counting", "no_video", "other") else {}
        return {"state": state, "message": message, "survey": survey and {"id": survey["id"], "name": survey["name"]},
                "camera": live.get("camera"), "incoming_fps": live.get("incoming_fps"),
                "counting_fps": live.get("counting_fps"), "last_frame": live.get("last_frame"),
                "recording": bool(live.get("recording")),
                "warnings": live.get("warnings", []), "watching": self.preview.watching()}


class NewSurvey(BaseModel):
    name: str = Field(max_length=60)
    kind: str = Field(pattern="^(survey|test)$")


class NewDevice(BaseModel):
    name: str = Field(max_length=40)
    role: str = Field("viewer", pattern="^(viewer|operator)$")
    preview: bool = False


class DeviceChange(BaseModel):
    preview: bool


class Site(BaseModel):
    """Facts about the planned screen. Empty ones are simply not used."""

    direction: str | None = Field(None, max_length=200)
    opens: int | None = Field(None, ge=0, le=23)
    closes: int | None = Field(None, ge=1, le=24)
    distance: float | None = Field(None, ge=1, le=1000)  # metres
    distance_how: str = Field("", max_length=200)
    speed: float | None = Field(None, ge=1, le=150)  # km/h
    speed_how: str = Field("", max_length=200)


class DayMark(BaseModel):
    day: str
    kind: str = Field(pattern="^(special|normal|official)$")
    note: str = Field("", max_length=80)


Count = Annotated[int, Field(ge=0, le=100_000)] | None


class HandCount(BaseModel):
    condition: str = Field(pattern=f"^({'|'.join(CONDITIONS)})$")
    lines: list[list[Count]] = Field(max_length=10)
    classes: dict[str, Count] = {}


class Code(BaseModel):
    code: str = Field(max_length=20)


def clean(name: str) -> str:
    name = " ".join(name.split())
    if not name:
        raise ValueError("Type a name first.")
    return name


OPEN_TO_UNPAIRED = ("/api/me", "/api/pair")


def person(request: Request) -> Person:
    return request.state.person


def operator(request: Request):
    if not request.state.person.can_operate:
        raise Refused(403, "This device can only look at results.")


def owner(request: Request):
    if request.state.person.role != "owner":
        raise Refused(403, "This can only be done on the laptop itself.")


def create_app(store, counter: CounterProgram, backups: Path, static: Path = STATIC, resume=True, care=False,
               env: Path | None = None) -> FastAPI:
    """With care=True, a counter that fails is started again and the laptop's health is shown.
    `env` is the settings file with the link for alerts, if there is one.
    """
    health = Health(store.path.parent) if care else None
    alerts = Alerts(store, counter, env) if env else None

    @asynccontextmanager
    async def lifespan(_):
        stopping = threading.Event()
        survey = store.active_survey()
        if resume and survey:
            print(f"Continuing the survey '{survey['name']}'.")
            try:
                counter.start(survey["id"])
            except ValueError as error:
                counter.problem = str(error)
                print(f"ERROR: {error}")
        if care:
            health.start(stopping)
            threading.Thread(target=CounterCare(store, counter, health).run, args=(stopping,), daemon=True, name="care").start()
        if alerts:
            alerts.start(stopping)
        yield
        stopping.set()
        counter.close()

    access = Access(store)

    # The automatic API pages load scripts from the internet, so they are off.
    app = FastAPI(title="TrafficLens", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def protect(request: Request, call_next):
        # Another website open in the same browser cannot add this header.
        if request.method != "GET" and request.headers.get("x-trafficlens") != "1":
            return JSONResponse({"detail": "Not allowed."}, 403)
        path = request.url.path
        try:
            who = await run_in_threadpool(access.identify, request.headers, request.cookies)
        except Refused as error:
            return JSONResponse({"detail": error.detail}, error.status)
        # Everything needs a paired device, unless it is listed as open.
        if who is None and path.startswith("/api") and path not in OPEN_TO_UNPAIRED:
            return JSONResponse({"detail": "This device is not paired."}, 401)
        request.state.person = who
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; frame-ancestors 'none'")
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        if not request.url.path.startswith("/assets/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[*LOCAL_HOSTS, "*.ts.net"])

    @app.exception_handler(ValueError)
    async def explain(_, error):
        return JSONResponse({"detail": str(error)}, 409)

    @app.exception_handler(Refused)
    async def refuse(_, error):
        return JSONResponse({"detail": error.detail}, error.status)

    @app.exception_handler(PreviewEnded)
    async def ended(_, error):
        return JSONResponse({"detail": str(error)}, 410)

    @app.exception_handler(NoSurvey)
    async def missing(_, __):
        return JSONResponse({"detail": "There is no such survey."}, 404)

    # Who is looking, and pairing another device

    @app.get("/api/me")
    def me(who: Person | None = Depends(person)):
        if who is None:
            return {"role": None}
        return {"role": who.role, "name": who.name, "preview": who.preview, "can_operate": who.can_operate}

    @app.post("/api/pair")
    def pair(typed: Code, request: Request):
        token = access.pair(request.headers, typed.code)
        print("A new device was paired with the dashboard.")
        response = JSONResponse({})
        response.set_cookie(COOKIE, token, max_age=COOKIE_DAYS * 86400, secure=True, httponly=True, samesite="strict")
        return response

    @app.get("/api/devices", dependencies=[Depends(owner)])
    def devices():
        return [{**d, "preview": bool(d["preview"]), "created": stamp(d["created"], "%Y-%m-%d %H:%M"),
                 "last_seen": stamp(d["last_seen"], "%Y-%m-%d %H:%M")} for d in store.devices()]

    @app.post("/api/devices", dependencies=[Depends(owner)])
    def add_device(new: NewDevice):
        return {"code": access.make_code(clean(new.name), new.role, new.preview), "minutes": CODE_MINUTES}

    @app.post("/api/devices/{device_id}", dependencies=[Depends(owner)])
    def change_device(device_id: int, change: DeviceChange):
        store.set_preview(device_id, change.preview)
        return {}

    @app.post("/api/devices/{device_id}/remove", dependencies=[Depends(owner)])
    def remove_device(device_id: int):
        store.remove_device(device_id)
        return {}

    @app.get("/api/remote", dependencies=[Depends(owner)])
    def remote():
        return tailscale.look(PORT)

    # Live picture

    def may_preview(who: Person = Depends(person)) -> Person:
        if not who.preview:
            raise Refused(403, "This device is not allowed to see the live picture. It can be allowed on the laptop.")
        return who

    @app.post("/api/preview")
    def start_preview(who: Person = Depends(may_preview)):
        ticket, after = counter.preview.start(who.device, who.name)
        print(f"{who.name} opened the live picture. It stops after {PREVIEW_SECONDS} seconds.")
        return {"ticket": ticket, "after": after, "seconds": PREVIEW_SECONDS}

    @app.get("/api/preview/{ticket}")
    def preview_frame(ticket: str, after: int = 0, who: Person = Depends(may_preview)):
        number, picture, left = counter.preview.frame(ticket, who.device, after)
        headers = {"X-Frame": str(number), "X-Left": f"{left:.0f}"}
        if picture is None:
            return Response(status_code=204, headers=headers)
        return Response(picture, media_type="image/jpeg", headers=headers)

    @app.post("/api/preview/{ticket}/stop")
    def stop_preview(ticket: str, who: Person = Depends(may_preview)):
        counter.preview.stop(ticket, who.device)
        return {}

    # Counting

    @app.get("/api/status")
    def status():
        now = counter.status()
        if health:
            now["warnings"] = health.warnings() + now["warnings"]
            now["health"] = health.report()
        if alerts:
            now["warnings"] = alerts.warnings() + now["warnings"]
            now["alerts"] = alerts.report()
        return now

    @app.get("/api/events")
    def events():
        return [{"id": e["id"], "time": stamp(e["time"]), "text": e["text"]} for e in store.events()]

    @app.get("/api/surveys")
    def surveys():
        return [{"id": s["id"], "name": s["name"], "kind": s["kind"], "active": bool(s["active"]),
                 "created": stamp(s["created"], "%Y-%m-%d %H:%M")} for s in store.surveys()]

    @app.post("/api/surveys", dependencies=[Depends(operator)])
    def start_survey(new: NewSurvey):
        name = clean(new.name)
        if counter.running() or store.active_survey():
            raise ValueError("Another survey is running. Stop it first.")
        counter.check()  # before making a survey that could not start
        survey_id = store.add_survey(name, new.kind)
        counter.start(survey_id)
        return {"id": survey_id}

    @app.post("/api/surveys/{survey_id}/continue", dependencies=[Depends(operator)])
    def continue_survey(survey_id: int):
        if store.survey(survey_id)["kind"] == "file":
            raise ValueError("A video file test cannot be continued.")
        counter.start(survey_id)
        return {"id": survey_id}

    @app.post("/api/stop", dependencies=[Depends(operator)])
    def stop():
        survey = store.active_survey()
        if survey:
            store.set_active(survey["id"], False)
        counter.stop()
        return {}

    @app.post("/api/backup", dependencies=[Depends(operator)])
    def backup():
        return {"file": f"backups\\{store.backup(backups).name}"}

    @app.get("/api/surveys/{survey_id}")
    def summary(survey_id: int, day: str | None = None):
        return summarise(store, survey_id, day)

    def download(survey_id: int, ending: str, content, media: str):
        name = re.sub(r"[^A-Za-z0-9]+", "_", store.survey(survey_id)["name"]).strip("_") or "survey"
        return Response(content, media_type=media,
                        headers={"Content-Disposition": f'attachment; filename="{name}_{survey_id}_{ending}"'})

    @app.get("/api/surveys/{survey_id}/{table}.csv")
    def csv_file(survey_id: int, table: str):
        if table not in ("vehicles", "pedestrians", "gaps"):
            raise HTTPException(404, "There is no such file.")
        rows = gap_rows(store, survey_id) if table == "gaps" else minute_rows(store, survey_id, table[:-1])
        if not rows:
            raise ValueError("There is nothing to export yet.")
        return download(survey_id, f"{table}.csv", to_csv(rows), "text/csv; charset=utf-8")

    @app.get("/api/surveys/{survey_id}/report.pdf")
    def pdf_file(survey_id: int, day: str | None = None):
        return download(survey_id, f"{day + '_' if day else ''}report.pdf", to_pdf(store, survey_id, day), "application/pdf")

    # The survey report

    @app.get("/api/surveys/{survey_id}/field")
    def field(survey_id: int):
        return field_report(store, survey_id)

    @app.get("/api/surveys/{survey_id}/field.pdf")
    def field_pdf(survey_id: int):
        return download(survey_id, "survey_report.pdf", to_field_pdf(field_report(store, survey_id)), "application/pdf")

    @app.post("/api/surveys/{survey_id}/site", dependencies=[Depends(operator)])
    def set_site(survey_id: int, site: Site):
        store.survey(survey_id)
        if site.opens is not None and site.opens == site.closes:
            raise ValueError("The screen must be on for at least an hour.")
        store.set_site(survey_id, {k: v.strip() if isinstance(v, str) else v for k, v in site.model_dump().items()})
        return {}

    @app.post("/api/days", dependencies=[Depends(operator)])
    def mark_day(mark: DayMark):
        day = stamp(day_start(mark.day), "%Y-%m-%d")
        if mark.kind == "special" and not mark.note.strip():
            raise ValueError("Write why this day is special, such as a hartal or a temple festival.")
        store.mark_day(day, None if mark.kind == "official" else mark.kind, " ".join(mark.note.split()))
        return {}

    @app.post("/api/clip", dependencies=[Depends(operator)])
    def record_clip():
        counter.record()
        return {}

    @app.post("/api/checks/{check_id}", dependencies=[Depends(operator)])
    def hand_count(check_id: int, typed: HandCount):
        app_lines = store.check(check_id)["app"]["lines"]
        if [len(n) for n in typed.lines] != [len(line["directions"]) for line in app_lines] \
                or not set(typed.classes) <= set(VEHICLE_CLASSES):
            raise ValueError("These counts do not fit this clip. Load the page again.")
        if all(n is None for line in typed.lines for n in line) and all(n is None for n in typed.classes.values()):
            store.save_hand_count(check_id, typed.condition, None)
        else:
            store.save_hand_count(check_id, typed.condition, {"lines": typed.lines, "classes": typed.classes})
        return {}

    if static.is_dir():
        app.mount("/", StaticFiles(directory=static, html=True))
    return app
