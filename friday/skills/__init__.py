"""FRIDAY's deterministic instant skills (no LLM involved)."""

from __future__ import annotations

from friday.skills import (
    apps,
    conversation,
    lock,
    maths,
    media,
    memory,
    notes,
    reminders,
    screenshot,
    system,
    time_date,
    weather,
)
from friday.skills.base import Skill, SkillContext, SkillResult, normalize_utterance


def default_skills() -> list[Skill]:
    """Ordered skill list.  First matching handler wins."""
    return [
        Skill(
            "conversation",
            "Greetings, help, identity, small talk and clearing the chat.",
            ["help", "who are you", "clear the chat", "thanks"],
            conversation.handle_conversation,
            title="Conversation",
        ),
        Skill(
            "reminders",
            "Set, list and cancel spoken reminders.",
            ["remind me to call mam at 6pm", "remind me in 10 minutes to check the oven", "list reminders"],
            reminders.handle_reminders,
            title="Reminders",
        ),
        Skill(
            "notes",
            "Take, read, complete and clear quick notes.",
            ["take a note: buy milk", "remember to ring the plumber", "show my notes"],
            notes.handle_notes,
            title="Notes",
        ),
        Skill(
            "memory",
            "Remember facts about you, recall them, or forget them.",
            ["remember that I like tea", "what do you remember about me", "forget everything"],
            memory.handle_memory,
            title="Memory",
        ),
        Skill(
            "time_date",
            "Tell the local time and date.",
            ["what time is it", "what's the date", "what day is it"],
            time_date.handle_time_date,
            title="Time & Date",
        ),
        Skill(
            "system",
            "Report CPU, memory, disk and battery.",
            ["system status", "cpu usage", "battery"],
            system.handle_system,
            title="System Vitals",
        ),
        Skill(
            "apps",
            "Open whitelisted local apps (Notepad, Calculator, Chrome, Edge, ...).",
            ["open notepad", "open calculator", "launch chrome"],
            apps.handle_apps,
            title="Open Apps",
        ),
        Skill(
            "media",
            "Control volume and media playback keys.",
            ["volume up", "turn it down", "mute", "next track", "pause"],
            media.handle_media,
            title="Media & Volume",
        ),
        Skill(
            "lock",
            "Lock the workstation.",
            ["lock the pc", "lock it"],
            lock.handle_lock,
            title="Lock PC",
        ),
        Skill(
            "screenshot",
            "Take a screenshot (needs optional Pillow).",
            ["take a screenshot"],
            screenshot.handle_screenshot,
            title="Screenshot",
        ),
        Skill(
            "maths",
            "Quick, safe arithmetic without the LLM.",
            ["what's 12 times 7", "calculate 25% of 80", "square root of 144"],
            maths.handle_maths,
            title="Quick Maths",
        ),
        Skill(
            "weather",
            "Online weather forecast via wttr.in (off by default).",
            ["what's the weather", "weather in Cork"],
            weather.handle_weather,
            title="Weather (online)",
        ),
    ]


__all__ = [
    "Skill",
    "SkillContext",
    "SkillResult",
    "default_skills",
    "normalize_utterance",
]
