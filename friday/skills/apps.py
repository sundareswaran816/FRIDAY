"""Open whitelisted local apps by voice ("open notepad", "fire up chrome").

Only known aliases are handled here; anything else falls through to the LLM so
F.R.I.D.A.Y. never executes arbitrary shell text.
"""

from __future__ import annotations

import re

from friday.skills.base import SkillContext, SkillResult

APP_ALIASES: dict[str, str] = {
    # notepad
    "notepad": "notepad", "note pad": "notepad",
    # calculator
    "calculator": "calculator", "calc": "calculator", "the calculator": "calculator",
    # paint
    "paint": "paint", "ms paint": "paint", "mspaint": "paint",
    # file explorer
    "file explorer": "explorer", "explorer": "explorer", "files": "explorer",
    "my files": "explorer", "file manager": "explorer", "windows explorer": "explorer",
    # terminals
    "terminal": "terminal", "windows terminal": "terminal", "powershell": "terminal",
    "power shell": "terminal", "pwsh": "terminal",
    "command prompt": "cmd", "cmd": "cmd", "command line": "cmd",
    # system tools
    "task manager": "taskmgr", "taskmgr": "taskmgr",
    "control panel": "controlpanel",
    "settings": "settings", "windows settings": "settings", "pc settings": "settings",
    # browsers / media
    "chrome": "chrome", "google chrome": "chrome",
    "edge": "edge", "microsoft edge": "edge", "ms edge": "edge",
    "spotify": "spotify",
    "camera": "camera", "the camera": "camera",
}

APP_LABELS: dict[str, str] = {
    "notepad": "Notepad",
    "calculator": "Calculator",
    "paint": "Paint",
    "explorer": "File Explorer",
    "terminal": "the terminal",
    "cmd": "Command Prompt",
    "taskmgr": "Task Manager",
    "controlpanel": "Control Panel",
    "settings": "Settings",
    "chrome": "Chrome",
    "edge": "Microsoft Edge",
    "spotify": "Spotify",
    "camera": "Camera",
}

_OPEN_RE = re.compile(
    r"^(?:please\s+)?(?:(?:can|could|would|will) you\s+)?"
    r"(?:open|launch|start|fire up|bring up|pull up)\s+"
    r"(?:up\s+)?(?:the\s+|my\s+)?(.+)$"
)


def resolve_alias(phrase: str) -> str | None:
    phrase = re.sub(r"\s+", " ", phrase.lower()).strip()
    for suffix in (" please", " for me", " please"):
        if phrase.endswith(suffix):
            phrase = phrase[: -len(suffix)].strip()
    phrase = re.sub(r"^(?:the|my)\s+", "", phrase)
    return APP_ALIASES.get(phrase)


def handle_apps(clean: str, lower: str, ctx: SkillContext) -> SkillResult | None:
    m = _OPEN_RE.match(lower)
    if not m:
        return None
    phrase = clean[m.start(1):m.end(1)]
    key = resolve_alias(phrase)
    if key is None:
        return None  # Not a whitelisted app: let the LLM answer.
    label = APP_LABELS.get(key, key.title())
    if ctx.open_app is None:
        return SkillResult("app_open", "Opening apps isn't wired up on this machine, boss.", {"app": key, "ok": False})
    try:
        error = ctx.open_app(key)
    except Exception:
        error = f"{label} wouldn't start, boss."
    if error:
        return SkillResult("app_open", error, {"app": key, "ok": False})
    return SkillResult("app_open", f"Opening {label}.", {"app": key, "ok": True})
