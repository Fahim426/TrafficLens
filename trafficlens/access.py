"""Who may do what on the dashboard.

owner     this computer's own browser. The only one who can add or remove devices.
operator  a paired device that may also start and stop counting.
viewer    a paired device that can only look. This is the default.

Another device gets in only through Tailscale Serve, which adds headers that a
visitor cannot fake, and only after it was paired with a one-time code. Requests
from the public internet (Tailscale Funnel) are always refused.
"""

import hashlib
import secrets
import threading
import time
from dataclasses import dataclass

LOCAL_HOSTS = ("127.0.0.1", "localhost")
COOKIE = "__Host-trafficlens"  # this kind of name only works with HTTPS and only for this address
COOKIE_DAYS = 60
CODE_MINUTES = 10
CODE_TRIES = 5
LETTERS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # none that look alike


class Refused(Exception):
    def __init__(self, status: int, detail: str):
        self.status, self.detail = status, detail


@dataclass(frozen=True)
class Person:
    role: str
    name: str
    preview: bool = False
    device: int = 0

    @property
    def can_operate(self) -> bool:
        return self.role in ("owner", "operator")


OWNER = Person("owner", "This computer", True)


def _names(headers) -> set[str]:
    return {name.lower().replace("_", "-") for name in headers}


def is_local(headers) -> bool:
    """True only for a browser on this computer that opened the page directly.

    The host name alone is not enough, because a visitor chooses what it says.
    Tailscale always adds the forwarding headers, and visitors cannot remove them.
    """
    host = headers.get("host", "").rsplit(":", 1)[0].lower()
    passed_on = any(n.startswith(("tailscale-", "x-forwarded-")) or n in ("forwarded", "via") for n in _names(headers))
    return host in LOCAL_HOSTS and not passed_on


def tailscale_login(headers) -> str:
    """The Tailscale account of a visitor. Raises Refused for anyone else."""
    login = headers.get("tailscale-user-login", "")
    if "tailscale-funnel-request" in _names(headers) or not login or headers.get("x-forwarded-proto") != "https":
        raise Refused(403, "TrafficLens only opens on this computer, or through your private Tailscale network.")
    return login


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class Access:
    def __init__(self, store):
        self.store = store
        self.offer = None  # the one code that works now
        self.lock = threading.Lock()

    def identify(self, headers, cookies) -> Person | None:
        """None means a private device that is not paired. Raises Refused for outsiders."""
        if is_local(headers):
            return OWNER
        login = tailscale_login(headers)
        token = cookies.get(COOKIE)
        device = token and self.store.device(_hash(token))
        if not device or device["login"] != login:
            return None
        if time.time() - device["last_seen"] > 60:
            self.store.see_device(device["id"])
        return Person(device["role"], device["name"], bool(device["preview"]), device["id"])

    def make_code(self, name: str, role: str, preview: bool) -> str:
        code = "".join(secrets.choice(LETTERS) for _ in range(8))
        with self.lock:
            self.offer = {"code": code, "name": name, "role": role, "preview": preview,
                          "ends": time.monotonic() + CODE_MINUTES * 60, "tries": CODE_TRIES}
        return f"{code[:4]}-{code[4:]}"

    def pair(self, headers, typed: str) -> str:
        """Use up the code and return the new device's secret cookie."""
        if is_local(headers):
            raise Refused(409, "This is the laptop itself, so it needs no code.")
        login = tailscale_login(headers)
        typed = "".join(c for c in typed.upper() if c.isalnum())
        with self.lock:
            offer = self.offer
            good = offer and time.monotonic() < offer["ends"] and secrets.compare_digest(typed.encode(), offer["code"].encode())
            if not good:
                if offer:
                    offer["tries"] -= 1
                    if offer["tries"] <= 0:
                        self.offer = None  # guessing does not work
                raise Refused(403, "That code is wrong or too old. Ask for a new one on the laptop.")
            self.offer = None
        token = secrets.token_urlsafe(32)
        self.store.add_device(offer["name"], login, offer["role"], offer["preview"], _hash(token))
        return token
