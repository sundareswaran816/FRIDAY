"""Lock the workstation by voice."""

from __future__ import annotations

import re

from friday.skills.base import SkillContext, SkillResult

_LOCK_RE = re.compile(
    r"^(?:please\s+)?(?:(?:can|could|would|will) you\s+)?"
    r"(?:lock(?: (?:the|my))?(?: (?:pc|computer|workstation|screen|machine|windows|system))?(?: for me)?|"
    r"lock it(?: up)?)(?: please)?$"
)


def handle_lock(clean: str, lower: str, ctx: SkillContext) -> SkillResult | None:
    if not _LOCK_RE.match(lower):
        return None
    if ctx.lock_workstation is None:
        return SkillResult("lock", "Locking isn't wired up on this machine, boss.", {"ok": False})
    try:
        ctx.lock_workstation()
    except Exception as exc:
        message = str(exc).strip() or "I couldn't lock the workstation, boss."
        return SkillResult("lock", message, {"ok": False})
    return SkillResult("lock", "Locking up, boss.", {"ok": True})
