"""Voice reminders: "remind me to X in 10 minutes / at 6pm / tomorrow at 9"."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from friday.skills.base import SkillContext, SkillResult
from friday.skills.time_date import format_time

# --------------------------------------------------------------------------
# Trigger patterns
# --------------------------------------------------------------------------
_SET_TRIGGER_RE = re.compile(
    r"^(?:please\s+)?(?:(?:can|could|would|will) you\s+)?"
    r"(?:set (?:up )?(?:a |me )?(?:a )?reminder|remind me|reminder)\b[\s,:\-]*(.*)$"
)
_LIST_RE = re.compile(
    r"^(?:what are my reminders|what(?:'s| is) on my reminders|list (?:my |all )?reminders|"
    r"show (?:me )?(?:my |all )?reminders|any reminders|my reminders|reminders|"
    r"upcoming reminders|what reminders do i have|do i have (?:any )?reminders)$"
)
_CLEAR_ALL_RE = re.compile(
    r"^(?:please\s+)?(?:clear|cancel|delete|remove) (?:all )?(?:of )?(?:my |the )?reminders?(?: please)?$|"
    r"^(?:cancel|clear|delete|remove) all reminders$"
)
_CANCEL_ONE_RE = re.compile(
    r"^(?:please\s+)?(?:cancel|delete|remove) (?:the |my )?reminder (?:about |for |to |regarding )?(.+)$"
)

_MAX_REMINDER_SECONDS = 366 * 86400

# --------------------------------------------------------------------------
# Duration parsing ("in 10 minutes", "for half an hour", "in 1 hour 30 minutes")
# --------------------------------------------------------------------------
_NUMBER_WORDS: dict[str, float] = {
    "a couple of": 2.0, "a couple": 2.0, "couple of": 2.0, "couple": 2.0,
    "forty-five": 45.0, "forty five": 45.0, "half": 0.5,
    "a": 1.0, "an": 1.0, "one": 1.0, "two": 2.0, "three": 3.0, "four": 4.0,
    "five": 5.0, "six": 6.0, "seven": 7.0, "eight": 8.0, "nine": 9.0,
    "ten": 10.0, "eleven": 11.0, "twelve": 12.0, "fifteen": 15.0,
    "twenty": 20.0, "thirty": 30.0, "forty": 40.0, "sixty": 60.0,
}
_NUM = (
    r"(?:\d+(?:\.\d+)?|a couple(?: of)?|couple(?: of)?|forty[-\s]five|half|"
    r"an?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|"
    r"fifteen|twenty|thirty|forty|sixty)"
)
_UNIT = r"(?:seconds?|secs?|minutes?|mins?|hours?|hrs?|days?|s|m|h|d)"
_ITEM = rf"(?:{_NUM})(?:\s+an?)?\s*{_UNIT}\b"
_DURATION_RE = re.compile(rf"\b(?:in|for)\s+({_ITEM}(?:\s*(?:,|and)?\s*{_ITEM})*)", re.IGNORECASE)
_ITEM_RE = re.compile(rf"({_NUM})(?:\s+an?)?\s*({_UNIT})\b", re.IGNORECASE)
_HOUR_AND_HALF_RE = re.compile(
    r"\b(?:in|for)\s+(?:an?|one|1)\s+hours?\s+and\s+a\s+half\b", re.IGNORECASE
)

# --------------------------------------------------------------------------
# Clock-time parsing
# --------------------------------------------------------------------------
_CLOCK_RE = re.compile(
    r"(?<!\w)(?:(?P<at>at\s+|@\s*))?(?P<h>\d{1,2})(?::(?P<m>\d{2}))?\s*"
    r"(?P<ap>a\.?m\.?|p\.?m\.?)?(?:\s*o'?clock)?\b",
    re.IGNORECASE,
)
_QUAL_RE = re.compile(
    r"\b(?:(?P<tom>tomorrow)(?:\s+(?P<tompart>morning|afternoon|evening|night))?"
    r"|(?P<tonight>tonight)"
    r"|(?P<today>today)"
    r"|this\s+(?P<thispart>morning|afternoon|evening))\b",
    re.IGNORECASE,
)
_NAMED_RE = re.compile(r"\b(?:(?P<at>at\s+))?(?P<named>noon|midday|midnight)\b", re.IGNORECASE)

_PART_HOURS = {"morning": 9, "afternoon": 14, "evening": 19, "night": 20}


@dataclass
class WhenResult:
    due: datetime | None = None
    label: str = ""
    spans: list[tuple[int, int]] = field(default_factory=list)
    error: str | None = None
    error_intent: str = ""
    duration_seconds: float | None = None


def _duration_seconds(phrase: str) -> float | None:
    total = 0.0
    matched = False
    for m in _ITEM_RE.finditer(phrase):
        raw_num = re.sub(r"\s+", " ", m.group(1).lower().strip())
        unit = m.group(2).lower()
        if raw_num in _NUMBER_WORDS:
            number = _NUMBER_WORDS[raw_num]
        else:
            try:
                number = float(raw_num)
            except ValueError:
                return None
        if unit.startswith("s"):
            mult = 1.0
        elif unit.startswith("m"):
            mult = 60.0
        elif unit.startswith("h"):
            mult = 3600.0
        else:
            mult = 86400.0
        total += number * mult
        matched = True
    return total if matched else None


def _hours_minutes(hour: int, minute: int) -> tuple[int, int] | None:
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    return hour, minute


def _apply_part_shift(hour: int, part: str | None) -> int:
    if part in ("evening", "night") and 1 <= hour <= 11:
        return hour + 12
    if part == "afternoon" and 1 <= hour <= 6:
        return hour + 12
    return hour


def _abs_label(due: datetime, now: datetime) -> str:
    delta_days = (due.date() - now.date()).days
    if delta_days == 0:
        return f"at {format_time(due)}"
    if delta_days == 1:
        return f"tomorrow at {format_time(due)}"
    return f"on {due.day} {due.strftime('%B')} at {format_time(due)}"


def _humanize_duration(seconds: float) -> str:
    seconds = int(round(seconds))
    if seconds < 60:
        return f"{seconds} second{'s' if seconds != 1 else ''}"
    minutes, sec = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    parts: list[str] = []
    if hours:
        parts.append(f"{hours} hour{'s' if hours != 1 else ''}")
    if minutes:
        parts.append(f"{minutes} minute{'s' if minutes != 1 else ''}")
    if sec and not parts:
        parts.append(f"{sec} second{'s' if sec != 1 else ''}")
    if len(parts) == 2:
        return f"{parts[0]} and {parts[1]}"
    return parts[0] if parts else "0 seconds"


def _passed_error() -> WhenResult:
    return WhenResult(
        error="That time's already passed today, boss. Give me a later time, or say tomorrow.",
        error_intent="reminder_past",
    )


def _parse_clock_candidates(text: str) -> list[tuple[int, int, int, int, str]]:
    """Return valid clock candidates sorted by priority (explicit 'at'/am-pm first)."""
    found: list[tuple[int, int, int, int, int, str]] = []
    for m in _CLOCK_RE.finditer(text):
        has_at = bool(m.group("at"))
        has_ap = bool(m.group("ap"))
        has_colon = m.group("m") is not None
        if not (has_at or has_ap or has_colon):
            continue
        h = int(m.group("h"))
        minute = int(m.group("m")) if has_colon else 0
        ap = (m.group("ap") or "").lower().replace(".", "")
        if ap and not (1 <= h <= 12):
            continue
        checked = _hours_minutes(h, minute)
        if checked is None:
            continue
        priority = 0 if (has_at or has_ap) else 1
        found.append((priority, m.start(), h, minute, ap, m.span()))
    found.sort(key=lambda item: (item[0], item[1]))
    return [(h, minute, 1 if ap == "pm" else (2 if ap == "am" else 0), span[0], span[1])
            for _, _, h, minute, ap, span in found]  # type: ignore[misc]


def _resolve_due(
    hour: int, minute: int, meridiem: int, qualifier, named: str | None, now: datetime
) -> tuple[datetime | None, WhenResult | None]:
    """Compute the due datetime. Returns (due, error_result)."""
    kind = qualifier.group(0).lower() if qualifier else ""
    is_tom = bool(qualifier and qualifier.group("tom"))
    tom_part = qualifier.group("tompart").lower() if qualifier and qualifier.group("tompart") else None
    is_tonight = bool(qualifier and qualifier.group("tonight"))
    is_today = bool(qualifier and qualifier.group("today"))
    this_part = qualifier.group("thispart").lower() if qualifier and qualifier.group("thispart") else None

    # ---- Named times (noon / midday / midnight) --------------------------
    if named:
        base_h = 12 if named in ("noon", "midday") else 0
        day_offset = 1 if is_tom else 0
        if named == "midnight" and (is_tonight or not qualifier):
            day_offset = 1
        cand = datetime.combine(now.date() + timedelta(days=day_offset), datetime.min.time()).replace(hour=base_h)
        if is_today or this_part or (is_tonight and named != "midnight"):
            if cand <= now:
                return None, _passed_error()
        elif not qualifier:
            if cand <= now:
                cand += timedelta(days=1)
        return cand, None

    # ---- Clock times ------------------------------------------------------
    explicit_hour = hour + 12 if (meridiem == 1 and hour < 12) else hour
    if meridiem == 2 and hour == 12:
        explicit_hour = 0

    if is_tom:
        if meridiem:
            h = explicit_hour
        else:
            h = hour if hour <= 12 and tom_part is None else _apply_part_shift(hour, tom_part)
            # "tomorrow at 9" -> 09:00; "tomorrow night at 9" -> 21:00
            if hour > 23:
                return None, _passed_error()
        cand = datetime.combine(now.date() + timedelta(days=1), datetime.min.time()).replace(hour=h, minute=minute)
        return cand, None

    if is_tonight:
        if meridiem:
            h = explicit_hour
        elif hour == 12:
            cand = datetime.combine(now.date() + timedelta(days=1), datetime.min.time()).replace(minute=minute)
            return cand, None
        else:
            h = _apply_part_shift(hour, "night")
        cand = datetime.combine(now.date(), datetime.min.time()).replace(hour=h, minute=minute)
        if cand <= now:
            return None, _passed_error()
        return cand, None

    if is_today or this_part:
        if meridiem:
            h = explicit_hour
        else:
            h = _apply_part_shift(hour, this_part)
            if is_today and h == hour and 1 <= hour <= 11:
                # "today at 6" said in the afternoon means 6 PM if that's still ahead.
                later = datetime.combine(now.date(), datetime.min.time()).replace(hour=hour + 12, minute=minute)
                early = datetime.combine(now.date(), datetime.min.time()).replace(hour=h, minute=minute)
                if early <= now and later > now:
                    h = hour + 12
        cand = datetime.combine(now.date(), datetime.min.time()).replace(hour=h, minute=minute)
        if cand <= now:
            return None, _passed_error()
        return cand, None

    # No qualifier: pick the next upcoming occurrence.
    today = now.date()
    candidates: list[datetime] = []
    if meridiem:
        candidates.append(datetime.combine(today, datetime.min.time()).replace(hour=explicit_hour, minute=minute))
        candidates.append(datetime.combine(today + timedelta(days=1), datetime.min.time()).replace(hour=explicit_hour, minute=minute))
    elif 1 <= hour <= 11:
        for day in (today, today + timedelta(days=1)):
            for h in (hour, hour + 12):
                candidates.append(datetime.combine(day, datetime.min.time()).replace(hour=h, minute=minute))
    elif hour == 12:
        candidates.append(datetime.combine(today, datetime.min.time()).replace(hour=12, minute=minute))
        candidates.append(datetime.combine(today + timedelta(days=1), datetime.min.time()).replace(minute=minute))
        candidates.append(datetime.combine(today + timedelta(days=1), datetime.min.time()).replace(hour=12, minute=minute))
    else:
        for day in (today, today + timedelta(days=1)):
            candidates.append(datetime.combine(day, datetime.min.time()).replace(hour=hour, minute=minute))
    future = sorted(c for c in candidates if c > now)
    if not future:
        return None, _passed_error()
    return future[0], None


def _parse_when(text: str, now: datetime) -> WhenResult | None:
    """Parse a time expression out of ``text`` (lower-cased remainder)."""
    # 1. Durations: "in 10 minutes", "in half an hour", "for 2 hours"
    hm = _HOUR_AND_HALF_RE.search(text)
    if hm:
        seconds = 5400.0
        due = now + timedelta(seconds=seconds)
        return WhenResult(due=due, label=_abs_label(due, now), spans=[hm.span()], duration_seconds=seconds)
    dm = _DURATION_RE.search(text)
    if dm:
        seconds = _duration_seconds(dm.group(1))
        if seconds is not None:
            if seconds <= 0 or seconds > _MAX_REMINDER_SECONDS:
                return WhenResult(
                    error="That's further out than I can keep track of, boss. Try something within a year.",
                    error_intent="reminder_invalid",
                )
            due = now + timedelta(seconds=seconds)
            return WhenResult(due=due, label=_abs_label(due, now), spans=[dm.span()], duration_seconds=seconds)

    qualifier = _QUAL_RE.search(text)
    candidates = _parse_clock_candidates(text)
    named_m = _NAMED_RE.search(text) if not candidates else None
    if named_m is not None and not named_m.group("at") and qualifier is None:
        # Require "at" or a qualifier for bare named times to avoid odd matches.
        named_m = None

    clock = candidates[0] if candidates else None

    if clock is None and named_m is None and qualifier is None:
        return None

    if clock is None and named_m is None:
        # Qualifier only: "tonight", "tomorrow", "tomorrow morning", "this evening"
        assert qualifier is not None
        spans = [qualifier.span()]
        if qualifier.group("tonight"):
            due = datetime.combine(now.date(), datetime.min.time()).replace(hour=20)
            if due <= now:
                return _passed_error()
            return WhenResult(due=due, label=_abs_label(due, now), spans=spans)
        if qualifier.group("tom"):
            part = qualifier.group("tompart").lower() if qualifier.group("tompart") else None
            h = _PART_HOURS.get(part or "", 9)
            due = datetime.combine(now.date() + timedelta(days=1), datetime.min.time()).replace(hour=h)
            return WhenResult(due=due, label=_abs_label(due, now), spans=spans)
        if qualifier.group("thispart"):
            part = qualifier.group("thispart").lower()
            due = datetime.combine(now.date(), datetime.min.time()).replace(hour=_PART_HOURS[part])
            if due <= now:
                return _passed_error()
            return WhenResult(due=due, label=_abs_label(due, now), spans=spans)
        # "today" on its own
        return WhenResult(
            error="Today at what time, boss? Give me a clock time, like 6 PM.",
            error_intent="reminder_missing_time",
        )

    spans: list[tuple[int, int]] = []
    if qualifier is not None:
        spans.append(qualifier.span())
    if clock is not None:
        h, minute, meridiem, start, end = clock
        spans.append((start, end))
        due, err = _resolve_due(h, minute, meridiem, qualifier, None, now)
    else:
        assert named_m is not None
        spans.append(named_m.span())
        due, err = _resolve_due(0, 0, 0, qualifier, named_m.group("named").lower(), now)
    if err is not None:
        return err
    assert due is not None
    return WhenResult(due=due, label=_abs_label(due, now), spans=spans)


# --------------------------------------------------------------------------
# Task text cleanup
# --------------------------------------------------------------------------
_LEADING_FILLER = re.compile(r"^(?:to|for|about|that|at|on|in|by|and|please)\b[\s,:\-]*", re.IGNORECASE)
_TRAILING_PLEASE = re.compile(r"[\s,;:\-]*\bplease$", re.IGNORECASE)
_TRAILING_DANGLING = re.compile(r"\s+(?:at|in|on|for|by|to|about|and)$", re.IGNORECASE)


def _strip_spans(rem: str, spans: list[tuple[int, int]]) -> str:
    chars = list(rem)
    for start, end in spans:
        for i in range(max(0, start), min(end, len(chars))):
            chars[i] = " "
    return re.sub(r"\s+", " ", "".join(chars)).strip()


def _clean_task(rem: str, spans: list[tuple[int, int]]) -> str:
    text = _strip_spans(rem, spans).strip(" ,;:-.")
    for _ in range(4):
        new = _LEADING_FILLER.sub("", text, count=1).strip(" ,;:-")
        if new == text:
            break
        text = new
        if not text:
            break
    text = _TRAILING_PLEASE.sub("", text).strip(" ,;:-")
    text = _TRAILING_DANGLING.sub("", text).strip(" ,;:-")
    return re.sub(r"\s+", " ", text).strip()


def _preposition(leftover: str) -> str:
    head = leftover.strip().lower()
    if re.match(r"^for\s+to\b", head):
        return "to"
    if re.match(r"^(?:about|regarding|for)\b", head):
        return "about"
    if re.match(r"^that\b", head):
        return "that"
    return "to"


# --------------------------------------------------------------------------
# Main handler
# --------------------------------------------------------------------------
def handle_reminders(clean: str, lower: str, ctx: SkillContext) -> SkillResult | None:
    if _LIST_RE.match(lower):
        pending = ctx.db.list_reminders(include_fired=False)
        if not pending:
            return SkillResult("reminders_list", "No reminders pending, boss.", {"reminders": []})
        body = "; ".join(
            f"{i}. {r['text']}, {r['due_label']}" if r.get("due_label") else f"{i}. {r['text']}"
            for i, r in enumerate(pending, start=1)
        )
        lead = "You've one reminder: " if len(pending) == 1 else f"You've {len(pending)} reminders: "
        return SkillResult("reminders_list", f"{lead}{body}.", {"reminders": pending})

    if _CLEAR_ALL_RE.match(lower):
        n = ctx.db.clear_reminders(pending_only=True)
        if n == 0:
            return SkillResult("reminders_clear", "There were no pending reminders to cancel, boss.")
        return SkillResult("reminders_clear", f"Cancelled {n} reminder{'s' if n != 1 else ''}, boss.", {"cancelled": n})

    one = _CANCEL_ONE_RE.match(lower)
    if one:
        query = clean[one.start(1):one.end(1)].strip()
        matches = ctx.db.find_pending_reminders(query)
        if not matches:
            return SkillResult(
                "reminders_cancel",
                "I couldn't find a pending reminder matching that, boss.",
            )
        removed = [r["text"] for r in matches if ctx.db.delete_reminder(r["id"])]
        if len(removed) == 1:
            speech = f"Cancelled the reminder to {removed[0]}, boss."
        else:
            speech = f"Cancelled {len(removed)} reminders, boss."
        return SkillResult("reminders_cancel", speech, {"cancelled": removed})

    m = _SET_TRIGGER_RE.match(lower)
    if not m:
        return None

    rem = clean[m.start(1):].strip()
    if not rem:
        return SkillResult(
            "reminder_missing",
            "What should I remind you about, and when, boss?",
        )

    now = ctx.now()
    parsed = _parse_when(rem.lower(), now)
    if parsed is None:
        # No recognisable time expression. If there's clearly a task, ask for the time.
        task_guess = _clean_task(rem, [])
        if task_guess:
            return SkillResult(
                "reminder_missing_time",
                "When should I remind you, boss? Try 'in ten minutes' or 'at 6 PM'.",
            )
        return SkillResult("reminder_missing", "What should I remind you about, and when, boss?")

    if parsed.error:
        return SkillResult(parsed.error_intent or "reminder_invalid", parsed.error)

    assert parsed.due is not None
    task = _clean_task(rem, parsed.spans)
    if not task:
        return SkillResult(
            "reminder_missing_task",
            "Remind you to do what, boss?",
        )

    prep = _preposition(_strip_spans(rem, parsed.spans))
    record = ctx.db.add_reminder(task, parsed.due.timestamp(), parsed.label)
    if prep == "that":
        speech = f"Right, I'll remind you that {task} {parsed.label}."
    else:
        speech = f"Right, I'll remind you {prep} {task} {parsed.label}."
    if parsed.duration_seconds:
        speech += f" That's in {_humanize_duration(parsed.duration_seconds)}."
    return SkillResult("reminder_set", speech, {"reminder": record})
