"""Wake-word detection ("Friday", "Hey Friday", ...).

The wake phrase must be at the start of the utterance.  A small set of common
STT mishearings ("fry day", "freddy") is accepted so the always-listening mode
is practical with local Whisper.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Iterable


@dataclass(slots=True)
class WakeResult:
    triggered: bool
    wake_word: str | None
    command: str


_WAKE_VARIANTS = {
    "friday": r"(?:friday|fry\s*day|freddy|frida)",
}
_GREETING = r"(?:(?:hey|hi|hiya|ok|okay|yo)[\s,]+)?"


def _word_pattern(word: str) -> str:
    cleaned = re.sub(r"[^a-z']", "", word.lower())
    if cleaned in _WAKE_VARIANTS:
        return _WAKE_VARIANTS[cleaned]
    return re.escape(cleaned)


def _phrase_pattern(phrase: str) -> str | None:
    words = [w for w in phrase.lower().split() if re.sub(r"[^a-z']", "", w)]
    if not words:
        return None
    body = r"[\s,.\-]+".join(_word_pattern(w) for w in words)
    first = re.sub(r"[^a-z']", "", words[0])
    if first == "friday":
        body = _GREETING + body
        if len(words) == 1:
            body += r"(?:[\s,]+(?:are\s+you\s+there|you\s+there|are\s+you\s+awake))?"
    return body + r"(?:'s)?"


@lru_cache(maxsize=32)
def _compile(phrases: tuple[str, ...]) -> re.Pattern[str] | None:
    variants: list[str] = []
    for phrase in phrases:
        base = _phrase_pattern(phrase)
        if base:
            variants.append(base)
        # If the configured phrase starts with a greeting ("hey friday"), also
        # register the bare remainder ("friday") so plain "Friday, ..." works.
        words = phrase.lower().split()
        if len(words) > 1 and words[0] in {"hey", "hi", "hiya", "ok", "okay", "yo"}:
            bare = _phrase_pattern(" ".join(words[1:]))
            if bare:
                variants.append(bare)
    if not variants:
        return None
    # Longest first so "friday are you there" wins over "friday".
    variants = sorted(set(variants), key=len, reverse=True)
    return re.compile(
        r"^\s*(?:" + "|".join(variants) + r")(?!\w)[\s,.;:!\-\?]*(.*)$",
        re.IGNORECASE | re.DOTALL,
    )


def parse_wake(text: str, wake_words: Iterable[str]) -> WakeResult:
    """Check whether ``text`` opens with a wake word.

    Returns the remainder (command) with the wake phrase removed.  When the
    wake word isn't present, ``triggered`` is False and ``command`` is the
    original text (trimmed).
    """
    raw = (text or "").strip()
    if not raw:
        return WakeResult(False, None, "")
    phrases = tuple(str(w).strip().lower() for w in wake_words if str(w).strip())
    pattern = _compile(phrases) or _compile(("friday",))
    if pattern is not None:
        m = pattern.match(raw)
        if m:
            command = m.group(1).strip()
            command = re.sub(r"^[\s,.;:!\-\?]+", "", command).strip()
            matched = raw[: m.start(1)] if m.start(1) > 0 else raw
            wake_word = matched.strip(" ,.;:!-") or "friday"
            return WakeResult(True, wake_word, command)
    return WakeResult(False, None, raw)
