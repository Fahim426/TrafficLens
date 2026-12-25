"""Phase 5 checks: who may open the dashboard from another device, and the live picture."""

import re
import threading
import time

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

import main
from test_phase4 import SCENE, at, record
from trafficlens import access, preview, server, tailscale
from trafficlens.preview import PreviewHub, share_pictures
from trafficlens.server import CounterProgram, create_app
from trafficlens.store import Store

LAPTOP = "https://laptop.tail1234.ts.net"
# What Tailscale Serve adds to each request, after removing anything a visitor sent.
SERVE = {"Tailscale-User-Login": "me@example.com", "Tailscale-User-Name": "Me", "X-Forwarded-Proto": "https",
         "X-Forwarded-For": "100.64.0.9", "X-Forwarded-Host": "laptop.tail1234.ts.net"}
OWN = {"X-TrafficLens": "1"}


@pytest.fixture
def app(tmp_path):
    store = Store(tmp_path / "data" / "trafficlens.db")
    record(store, store.add_survey("Pilot", "survey"), at(10), 60, [(5, {})])
    counter = CounterProgram(store, ["never"], lambda: None)
    made = create_app(store, counter, tmp_path / "backups", tmp_path / "none")
    made.state.store, made.state.counter = store, counter
    return made


def laptop(app):
    return TestClient(app, base_url="http://127.0.0.1:8000", headers=OWN)


def phone(app, **headers):
    return TestClient(app, base_url=LAPTOP, headers={**OWN, **SERVE, **headers})


def paired(app, **options):
    code = laptop(app).post("/api/devices", json={"name": "My iPhone", **options}).json()["code"]
    device = phone(app)
    assert device.post("/api/pair", json={"code": code.lower()}).status_code == 200
    return device


def api_routes(app):
    """Every address of the API, with example values filled in."""
    for route in app.routes:
        path = getattr(route, "path", "")
        if path.startswith("/api"):
            path = re.sub(r"{ticket}", "abc", path).replace("{table}", "vehicles")
            for method in route.methods - {"HEAD"}:
                yield method, re.sub(r"{\w+}", "1", path)


def test_nothing_is_open_to_a_device_that_is_not_paired(app):
    routes = list(api_routes(app))
    assert len(routes) >= 18
    for method, path in routes:
        if path not in ("/api/me", "/api/pair"):
            assert phone(app).request(method, path, json={}).status_code == 401, path
    assert phone(app).get("/api/me").json() == {"role": None}


def test_a_new_route_is_closed_unless_it_is_opened_on_purpose(app):
    @app.get("/api/new")
    def new():
        return "secret"

    assert phone(app).get("/api/new").status_code == 401


def test_viewers_can_look_and_change_nothing(app):
    device = paired(app)
    assert device.get("/api/me").json() == {"role": "viewer", "name": "My iPhone", "preview": False, "can_operate": False}
    assert device.get("/api/surveys/1").json()["vehicles"] == 1
    assert device.get("/api/surveys/1/vehicles.csv").status_code == 200
    for method, path in api_routes(app):
        if method != "GET" and path != "/api/pair":
            answer = device.request(method, path, json={"name": "x", "kind": "survey", "preview": True})
            assert answer.status_code == 403, path
    for path in ("/api/devices", "/api/remote"):
        assert device.get(path).status_code == 403
    assert len(app.state.store.surveys()) == 1 and len(app.state.store.devices()) == 1


def test_operators_can_count_but_not_let_others_in(app, monkeypatch):
    device = paired(app, role="operator")
    calls = []
    monkeypatch.setattr(app.state.counter, "start", lambda number: calls.append(number))
    assert device.post("/api/surveys", json={"name": "Evening", "kind": "survey"}).status_code == 200
    assert calls == [2] and device.post("/api/stop").status_code == 200
    for path in ("/api/devices", "/api/devices/1", "/api/devices/1/remove"):
        assert device.post(path, json={"name": "Friend", "role": "operator", "preview": True}).status_code == 403
    assert device.post("/api/preview").status_code == 403  # a separate permission


