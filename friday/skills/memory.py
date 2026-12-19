"""Long-term memories: "remember that ...", "what do you remember ...", "forget ..."."""

from __future__ import annotations

import re

from friday.skills.base import SkillContext, SkillResult

_ADD_RE = re.compile(
    r"^(?:please\s+)?(?:remember|keep in mind|don'?t forget)\b[\s:,]*(?:that\s+)?(.+)$"
)
_ADD_BARE_RE = re.compile(
    r"^(?:please\s+)?(?:remember|keep in mind|don'?t forget)(?:\s+(?:that|this|it|something))?$"
)
# Fragments like "remember what?" aren't facts worth storing.
_ADD_FRAGMENT_RE = re.compile(
    r"^(?:what|when|where|who|whom|whose|which|why|how)(?:\s+(?:again|now|exactly|else|next))?$"
)
_RECALL_ABOUT_RE = re.compile(
    r"^(?:what do you (?:remember|know) about|what have you (?:remembered|got) (?:about|on)|"
    r"what do you have (?:on|about)|tell me what you remember about)\s+(.+)$"
)
_RECALL_ALL_RE = re.compile(
    r"^(?:what do you remember|what do you know about me|what have you remembered|"
    r"what have you got on me|show (?:me )?(?:your |my )?memories|list (?:your |my )?memories|"
    r"read (?:me )?(?:your |my )?memories|my memories|what(?:'s| is) in your memory|"
    r"what do you know about me so far)$"
)
_FORGET_ALL_RE = re.compile(
    r"^(?:forget everything(?: you know)?|forget all(?: of)?(?: (?:that|it|memories|memory))?|"
    r"clear (?:your |the |all )?memor(?:y|ies)|wipe (?:your |the |all )?memory|"
    r"delete all memories)$"
)
_FORGET_ONE_RE = re.compile(
    r"^(?:forget|delete|remove) (?:about |that |what i said about |the memory about |the memory that )?(.+)$"
)

_MAX_SPOKEN = 12


def _recall_all_speech(ctx: SkillContext) -> SkillResult:
    memories = list(reversed(ctx.db.list_memories()))  # chronological for speaking
    if not memories:
        return SkillResult(
            "memory_recall",
            "Nothing saved yet, boss. Say 'remember that...' and I'll hold onto it.",
            {"memories": []},
        )
    shown = memories[:_MAX_SPOKEN]
    extra = len(memories) - len(shown)
    body = "; ".join(m["content"] for m in shown)
    if extra > 0:
        speech = f"Here's what I've got: {body}; and {extra} more in the memory drawer."
    else:
        speech = f"Here's what I've got: {body}."
    return SkillResult("memory_recall", speech, {"memories": memories})


def handle_memory(clean: str, lower: str, ctx: SkillContext) -> SkillResult | None:
    if _RECALL_ALL_RE.match(lower):
        return _recall_all_speech(ctx)

    about = _RECALL_ABOUT_RE.match(lower)
    if about:
        topic = clean[about.start(1):about.end(1)].strip(" ?.!")
        if topic.lower() in {"me", "myself", "me?"}:
            return _recall_all_speech(ctx)
        matches = ctx.db.search_memories(topic, limit=5)
        if not matches:
            return SkillResult(
                "memory_recall",
                f"I don't have anything on {topic}, boss.",
                {"topic": topic, "memories": []},
            )
        body = "; ".join(m["content"] for m in matches)
        return SkillResult(
            "memory_recall",
            f"Here's what I remember about {topic}: {body}.",
            {"topic": topic, "memories": matches},
        )

    if _FORGET_ALL_RE.match(lower):
        n = ctx.db.clear_memories()
        if n == 0:
            return SkillResult("memory_forget", "There was nothing stored anyway, boss.")
        return SkillResult("memory_forget", "Memory wiped, boss.", {"forgotten": n})

    forget = _FORGET_ONE_RE.match(lower)
    if forget:
        query = clean[forget.start(1):forget.end(1)].strip(" ?.!")
        removed = ctx.db.forget_matching(query)
        if not removed:
            return SkillResult("memory_forget", "I didn't have anything matching that, boss.")
        body = "; ".join(removed)
        return SkillResult("memory_forget", f"Forgotten, boss: {body}.", {"forgotten": removed})

    if _ADD_BARE_RE.match(lower):
        return SkillResult("memory_missing", "Remember what, boss?")

    add = _ADD_RE.match(lower)
    if add:
        content = clean[add.start(1):add.end(1)].strip().strip(" .")
        content = re.sub(r"^(?:that|this)\s+", "", content, flags=re.IGNORECASE).strip()
        low = content.lower().strip(" ?.!")
        if not low or low in {"that", "this", "it"} or _ADD_FRAGMENT_RE.match(low):
            return SkillResult("memory_missing", "Remember what, boss?")
        record = ctx.db.add_memory(content)
        if record.get("duplicate"):
            return SkillResult("memory_add", "I've already got that one, boss.", {"memory": record})
        return SkillResult("memory_add", "Got it, boss. I'll remember that.", {"memory": record})

    return None
