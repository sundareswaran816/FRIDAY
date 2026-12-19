"""SQLite persistence for F.R.I.D.A.Y.: chat history, notes, reminders, memories.

Everything stays in ``data/friday.db`` on this machine.  A fresh connection is
opened per operation (cheap for SQLite) guarded by a re-entrant lock, so the
store is safe to call from the event loop, worker threads and the scheduler.
"""

from __future__ import annotations

import re
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

SCHEMA = """
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    content TEXT NOT NULL,
    done INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS reminders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    text TEXT NOT NULL,
    due_ts REAL NOT NULL,
    due_label TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    fired INTEGER NOT NULL DEFAULT 0,
    fired_at TEXT
);

CREATE TABLE IF NOT EXISTS memories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    content TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_messages_id ON messages(id);
CREATE INDEX IF NOT EXISTS idx_reminders_due ON reminders(fired, due_ts);
"""

_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "what", "when", "where", "which",
    "who", "whom", "whose", "why", "how", "did", "does", "doing", "done", "was",
    "were", "are", "is", "am", "be", "been", "being", "have", "has", "had",
    "you", "your", "yours", "about", "from", "into", "onto", "over", "under",
    "remember", "memory", "memories", "know", "tell", "me", "my", "mine", "our",
    "please", "friday", "anything", "something", "everything", "all", "any",
    "some", "can", "could", "would", "should", "will", "shall", "may", "might",
    "note", "notes", "reminder", "reminders", "about", "regarding", "on",
}


def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _keywords(text: str) -> list[str]:
    words = re.findall(r"[a-z0-9']+", text.lower())
    return [w for w in words if len(w) >= 3 and w not in _STOPWORDS]