def test_the_public_internet_and_tricks_are_refused(app):
    paired_cookie = paired(app).cookies
    without = {k: v for k, v in SERVE.items() if not k.startswith("Tailscale")}
    tricks = [
        {**without},  # no Tailscale account, such as a public tunnel
        {**SERVE, "Tailscale-Funnel-Request": "?1"},
        {**SERVE, "X-Forwarded-Proto": "http"},
        {**without, "Host": "127.0.0.1:8000"},  # pretending to be the laptop, passed on by Tailscale
        {**without, "Host": "localhost"},
        {"Host": "laptop.tail1234.ts.net"},
        {"Host": "127.0.0.1:8000", "X_Forwarded_For": "1.2.3.4"},
    ]
    for headers in tricks:
        for path in ("/api/status", "/api/me", "/"):
            web = TestClient(app, base_url=LAPTOP, headers={**OWN, **headers}, cookies=paired_cookie)
            assert web.get(path).status_code == 403, headers
    assert phone(app, Host="evil.example").get("/api/me").status_code == 400
    fake_owner = phone(app, Host="127.0.0.1:8000")  # with an account, it is still only a visitor
    assert fake_owner.get("/api/me").json()["role"] is None
    assert fake_owner.get("/api/devices").status_code == 401


def test_codes_work_once_for_a_short_time_and_cannot_be_guessed(app, monkeypatch):
    make = lambda: laptop(app).post("/api/devices", json={"name": "Phone"}).json()["code"]
    pair = lambda code: phone(app).post("/api/pair", json={"code": code}).status_code
    assert pair("ABCD-EFGH") == 403  # no code was made
    code = make()
    assert pair(code) == 200 and pair(code) == 403
    code = make()
    assert [pair("WRONG-ONE") for _ in range(access.CODE_TRIES)] == [403] * access.CODE_TRIES
    assert pair(code) == 403
    code = make()
    later = time.monotonic() + access.CODE_MINUTES * 60 + 1
    monkeypatch.setattr(access.time, "monotonic", lambda: later)
    assert pair(code) == 403
    monkeypatch.undo()
    assert laptop(app).post("/api/pair", json={"code": make()}).status_code == 409
    assert len(app.state.store.devices()) == 1


def test_the_cookie_is_protected_and_belongs_to_one_account(app):
    code = laptop(app).post("/api/devices", json={"name": "Phone"}).json()["code"]
    device = phone(app)
    cookie = device.post("/api/pair", json={"code": code}).headers["Set-Cookie"]
    assert all(word in cookie for word in ("__Host-", "HttpOnly", "Secure", "SameSite=strict", "Path=/"))
    secret = device.cookies[access.COOKIE]
    assert secret.encode() not in app.state.store.path.read_bytes() + b"".join(
        p.read_bytes() for p in app.state.store.path.parent.glob("*-wal"))
    stolen = TestClient(app, base_url=LAPTOP, cookies=device.cookies,
                        headers={**OWN, **SERVE, "Tailscale-User-Login": "other@example.com"})
    assert stolen.get("/api/status").status_code == 401
    listed = laptop(app).get("/api/devices").json()
    assert "token_hash" not in listed[0]
    laptop(app).post(f"/api/devices/{listed[0]['id']}/remove")
    assert device.get("/api/status").status_code == 401


# The live picture


class Counter:
    """The counter's side of the preview, on a thread of this program."""

    def __init__(self, hub, monkeypatch):
        self.made = 0
        for name, value in hub.environment().items():
            monkeypatch.setenv(name, value)
        share_pictures(self.take)
        for _ in range(100):
            if hub.link:
                return
            time.sleep(0.02)
        raise AssertionError("not connected")

    def take(self):
        self.made += 1
        return b"picture %d" % self.made


def test_pictures_are_only_made_while_someone_watches(monkeypatch):
    monkeypatch.setattr(preview, "LEASE_SECONDS", 0.6)
    monkeypatch.setattr(preview, "IDLE_SECONDS", 0.8)
    monkeypatch.setattr(preview, "PAUSE", 0.05)
    hub = PreviewHub()
    counter = Counter(hub, monkeypatch)
    time.sleep(0.3)
    assert counter.made == 0
    ticket, after = hub.start(1, "Phone")
    first, picture, left = hub.frame(ticket, 1, after)
    assert picture.startswith(b"picture") and 58 < left <= 60 and hub.watching() == ["Phone"]
    second, _, _ = hub.frame(ticket, 1, first)
    assert second > first
    with pytest.raises(preview.PreviewEnded):
        hub.frame(ticket, 2, 0)  # another device cannot use this ticket
    hub.stop(ticket, 1)
    assert hub.picture is None and hub.watching() == []
    time.sleep(0.3)
    made = counter.made
    time.sleep(0.4)
    assert counter.made == made  # closing it stops the camera pictures at once
    # A browser that disappears without saying so stops it too.
    ticket, after = hub.start(1, "Phone")
    hub.frame(ticket, 1, after)
    time.sleep(1.2)
    made = counter.made
    time.sleep(0.4)
    assert counter.made == made and hub.watching() == []
    with pytest.raises(preview.PreviewEnded):
        hub.frame(ticket, 1, 0)


