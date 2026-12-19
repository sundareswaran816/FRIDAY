"""Instant conversational replies: greetings, help, identity, clear chat."""

from __future__ import annotations

import re

from friday.persona import WELCOME  # noqa: F401  (re-exported for convenience)
from friday.skills.base import SkillContext, SkillResult

_CLEAR_RE = re.compile(
    r"^(?:please\s+)?(?:clear|reset|wipe)\s+(?:the\s+|our\s+|this\s+)?"
    r"(?:chat|conversation|history|messages)(?:\s+history)?$"
    r"|^(?:new|fresh|start a new|start over|restart)\s+(?:chat|conversation)$"
    r"|^start over$"
)
_NEVER_MIND_RE = re.compile(
    r"^(?:never\s?mind|forget it|forget that|forget about it|no matter|no worries)$"
)
_SORRY_RE = re.compile(r"^(?:sorry|my bad|apologies|sorry about that)$")
_HELP_RE = re.compile(
    r"^(?:help|commands|what can i (?:say|ask|do)|what can you do|what are your (?:commands|skills)|"
    r"show (?:me )?(?:your )?(?:commands|skills|capabilities)|list (?:your )?(?:commands|skills)|"
    r"your skills|capabilities)$"
)
_WHO_RE = re.compile(
    r"^(?:who are you|what are you|what(?:'s| is) your name|whats your name|"
    r"introduce yourself|tell me about yourself|what are you supposed to be)$"
)
_HOW_ARE_YOU_RE = re.compile(
    r"^(?:how are you(?: doing)?|how(?:'s| is) it going|how are things|how(?:'s| is) the craic|"
    r"what(?:'s| is) the craic|how have you been|you (?:ok|okay|alright)|"
    r"how(?:'s| is) your day(?: going)?|how do you feel)$"
)
_GREETING_RE = re.compile(
    r"^(?:hi|hello|hey|hiya|howdy|hey there|hi there|hello there|"
    r"good (?:morning|afternoon|evening)|morning|afternoon|evening)$"
)
_THANKS_RE = re.compile(
    r"^(?:thanks|thank you|thanks a lot|thanks very much|thank you very much|thanks a million|"
    r"cheers|nice one|lovely thanks|grand thanks|thanks friday|thank you friday)$"
)
_BYE_RE = re.compile(
    r"^(?:bye|bye bye|goodbye|good bye|cheerio|see you|see ya|see you later|see you around|"
    r"good night|goodnight|that(?:'s| is) all|i(?:'m| am) done|we(?:'re| are) done|that(?:'s| is) everything)$"
)


def _help_text(ctx: SkillContext) -> str:
    if ctx.config.skills.online:
        tail = "Weather is switched on as well."
    else:
        tail = "Weather is online-only, so it stays off while we're offline."
    return (
        "Right, here's the short list, boss. I can tell the time and date; set, list and cancel "
        "reminders; take notes; remember facts about you; report CPU, memory, disk and battery; "
        "open a few whitelisted apps; control volume and media playback; lock the PC; grab a "
        "screenshot; and do quick maths. Anything past that comes from my local brain. " + tail
    )


def handle_conversation(clean: str, lower: str, ctx: SkillContext) -> SkillResult | None:
    if _CLEAR_RE.match(lower):
        ctx.db.clear_history()
        return SkillResult("clear_chat", "Clean slate, boss.", action="clear_history")

    if _NEVER_MIND_RE.match(lower):
        return SkillResult("smalltalk", "No bother.")

    if _SORRY_RE.match(lower):
        return SkillResult("smalltalk", "No bother at all, boss.")

    if _HELP_RE.match(lower):
        return SkillResult("help", _help_text(ctx))

    if _WHO_RE.match(lower):
        return SkillResult(
            "identity",
            "I'm F.R.I.D.A.Y. — Female Replacement Intelligent Digital Assistant Youth. "
            "Local, private, and at your service, boss.",
        )

    if _HOW_ARE_YOU_RE.match(lower):
        return SkillResult(
            "smalltalk",
            "Grand altogether, boss. Systems are ticking over nicely. What do you need?",
        )

    if _GREETING_RE.match(lower):
        hour = ctx.now().hour
        if hour < 12:
            part = "Morning"
        elif hour < 18:
            part = "Afternoon"
        else:
            part = "Evening"
        return SkillResult("greeting", f"{part}, boss. What do you need?")

    if _THANKS_RE.match(lower):
        return SkillResult("smalltalk", "Any time, boss.")

    if _BYE_RE.match(lower):
        return SkillResult("smalltalk", "I'll be here, boss. Mind yourself.")

    return None


def handle(clean: str, lower: str, ctx: SkillContext) -> SkillResult | None:
    return handle_conversation(clean, lower, ctx)