class Database:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            conn = sqlite3.connect(self.path, timeout=15)
            conn.row_factory = sqlite3.Row
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(SCHEMA)

    # ------------------------------------------------------------------ chat
    def add_message(self, role: str, content: str) -> int:
        if role not in {"user", "assistant"}:
            raise ValueError("role must be 'user' or 'assistant'")
        content = content.strip()
        if not content:
            return 0
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO messages(role, content, created_at) VALUES (?, ?, ?)",
                (role, content, _iso_now()),
            )
            return int(cur.lastrowid)

    def recent_messages(self, limit: int = 20) -> list[dict[str, Any]]:
        limit = max(1, int(limit))
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT role, content, created_at FROM ("
                "  SELECT id, role, content, created_at FROM messages ORDER BY id DESC LIMIT ?"
                ") ORDER BY id ASC",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def clear_history(self) -> int:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM messages")
            return int(cur.rowcount or 0)

    # ----------------------------------------------------------------- notes
    def add_note(self, content: str) -> dict[str, Any]:
        content = content.strip()
        if not content:
            raise ValueError("note content is empty")
        created = _iso_now()
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO notes(content, created_at) VALUES (?, ?)",
                (content, created),
            )
            note_id = int(cur.lastrowid)
        return {"id": note_id, "content": content, "done": False, "created_at": created}

    def list_notes(self, include_done: bool = True) -> list[dict[str, Any]]:
        sql = "SELECT id, content, done, created_at FROM notes"
        if not include_done:
            sql += " WHERE done = 0"
        sql += " ORDER BY done ASC, id DESC"
        with self._connect() as conn:
            rows = conn.execute(sql).fetchall()
        return [
            {"id": r["id"], "content": r["content"], "done": bool(r["done"]), "created_at": r["created_at"]}
            for r in rows
        ]

    def complete_note(self, note_id: int, done: bool = True) -> bool:
        with self._connect() as conn:
            cur = conn.execute("UPDATE notes SET done = ? WHERE id = ?", (1 if done else 0, note_id))
            return bool(cur.rowcount)

    def delete_note(self, note_id: int) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM notes WHERE id = ?", (note_id,))
            return bool(cur.rowcount)

    def clear_notes(self, done_only: bool = False) -> int:
        with self._connect() as conn:
            sql = "DELETE FROM notes" + (" WHERE done = 1" if done_only else "")
            cur = conn.execute(sql)
            return int(cur.rowcount or 0)

    def find_notes(self, query: str) -> list[dict[str, Any]]:
        words = _keywords(query)
        notes = self.list_notes(include_done=False)
        if not words:
            return notes
        return [n for n in notes if any(w in n["content"].lower() for w in words)]

    # ------------------------------------------------------------- reminders
    def add_reminder(self, text: str, due_ts: float, due_label: str = "") -> dict[str, Any]:
        text = text.strip()
        if not text:
            raise ValueError("reminder text is empty")
        created = _iso_now()
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO reminders(text, due_ts, due_label, created_at) VALUES (?, ?, ?, ?)",
                (text, float(due_ts), due_label, created),
            )
            rid = int(cur.lastrowid)
        return {
            "id": rid,
            "text": text,
            "due_ts": float(due_ts),
            "due_label": due_label,
            "created_at": created,
            "fired": False,
        }

    def list_reminders(self, include_fired: bool = False) -> list[dict[str, Any]]:
        sql = "SELECT id, text, due_ts, due_label, created_at, fired, fired_at FROM reminders"
        if not include_fired:
            sql += " WHERE fired = 0"
        sql += " ORDER BY fired ASC, due_ts ASC"
        with self._connect() as conn:
            rows = conn.execute(sql).fetchall()
        return [
            {
                "id": r["id"],
                "text": r["text"],
                "due_ts": r["due_ts"],
                "due_label": r["due_label"],
                "created_at": r["created_at"],
                "fired": bool(r["fired"]),
                "fired_at": r["fired_at"],
            }
            for r in rows
        ]

    def pop_due_reminders(self, now_ts: float) -> list[dict[str, Any]]:
        """Mark all pending reminders due at/before ``now_ts`` as fired and return them."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, text, due_ts, due_label, created_at FROM reminders "
                "WHERE fired = 0 AND due_ts <= ? ORDER BY due_ts ASC",
                (float(now_ts),),
            ).fetchall()
            ids = [int(r["id"]) for r in rows]
            if ids:
                stamp = _iso_now()
                conn.executemany(
                    "UPDATE reminders SET fired = 1, fired_at = ? WHERE id = ?",
                    [(stamp, i) for i in ids],
                )
        return [
            {
                "id": r["id"],
                "text": r["text"],
                "due_ts": r["due_ts"],
                "due_label": r["due_label"],
                "created_at": r["created_at"],
                "fired": True,
            }
            for r in rows
        ]

    def delete_reminder(self, reminder_id: int) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM reminders WHERE id = ?", (reminder_id,))
            return bool(cur.rowcount)

    def clear_reminders(self, pending_only: bool = True) -> int:
        with self._connect() as conn:
            sql = "DELETE FROM reminders" + (" WHERE fired = 0" if pending_only else "")
            cur = conn.execute(sql)
            return int(cur.rowcount or 0)

    def find_pending_reminders(self, query: str) -> list[dict[str, Any]]:
        words = _keywords(query)
        pending = self.list_reminders(include_fired=False)
        if not words:
            return pending
        return [r for r in pending if any(w in r["text"].lower() for w in words)]

    # -------------------------------------------------------------- memories
    def add_memory(self, content: str) -> dict[str, Any]:
        content = " ".join(content.split()).strip(" .")
        if not content:
            raise ValueError("memory content is empty")
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT id, content, created_at FROM memories WHERE lower(content) = lower(?)",
                (content,),
            ).fetchone()
            if existing:
                return {"id": existing["id"], "content": existing["content"],
                        "created_at": existing["created_at"], "duplicate": True}
            created = _iso_now()
            cur = conn.execute(
                "INSERT INTO memories(content, created_at) VALUES (?, ?)",
                (content, created),
            )
            mid = int(cur.lastrowid)
        return {"id": mid, "content": content, "created_at": created, "duplicate": False}

    def list_memories(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, content, created_at FROM memories ORDER BY id DESC"
            ).fetchall()
        return [dict(r) for r in rows]

    def memory_prompt_lines(self, limit: int = 40) -> list[str]:
        """Chronological memory strings for the system prompt."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT content FROM (SELECT id, content FROM memories ORDER BY id DESC LIMIT ?) ORDER BY id ASC",
                (int(limit),),
            ).fetchall()
        return [r["content"] for r in rows]

    def search_memories(self, query: str, limit: int = 5) -> list[dict[str, Any]]:
        words = _keywords(query)
        memories = self.list_memories()
        if not words:
            return memories[:limit]
        scored: list[tuple[int, dict[str, Any]]] = []
        for mem in memories:
            low = mem["content"].lower()
            hits = sum(1 for w in words if w in low)
            if hits:
                scored.append((hits, mem))
        scored.sort(key=lambda pair: (-pair[0], -pair[1]["id"]))
        return [m for _, m in scored[:limit]]

    def delete_memory(self, memory_id: int) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
            return bool(cur.rowcount)

    def forget_matching(self, query: str) -> list[str]:
        matches = self.search_memories(query, limit=20)
        removed: list[str] = []
        # Only remove memories that actually matched by keyword, not just recents.
        words = _keywords(query)
        if not words:
            return removed
        for mem in matches:
            if any(w in mem["content"].lower() for w in words):
                if self.delete_memory(mem["id"]):
                    removed.append(mem["content"])
        return removed

    def clear_memories(self) -> int:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM memories")
            return int(cur.rowcount or 0)

    # ----------------------------------------------------------------- stats
    def counts(self) -> dict[str, int]:
        with self._connect() as conn:
            notes = conn.execute("SELECT COUNT(*) FROM notes WHERE done = 0").fetchone()[0]
            reminders = conn.execute("SELECT COUNT(*) FROM reminders WHERE fired = 0").fetchone()[0]
            memories = conn.execute("SELECT COUNT(*) FROM memories").fetchone()[0]
            messages = conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
        return {
            "notes": int(notes),
            "reminders": int(reminders),
            "memories": int(memories),
            "messages": int(messages),
        }