def test_a_preview_ends_after_its_time_even_if_the_page_keeps_asking(monkeypatch):
    assert preview.SECONDS == 60
    monkeypatch.setattr(preview, "SECONDS", 1)
    monkeypatch.setattr(preview, "PAUSE", 0.05)
    hub = PreviewHub()
    Counter(hub, monkeypatch)
    ticket, number = hub.start(1, "Phone")
    started = time.monotonic()
    with pytest.raises(preview.PreviewEnded):
        while time.monotonic() - started < 5:
            number, _, _ = hub.frame(ticket, 1, number)
    assert 0.9 < time.monotonic() - started < 1.5


def test_preview_permission_can_be_given_and_taken_away(app, monkeypatch):
    hub = app.state.counter.preview
    device = paired(app)
    assert device.post("/api/preview").status_code == 403
    laptop(app).post("/api/devices/1", json={"preview": True})
    answer = device.post("/api/preview")
    assert answer.status_code == 409 and "no live picture" in answer.json()["detail"]  # nothing is counting
    Counter(hub, monkeypatch)
    start = device.post("/api/preview").json()
    frame = device.get(f"/api/preview/{start['ticket']}?after={start['after']}")
    assert frame.content.startswith(b"picture") and frame.headers["Cache-Control"] == "no-store"
    assert laptop(app).get("/api/status").json()["watching"] == ["My iPhone"]
    assert laptop(app).get(f"/api/preview/{start['ticket']}").status_code == 410
    laptop(app).post("/api/devices/1", json={"preview": False})
    assert device.get(f"/api/preview/{start['ticket']}").status_code == 403


def test_an_outsider_cannot_pretend_to_be_the_counter():
    from multiprocessing import AuthenticationError
    from multiprocessing.connection import Client

    hub = PreviewHub()
    address = hub.environment()[preview.ADDRESS]
    with pytest.raises((AuthenticationError, EOFError, OSError)):
        Client(address, authkey=b"wrong")
    assert hub.link is None


def test_preview_pictures_are_small_and_only_new_ones_are_sent(tmp_path):
    class Camera:
        state = "connected"

        def status(self):
            return self.state

        def incoming_fps(self):
            return 25.0

    class Nothing:
        def update(self, _):
            return []

    args = main.parse_args(["--live", "--no-window"])
    args.recordings = tmp_path
    view = main.LiveView(args, Camera(), Nothing(), "cpu", SCENE)
    assert view.preview_picture() is None  # no picture from the camera yet
    view.process(np.zeros((1080, 1920, 3), np.uint8), view.started + 1)
    picture = cv2.imdecode(np.frombuffer(view.preview_picture(), np.uint8), cv2.IMREAD_COLOR)
    assert picture.shape == (360, 640, 3)
    assert view.preview_picture() is None  # the same frame again
    view.process(np.zeros((1080, 1920, 3), np.uint8), view.started + 2)
    view.camera.state = "no picture"
    assert view.preview_picture() is None  # never an old picture shown as live


# Tailscale on this computer


def serve_answers(serve, state="Running"):
    status = {"BackendState": state, "Self": {"DNSName": "laptop.tail1234.ts.net."}}
    return lambda *words: serve if words[0] == "serve" else status


def test_tailscale_state():
    place = "laptop.tail1234.ts.net:443"
    web = {"Web": {place: {"Handlers": {"/": {"Proxy": "http://127.0.0.1:8000"}}}}}
    look = lambda *a: tailscale.look(8000, serve_answers(*a))
    assert look(web) == {"state": "ready", "address": LAPTOP}
    assert look({"Foreground": {"x": web}}) == {"state": "ready", "address": LAPTOP}
    assert look({**web, "AllowFunnel": {place: True}})["state"] == "public"
    assert look({})["state"] == "off"
    assert look({"Web": {place: {"Handlers": {"/": {"Proxy": "http://127.0.0.1:3000"}}}}})["state"] == "off"
    assert look(web, "NeedsLogin")["state"] == "signed_out"

    def missing(*_):
        raise FileNotFoundError

    assert tailscale.look(8000, missing)["state"] == "missing"


def test_the_server_only_listens_on_this_computer():
    assert server.HOST == "127.0.0.1"
