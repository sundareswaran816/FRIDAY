"""Take a screenshot (uses optional Pillow via the injected action)."""

from __future__ import annotations

import re
from pathlib import Path

from friday.skills.base import SkillContext, SkillResult

_SHOT_RE = re.compile(
    r"^(?:please\s+)?(?:(?:can|could|would|will) you\s+)?"
    r"(?:take|grab|capture|snap) (?:a )?screenshot(?: of (?:the )?(?:screen|desktop))?(?: for me)?(?: please)?$"
)


def handle_screenshot(clean: str, lower: str, ctx: SkillContext) -> SkillResult | None:
    if not _SHOT_RE.match(lower):
        return None
    if ctx.take_screenshot is None:
        return SkillResult("screenshot", "Screenshots aren't wired up on this machine, boss.", {"ok": False})
    try:
        saved = ctx.take_screenshot()
    except Exception as exc:
        message = str(exc).strip() or "The screenshot didn't work, boss."
        if not message.endswith((".", "!", "?")):
            message += "."
        return SkillResult("screenshot", message, {"ok": False})
    name = Path(saved).name
    return SkillResult(
        "screenshot",
        f"Saved it, boss — {name} in your screenshots folder.",
        {"ok": True, "path": str(saved)},
    )
