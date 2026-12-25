"""Read-only look at Tailscale on this computer, to show the private address and problems."""

import json
import os
import shutil
import subprocess
from pathlib import Path


def _ask(*words) -> dict:
    program = shutil.which("tailscale") or str(Path(os.environ.get("ProgramFiles", "C:\\Program Files"),
                                                    "Tailscale", "tailscale.exe"))
    done = subprocess.run([program, *words, "--json"], capture_output=True, text=True, encoding="utf-8", timeout=10,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return json.loads(done.stdout or "{}")


def look(port: int, ask=_ask) -> dict:
    """state: missing, signed_out, off, public or ready. With an address once it is known."""
    try:
        status = ask("status")
        name = status.get("Self", {}).get("DNSName", "").rstrip(".")
        if status.get("BackendState") != "Running" or not name:
            return {"state": "signed_out", "address": None}
        serve = ask("serve", "status")
    except FileNotFoundError:
        return {"state": "missing", "address": None}
    except (OSError, ValueError, subprocess.SubprocessError):
        return {"state": "signed_out", "address": None}
    # `tailscale serve` without --bg keeps its settings under "Foreground".
    settings = [serve, *(serve.get("Foreground") or {}).values()]
    targets = (f"http://127.0.0.1:{port}", f"http://localhost:{port}")
    places = {place for s in settings for place, web in (s.get("Web") or {}).items()
              if (web.get("Handlers") or {}).get("/", {}).get("Proxy", "").rstrip("/") in targets}
    if not places:
        return {"state": "off", "address": None}
    public = any(on and place in places for s in settings for place, on in (s.get("AllowFunnel") or {}).items())
    place = min(places, key=lambda p: not p.endswith(":443"))
    return {"state": "public" if public else "ready", "address": f"https://{place.removesuffix(':443')}"}
