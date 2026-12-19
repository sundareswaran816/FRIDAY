"""Optional online weather skill (wttr.in) - disabled by default.

When ``[skills].online`` is false F.R.I.D.A.Y. answers deterministic offline
explanations instead of touching the network.  When enabled, the injected
``fetch_weather`` callable does the HTTP request.
"""

from __future__ import annotations

import re

from friday.skills.base import SkillContext, SkillResult

_WEATHER_INTENT_RE = re.compile(
    r"^(?:what(?:'s| is)?\s+(?:the\s+)?(?:weather|forecast)\b.*|"
    r"how(?:'s| is)\s+the\s+weather\b.*|"
    r"(?:weather|forecast)\b.*|"
    r"(?:will it|is it going to|is it)\s+rain(?:ing)?\b.*)$"
)
_CITY_IN_RE = re.compile(r"\b(?:in|for|at)\s+([a-z][a-z .'\-]{1,40})$")
_TRAILING_TAIL_RE = re.compile(
    r"\s+(?:today|tonight|tomorrow|right now|at the moment|this week|this weekend|please)\s*$"
)


def extract_city(lower: str) -> str | None:
    if not _WEATHER_INTENT_RE.match(lower):
        return None
    text = _TRAILING_TAIL_RE.sub("", lower).strip(" ?.!")
    # "what's the weather like in cork" / "weather for dublin tomorrow"
    m = None
    for candidate in re.finditer(r"\b(?:in|for|at)\s+([a-z][a-z .'\-]{1,40})$", text):
        m = candidate
    if m:
        city = m.group(1).strip(" ?.!")
        city = _TRAILING_TAIL_RE.sub("", " " + city).strip()
        if city and city not in {"the", "my", "here"}:
            return city
    return None


def _speech(city: str, data: dict) -> str:
    temp = data.get("temp_c")
    feels = data.get("feels_c")
    desc = (data.get("description") or "").strip()
    humidity = data.get("humidity")
    if temp is None:
        raise ValueError("weather response missing temperature")
    parts = [f"In {city} it's {temp} degrees"]
    if feels is not None and feels != temp:
        parts.append(f"feels like {feels}")
    if desc:
        parts.append(desc)
    if humidity is not None:
        parts.append(f"humidity {humidity} percent")
    return ", ".join(parts) + "."


def handle_weather(clean: str, lower: str, ctx: SkillContext) -> SkillResult | None:
    if not _WEATHER_INTENT_RE.match(lower):
        return None
    city = extract_city(lower) or ctx.config.skills.weather_city
    if not ctx.config.skills.online:
        return SkillResult(
            "weather_offline",
            "Weather's switched off, boss — we're in offline mode. "
            "Flip skills.online in the config if you want forecasts.",
            {"online": False, "city": city},
        )
    if ctx.fetch_weather is None:
        return SkillResult("weather", "I don't have a weather source wired up, boss.", {"ok": False})
    try:
        raw = ctx.fetch_weather(city)
        data = dict(raw)
        place = data.get("city") or city.title()
        speech = _speech(place.title() if place.islower() else place, data)
    except Exception:
        return SkillResult(
            "weather",
            "I couldn't reach the weather service, boss. Check the connection and try again.",
            {"ok": False, "city": city},
        )
    return SkillResult("weather", speech, {"ok": True, "city": place, "weather": data})
