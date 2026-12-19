"""Quick notes: capture, list, complete, delete.

Triggers include "take a note ...", "note down ...", "write down ..." and
"remember to ..." (the last one is stored as a note, not a long-term memory).
"""

from __future__ import annotations

import re

from friday.skills.base import SkillContext, SkillResult

_ADD_PATTERNS = [
    re.compile(
        r"^(?:please\s+)?(?:(?:can|could|would|will) you\s+)?"
        r"(?:take|make|write|jot down|note down|add)\s+(?:a\s+|me\s+)?note"
        r"(?:\s+(?:that|saying|to)\b)?[\s:,\-]+(.+)$"
    ),
    re.compile(r"^(?:note(?:\s+(?:that|down))?|jot down|write down)\s+(.+)$"),
    re.compile(r"^remember to\s+(.+)$"),
]
_LIST_RE = re.compile(
    r"^(?:what are my notes|show (?:me )?(?:all )?(?:my |the )?notes|list (?:my |all )?notes|"
    r"read (?:me )?(?:my |the )?notes|my notes|notes|what(?:'s| is) on my notes|"
    r"any notes|what notes do i have|check (?:my )?notes)$"
)
_CLEAR_RE = re.compile(
    r"^(?:clear|delete|remove|wipe) (?:all )?(?:of )?(?:my |the )?notes(?: please)?$"
)
_DONE_RE = re.compile(
    r"^(?:mark )?note (\d+) (?:as )?(?:done|complete|completed|finished)$"
)
_DELETE_RE = re.compile(r"^(?:delete|remove) note (\d+)$")


def _added_note(clean: str, match: re.Match, ctx: SkillContext) -> SkillResult:
    content = clean[match.start(1):match.end(1)].strip().strip(" .")
    if not content:
        return SkillResult("note_missing", "What should the note say, boss?")
    # A leading "to " from "note to call X" reads better removed.
    content = re.sub(r"^to\s+", "", content, flags=re.IGNORECASE).strip()
    if not content:
        return SkillResult("note_missing", "What should the note say, boss?")
    note = ctx.db.add_note(content)
    return SkillResult("note_add", f"Noted, boss: {content}.", {"note": note})


def handle_notes(clean: str, lower: str, ctx: SkillContext) -> SkillResult | None:
    if _LIST_RE.match(lower):
        notes = ctx.db.list_notes(include_done=False)
        if not notes:
            return SkillResult("notes_list", "Your notes list is empty, boss.", {"notes": []})
        if len(notes) == 1:
            n = notes[0]
            return SkillResult("notes_list", f"You've one note. Note {n['id']}: {n['content']}.", {"notes": notes})
        body = " ".join(f"Note {n['id']}: {n['content']}." for n in notes)
        return SkillResult("notes_list", f"You've {len(notes)} notes. {body}", {"notes": notes})

    if _CLEAR_RE.match(lower):
        n = ctx.db.clear_notes(done_only=False)
        if n == 0:
            return SkillResult("notes_clear", "Your notes were already empty, boss.")
        return SkillResult("notes_clear", f"Cleared {n} note{'s' if n != 1 else ''}, boss.", {"cleared": n})

    done = _DONE_RE.match(lower)
    if done:
        note_id = int(done.group(1))
        if ctx.db.complete_note(note_id, True):
            return SkillResult("note_done", f"Note {note_id} marked as done, boss.", {"note_id": note_id})
        return SkillResult("note_done", f"I don't have a note numbered {note_id}, boss.")

    delete = _DELETE_RE.match(lower)
    if delete:
        note_id = int(delete.group(1))
        if ctx.db.delete_note(note_id):
            return SkillResult("note_delete", f"Deleted note {note_id}, boss.", {"note_id": note_id})
        return SkillResult("note_delete", f"I don't have a note numbered {note_id}, boss.")

    for pattern in _ADD_PATTERNS:
        m = pattern.match(lower)
        if m:
            return _added_note(clean, m, ctx)
    return None
