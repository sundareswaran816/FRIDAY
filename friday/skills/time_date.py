"""Instant time and date answers."""

from __future__ import annotations

import re

from friday.skills.base import SkillContext, SkillResult

_BOTH_RE = re.compile(
    r"^(?:what(?:'s| is)? (?:the )?(?:time and date|date and time)|"
    r"tell me (?:the )?(?:time and date|date and time))$"
)
_TIME_RE = re.compile(
    r"^(?:what(?:'s| is)? (?:the )?time(?: is it)?(?: now| right now)?|"
    r"what time is it(?: now| right now)?|tell me (?:the )?time|"
    r"time(?: please)?|current time|got the time|have you got the time)$"
)
_DATE_RE = re.compile(
    r"^(?:what(?:'s| is)? (?:the |today(?:'s| is) )?(?:date|day)(?: is it| today)?|"
    r"what day is it(?: today)?|what(?:'s| is) today(?:'s| is)? (?:date|day)|"
    r"today(?:'s| is) (?:date|day)|tell me (?:the |today(?:'s| is) )?(?:date|day)|"
    r"date(?: please)?|day(?: please)?)$"
)


def format_time(dt) -> str:
    hour = dt.hour % 12 or 12
    suffix = "AM" if dt.hour < 12 else "PM"
    return f"{hour}:{dt.minute:02d} {suffix}"


def format_date(dt) -> str:
    return f"{dt.strftime('%A')}, {dt.day} {dt.strftime('%B %Y')}"


def handle_time_date(clean: str, lower: str, ctx: SkillContext) -> SkillResult | None:
    if _BOTH_RE.match(lower):
        now = ctx.now()
        return SkillResult(
            "time_date",
            f"It's {format_time(now)} on {format_date(now)}.",
            {"time": format_time(now), "date": format_date(now)},
        )
    if _TIME_RE.match(lower):
        now = ctx.now()
        return SkillResult("time", f"It's {format_time(now)}.", {"time": format_time(now)})
    if _DATE_RE.match(lower):
        now = ctx.now()
        return SkillResult("date", f"It's {format_date(now)}.", {"date": format_date(now)})
    return None
