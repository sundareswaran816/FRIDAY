"""Deterministic skill router: runs instant commands before any LLM call."""

from __future__ import annotations

import logging

from friday.skills import Skill, SkillContext, SkillResult, default_skills, normalize_utterance

logger = logging.getLogger("friday.router")


class SkillRouter:
    def __init__(self, skills: list[Skill] | None = None):
        self.skills: list[Skill] = list(skills) if skills is not None else default_skills()

    def handle(self, raw_text: str, ctx: SkillContext) -> SkillResult | None:
        """Return a SkillResult when an instant skill matches, else None."""
        _clean, lower = normalize_utterance(raw_text)
        if not lower:
            return None
        for skill in self.skills:
            try:
                result = skill.handler(_clean, lower, ctx)
            except Exception:
                logger.exception("Skill '%s' crashed while handling %r", skill.name, raw_text)
                return SkillResult(
                    intent=f"{skill.name}_error",
                    speech="Sorry, boss — that didn't work.",
                )
            if result is not None:
                return result
        return None

    def catalog(self) -> list[dict]:
        return [
            {
                "name": s.name,
                "title": s.title,
                "description": s.description,
                "examples": list(s.examples),
            }
            for s in self.skills
        ]
