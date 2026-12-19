"""Real, side-effecting action implementations (Windows desktop).

Everything is deterministic and whitelisted.  Tests never call these directly:
they inject fakes into ``SkillContext`` instead.
"""

from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
import time
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

from friday.config import Config
from friday.db import Database
from friday.skills.apps import APP_LABELS
from friday.skills.base import SkillContext

# ---------------------------------------------------------------------------
# Media keys (Windows virtual-key codes)
# ---------------------------------------------------------------------------
_MEDIA_VK = {
    "volume_up": 0xAF,
    "volume_down": 0xAE,
    "mute": 0xAD,
    "play_pause": 0xB3,
    "next": 0xB0,
    "previous": 0xB1,
    "stop": 0xB2,
}
_KEYEVENTF_KEYUP = 0x0002


def press_media_key(key: str, presses: int = 1) -> None:
    if os.name != "nt":
        raise RuntimeError("Media keys are only wired up on Windows, boss.")
    vk = _MEDIA_VK.get(key)
    if vk is None:
        raise RuntimeError("I don't know that media key, boss.")
    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    for _ in range(max(1, int(presses))):
        user32.keybd_event(vk, 0, 0, 0)
        user32.keybd_event(vk, 0, _KEYEVENTF_KEYUP, 0)
        time.sleep(0.03)


def lock_workstation() -> None:
    if os.name != "nt":
        raise RuntimeError("Locking the workstation is only wired up on Windows, boss.")
    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    if not user32.LockWorkStation():
        raise RuntimeError("Windows wouldn't lock the workstation, boss.")


# ---------------------------------------------------------------------------
# Whitelisted app launcher
# ---------------------------------------------------------------------------
_URI_APPS: dict[str, str] = {
    "settings": "ms-settings:",
    "spotify": "spotify:",
    "camera": "microsoft.windows.camera:",
}

_EXE_CANDIDATES: dict[str, list[str]] = {
    "notepad": [r"%SystemRoot%\System32\notepad.exe"],
    "calculator": [r"%SystemRoot%\System32\calc.exe"],
    "paint": [r"%SystemRoot%\System32\mspaint.exe"],
    "explorer": [r"%SystemRoot%\explorer.exe"],
    "terminal": [r"%SystemRoot%\System32\wt.exe", r"%LOCALAPPDATA%\Microsoft\WindowsApps\wt.exe"],
    "cmd": [r"%SystemRoot%\System32\cmd.exe"],
    "taskmgr": [r"%SystemRoot%\System32\Taskmgr.exe"],
    "controlpanel": [r"%SystemRoot%\System32\control.exe"],
    "chrome": [
        r"%ProgramFiles%\Google\Chrome\Application\chrome.exe",
        r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe",
        r"%LocalAppData%\Google\Chrome\Application\chrome.exe",
    ],
    "edge": [
        r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe",
        r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe",
    ],
}

_WHICH_FALLBACKS: dict[str, list[str]] = {
    "notepad": ["notepad.exe"],
    "calculator": ["calc.exe"],
    "terminal": ["wt.exe", "wt", "powershell.exe"],
    "chrome": ["chrome.exe"],
    "edge": ["msedge.exe"],
}


def _resolve_exe(key: str) -> str | None:
    for candidate in _EXE_CANDIDATES.get(key, []):
        expanded = os.path.expandvars(candidate)
        if "%" in expanded:
            continue
        if Path(expanded).exists():
            return expanded
    for name in _WHICH_FALLBACKS.get(key, []):
        found = shutil.which(name)
        if found:
            return found
    return None


def launch_app(key: str) -> str | None:
    """Launch a whitelisted app. Returns an error message or None on success."""
    if os.name != "nt":
        return "Opening apps is only wired up on Windows, boss."
    label = APP_LABELS.get(key, key.title())
    try:
        if key in _URI_APPS:
            os.startfile(_URI_APPS[key])  # type: ignore[attr-defined]
            return None
        exe = _resolve_exe(key)
        if not exe:
            return f"I couldn't find {label}, boss — it doesn't seem to be installed."
        subprocess.Popen([exe], close_fds=True)
        return None
    except OSError:
        return f"{label} wouldn't start, boss."


# ---------------------------------------------------------------------------
# Screenshot (optional Pillow)
# ---------------------------------------------------------------------------
def take_screenshot(save_dir: Path) -> str:
    try:
        from PIL import ImageGrab  # type: ignore[import-not-found]
    except Exception as exc:
        raise RuntimeError("Screenshots need Pillow, boss. Install it with: uv pip install pillow") from exc
    save_dir.mkdir(parents=True, exist_ok=True)
    try:
        try:
            image = ImageGrab.grab(all_screens=True)
        except TypeError:
            image = ImageGrab.grab()
    except Exception as exc:
        raise RuntimeError("I couldn't grab the screen, boss") from exc
    path = save_dir / f"friday-{datetime.now():%Y%m%d-%H%M%S}.png"
    image.save(path)
    return str(path)


# ---------------------------------------------------------------------------
# Weather (online, wttr.in JSON)
# ---------------------------------------------------------------------------
def fetch_weather(city: str, timeout: float = 6.0) -> dict[str, Any]:
    url = f"https://wttr.in/{quote(city)}?format=j1"
    headers = {"User-Agent": "FRIDAY-local-assistant/0.1"}
    with httpx.Client(timeout=timeout, headers=headers) as client:
        response = client.get(url)
        response.raise_for_status()
        payload = response.json()
    current = (payload.get("current_condition") or [{}])[0]
    place = city
    try:
        area = payload["nearest_area"][0]["areaName"][0]["value"]
        if area:
            place = area
    except Exception:
        pass
    description = ""
    try:
        description = current["weatherDesc"][0]["value"].strip().lower()
    except Exception:
        pass

    def _num(name: str) -> int | None:
        try:
            return int(round(float(current.get(name))))
        except Exception:
            return None

    return {
        "requested": city,
        "city": place,
        "temp_c": _num("temp_C"),
        "feels_c": _num("FeelsLikeC"),
        "humidity": _num("humidity"),
        "wind_kmph": _num("windspeedKmph"),
        "description": description,
    }


# ---------------------------------------------------------------------------
# Context factory
# ---------------------------------------------------------------------------
def make_skill_context(config: Config, db: Database, **overrides: Any) -> SkillContext:
    screenshot_dir = config.data_dir / "screenshots"
    kwargs: dict[str, Any] = {
        "config": config,
        "db": db,
        "open_app": launch_app,
        "media_press": press_media_key,
        "lock_workstation": lock_workstation,
        "take_screenshot": lambda: take_screenshot(screenshot_dir),
        "fetch_weather": lambda city: fetch_weather(
            city, timeout=config.skills.weather_timeout_seconds
        ),
    }
    kwargs.update(overrides)
    return SkillContext(**kwargs)
