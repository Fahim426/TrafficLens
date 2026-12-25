"""How the laptop itself is doing: graphics card, disk, power and time since it was switched on."""

import ctypes
import shutil
import subprocess
import threading
import time
from pathlib import Path

LOW_DISK_GB = 5
HOT_GPU = 85  # degrees Celsius. Laptop cards slow themselves down a little above this
SAMPLE_SECONDS = 15


class _Power(ctypes.Structure):
    _fields_ = [("plugged_in", ctypes.c_ubyte), ("flag", ctypes.c_ubyte), ("percent", ctypes.c_ubyte),
                ("saver", ctypes.c_ubyte), ("seconds", ctypes.c_ulong), ("full_seconds", ctypes.c_ulong)]


def computer_uptime() -> float:
    """Seconds since Windows started."""
    ticks = ctypes.windll.kernel32.GetTickCount64
    ticks.restype = ctypes.c_ulonglong
    return ticks() / 1000


def battery() -> int | None:
    """Percent left while running on the battery. None when plugged in or not known."""
    power = _Power()
    if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(power)) or power.plugged_in != 0:
        return None
    return power.percent if power.percent <= 100 else None


def gpu_temperature() -> int | None:
    program = shutil.which("nvidia-smi")
    if not program:
        return None
    try:
        done = subprocess.run([program, "--query-gpu=temperature.gpu", "--format=csv,noheader,nounits"],
                              capture_output=True, text=True, timeout=10,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return int(done.stdout.split()[0])
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return None


def free_gb(folder: Path) -> float:
    return shutil.disk_usage(folder).free / 1e9


def keep_awake():
    """Ask Windows not to sleep by itself while this program runs. It ends with the program."""
    continuous, system_required = 0x80000000, 0x00000001
    ctypes.windll.kernel32.SetThreadExecutionState(ctypes.c_uint(continuous | system_required))


class Health:
    """Looks every 15 seconds on its own thread, because asking the graphics card can be slow."""

    def __init__(self, folder: Path):
        self.folder = folder
        self.started = time.monotonic()
        self.latest = {}

    def start(self, stopping: threading.Event):
        def work():
            while True:
                self.look()
                if stopping.wait(SAMPLE_SECONDS):
                    return

        threading.Thread(target=work, daemon=True, name="health").start()

    def look(self):
        self.latest = {"gpu_temperature": gpu_temperature(), "disk_free_gb": round(free_gb(self.folder), 1),
                       "battery": battery()}

    def report(self) -> dict:
        return {**self.latest, "computer_uptime": round(computer_uptime()),
                "app_uptime": round(time.monotonic() - self.started)}

    def warnings(self) -> list[str]:
        now, found = self.latest, []
        if now.get("battery") is not None:
            found.append(f"The laptop is running on its battery, {now['battery']}% left. Check the power.")
        if now.get("disk_free_gb") is not None and now["disk_free_gb"] < LOW_DISK_GB:
            found.append(f"The disk is almost full, {now['disk_free_gb']:g} GB left. Make space, or results may not be saved.")
        if (now.get("gpu_temperature") or 0) >= HOT_GPU:
            found.append(f"The graphics card is hot, {now['gpu_temperature']} °C. Keep the laptop open, shaded and ventilated.")
        return found
