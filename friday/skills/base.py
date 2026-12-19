"""Shared types for F.R.I.D.A.Y.'s deterministic skill router."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable

from friday.config import Config
from friday.db import Database


@dataclass(slots=True)
class SkillResult:
    """Outcome of a matched instant skill."""

    intent: str
    speech: str
    data: dict[str, Any] = field(default_factory=dict)
    action: str | None = None  # e.g. "clear_history" (handled by the server)


@dataclass
class SkillContext:
    """Everything a skill may touch.  Action callbacks are injectable for tests."""

    config: Config
    db: Database
    now_fn: Callable[[], datetime] = datetime.now
    open_app: Callable[[str], str | None] | None = None
    media_press: Callable[[str, int], None] | None = None
    lock_workstation: Callable[[], None] | None = None
    take_screenshot: Callable[[], str] | None = None
    fetch_weather: Callable[[str], dict[str, Any]] | None = None

    def now(self) -> datetime:
        return self.now_fn()


SkillHandler = Callable[[str, str, SkillContext], SkillResult | None]


@dataclass(slots=True)
class Skill:
    name: str
    description: str
    examples: list[str]
    handler: SkillHandler
    title: str = ""

    def __post_init__(self) -> None:
        if not self.title:
            self.title = self.name.replace("_", " ").title()


_WAKE_PREFIX = re.compile(
    r"^\s*(?:(?:hey|hi|ok|okay|yo)\s+)?friday\b[\s,:\-]*", re.IGNORECASE
)
_WHITESPACE = re.compile(r"\s+")


def normalize_utterance(raw: str) -> tuple[str, str]:
    """Return ``(clean, lower)`` for a raw utterance.

    ``clean`` keeps the user's casing (for notes/reminders) after removing a
    leading wake word and collapsing whitespace.  ``lower`` is the same string
    lower-cased, so character offsets line up between the two.
    """
    if not raw:
        return "", ""
    text = raw.replace("\u2019", "'").replace("\u2018", "'")
    text = text.replace("\u201c", '"').replace("\u201d", '"')
    text = _WHITESPACE.sub(" ", text).strip()
    # Remove leading wake word ("Friday, ..." / "Hey Friday ...").
    text = _WAKE_PREFIX.sub("", text, count=1).strip()
    # Trim trailing sentence punctuation (keep math/percent/time characters).
    text = text.rstrip(" ?!.,;:").lstrip(" ,;:")
    clean = _WHITESPACE.sub(" ", text).strip()
    return clean, clean.lower()
