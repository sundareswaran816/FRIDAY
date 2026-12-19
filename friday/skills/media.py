"""Volume and media transport controls via injected key presses."""

from __future__ import annotations

import re

from friday.skills.base import SkillContext, SkillResult

# (key, presses, reply)
_COMMANDS: list[tuple[re.Pattern[str], str, int, str]] = [
    (
        re.compile(
            r"^(?:(?:can|could|would|will) you\s+)?(?:please\s+)?"
            r"(?:turn (?:the )?(?:volume|sound|it|music) up|volume up|turn it up|"
            r"louder|increase (?:the )?volume|sound up|pump (?:it|the volume) up|"
            r"turn (?:the )?music up)(?: a bit| a little| slightly)?(?: please)?$"
        ),
        "volume_up", 4, "Turning it up.",
    ),
    (
        re.compile(
            r"^(?:(?:can|could|would|will) you\s+)?(?:please\s+)?"
            r"(?:turn (?:the )?(?:volume|sound|it|music) down|volume down|turn it down|"
            r"quieter|lower (?:the )?volume|decrease (?:the )?volume|sound down|"
            r"turn (?:the )?music down)(?: a bit| a little| slightly)?(?: please)?$"
        ),
        "volume_down", 4, "Turning it down.",
    ),
    (
        re.compile(
            r"^(?:please\s+)?(?:mute|mute (?:it|the (?:sound|volume|audio|music|speakers|pc))|"
            r"turn (?:the )?(?:sound|volume|audio) off|silence)(?: please)?$"
        ),
        "mute", 1, "Muted.",
    ),
    (
        re.compile(
            r"^(?:please\s+)?(?:unmute|unmute (?:it|the (?:sound|volume|audio))|"
            r"turn (?:the )?(?:sound|volume|audio) back on)(?: please)?$"
        ),
        "mute", 1, "Sound's back on.",
    ),
    (
        re.compile(
            r"^(?:please\s+)?(?:(?:pause|resume|unpause)(?: (?:the )?(?:music|song|audio|media|playback|video))?|"
            r"play(?: (?:the )?music)?|pause it|resume it|play it)(?: please)?$"
        ),
        "play_pause", 1, "Done.",
    ),
    (
        re.compile(
            r"^(?:please\s+)?(?:next(?: (?:track|song))?|skip(?: (?:this )?(?:track|song))?|"
            r"skip it|next one)(?: please)?$"
        ),
        "next", 1, "Next track.",
    ),
    (
        re.compile(
            r"^(?:please\s+)?(?:previous(?: (?:track|song))?|prev|go back(?: a (?:track|song))?|"
            r"last (?:track|song)|previous one)(?: please)?$"
        ),
        "previous", 1, "Previous track.",
    ),
]


def handle_media(clean: str, lower: str, ctx: SkillContext) -> SkillResult | None:
    for pattern, key, presses, reply in _COMMANDS:
        if not pattern.match(lower):
            continue
        if ctx.media_press is None:
            return SkillResult(
                "media", "Media keys aren't wired up on this machine, boss.", {"key": key, "ok": False}
            )
        try:
            ctx.media_press(key, presses)
        except Exception as exc:
            message = str(exc).strip() or "The media keys aren't responding, boss."
            return SkillResult("media", message, {"key": key, "ok": False})
        return SkillResult("media", reply, {"key": key, "ok": True})
    return None
