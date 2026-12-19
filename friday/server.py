"""FastAPI server for F.R.I.D.A.Y.: HUD, WebSocket chat, REST API, scheduler.

Bind address is loopback-only (validated in config) because the API is
unauthenticated and can trigger local actions like locking the PC or opening
whitelisted apps.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import logging
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Awaitable, Callable

from fastapi import FastAPI, File, HTTPException, Query, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from friday import __version__
from friday.brain import BrainError, LocalBrain
from friday.config import Config, load_config
from friday.db import Database
from friday.persona import WELCOME, build_messages
from friday.router import SkillRouter
from friday.skills import SkillResult
from friday.skills.actions import make_skill_context
from friday.sysinfo import system_vitals
from friday.voice.stt import STTError, SpeechToText
from friday.voice.tts import SentenceStreamSplitter, TTSError, TextToSpeech, split_for_speech
from friday.voice.wake import parse_wake

logger = logging.getLogger("friday.server")

SendFn = Callable[[dict[str, Any]], Awaitable[None]]


# ---------------------------------------------------------------------------
# WebSocket connections
# ---------------------------------------------------------------------------
class ConnectionManager:
    def __init__(self) -> None:
        self._connections: set[WebSocket] = set()

    @property
    def count(self) -> int:
        return len(self._connections)

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        self._connections.add(websocket)

    def disconnect(self, websocket: WebSocket) -> None:
        self._connections.discard(websocket)

    async def send(self, websocket: WebSocket, payload: dict[str, Any]) -> bool:
        try:
            await asyncio.wait_for(websocket.send_json(payload), timeout=10.0)
            return True
        except Exception:
            self.disconnect(websocket)
            return False

    async def broadcast(self, payload: dict[str, Any]) -> None:
        for ws in list(self._connections):
            await self.send(ws, payload)


@dataclass
class AppState:
    config: Config
    db: Database
    router: SkillRouter
    ctx: Any
    brain: Any
    stt: Any
    tts: Any
    connections: ConnectionManager = field(default_factory=ConnectionManager)
    active_tasks: dict[WebSocket, asyncio.Task] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _with_period(text: str) -> str:
    text = (text or "").strip()
    if not text:
        return ""
    return text if text.endswith((".", "!", "?")) else text + "."


def _fallback_reply(error: str | None) -> str:
    base = _with_period(error) if error else "I've got nothing for that one, boss."
    return f"{base} Instant commands still work — say 'help' for the list."


def _sender_for(state: AppState, ws: WebSocket) -> SendFn:
    async def _send(payload: dict[str, Any]) -> None:
        await state.connections.send(ws, payload)

    return _send


async def _speak_text(state: AppState, text: str, send: SendFn) -> None:
    """Synthesise ``text`` sentence by sentence and emit ``audio`` events."""
    if not state.tts.local_available:
        return  # Browser speechSynthesis handles playback in this mode.
    for sentence in split_for_speech(text):
        try:
            wav = await state.tts.synthesize_async(sentence)
        except TTSError as exc:
            await send({"type": "error", "scope": "tts", "message": str(exc)})
            return
        except Exception:
            logger.exception("Unexpected TTS failure")
            await send({"type": "error", "scope": "tts", "message": "The voice engine hiccuped, boss."})
            return
        if wav:
            await send({
                "type": "audio",
                "mime": getattr(state.tts, "mime_type", "audio/wav"),
                "data": base64.b64encode(wav).decode("ascii"),
                "text": sentence,
            })


async def _emit_skill(
    state: AppState, send: SendFn, speech: str, intent: str, speak: bool = True, source: str = "skill"
) -> None:
    await send({"type": "intent", "intent": intent})
    await send({"type": "assistant_start"})
    await send({"type": "token", "text": speech})
    await send({
        "type": "assistant_done",
        "text": speech,
        "source": source,
        "intent": intent,
        "duration_ms": 0,
    })
    if speak:
        await _speak_text(state, speech, send)


async def _tts_worker(state: AppState, queue: "asyncio.Queue[str | None]", send: SendFn) -> None:
    """Consume sentence chunks from ``queue`` and stream WAV events to the client."""
    while True:
        sentence = await queue.get()
        if sentence is None:
            return
        try:
            wav = await state.tts.synthesize_async(sentence)
        except TTSError as exc:
            await send({"type": "error", "scope": "tts", "message": str(exc)})
            return
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("TTS worker failed")
            await send({"type": "error", "scope": "tts", "message": "The voice engine hiccuped, boss."})
            return
        if wav:
            await send({
                "type": "audio",
                "mime": getattr(state.tts, "mime_type", "audio/wav"),
                "data": base64.b64encode(wav).decode("ascii"),
                "text": sentence,
            })


async def _llm_reply(state: AppState, send: SendFn, speak: bool) -> None:
    started = time.monotonic()
    cfg = state.config
    limit = max(2, int(cfg.llm.history_turns) * 2)
    history = state.db.recent_messages(limit)
    memories = state.db.memory_prompt_lines()
    messages = build_messages(history, memories, now=datetime.now())

    await send({"type": "assistant_start"})

    use_tts = bool(speak and state.tts.local_available)
    queue: asyncio.Queue[str | None] = asyncio.Queue()
    tts_task: asyncio.Task | None = None
    if use_tts:
        tts_task = asyncio.create_task(_tts_worker(state, queue, send))

    parts: list[str] = []
    error_message: str | None = None
    cancelled = False
    try:
        splitter = SentenceStreamSplitter()
        try:
            async for piece in state.brain.stream_chat(messages):
                parts.append(piece)
                await send({"type": "token", "text": piece})
                if tts_task is not None:
                    for sentence in splitter.feed(piece):
                        queue.put_nowait(sentence)
            tail = splitter.flush()
            if tail and tts_task is not None:
                queue.put_nowait(tail)
        except BrainError as exc:
            error_message = str(exc)
    except asyncio.CancelledError:
        cancelled = True
        raise
    finally:
        if tts_task is not None:
            queue.put_nowait(None)
            if cancelled:
                tts_task.cancel()
                with contextlib.suppress(BaseException):
                    await tts_task

    full = "".join(parts).strip()
    if not full:
        if tts_task is not None:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await tts_task
        fallback = _fallback_reply(error_message)
        await send({"type": "token", "text": fallback})
        await send({
            "type": "assistant_done",
            "text": fallback,
            "source": "fallback",
            "duration_ms": int((time.monotonic() - started) * 1000),
        })
        if speak:
            await _speak_text(state, fallback, send)
        return

    state.db.add_message("assistant", full)
    brain_status = await state.brain.status()
    await send({
        "type": "assistant_done",
        "text": full,
        "source": "llm",
        "model": brain_status.model,
        "duration_ms": int((time.monotonic() - started) * 1000),
    })
    if error_message:
        await send({"type": "error", "scope": "brain", "message": _with_period(error_message)})
    if tts_task is not None:
        try:
            await tts_task
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("TTS worker failed")


async def _handle_chat(
    state: AppState, ws: WebSocket, raw_text: str, speak: bool = True, source: str = "text"
) -> None:
    send = _sender_for(state, ws)
    text = (raw_text or "").strip()
    if not text:
        await send({"type": "error", "scope": "input", "message": "Say something, boss."})
        return
    text = text[:4000]

    wake = parse_wake(text, state.config.identity.wake_words)
    command = wake.command if wake.triggered else text

    state.db.add_message("user", text)
    await send({"type": "user_message", "text": text, "source": source})

    try:
        # Bare wake word ("Friday?") -> quick acknowledgement, no LLM needed.
        if wake.triggered and not command:
            state.db.add_message("assistant", "Yes, boss?")
            await _emit_skill(state, send, "Yes, boss?", "wake_ack", speak=speak)
            return

        router_input = command if wake.triggered else text
        result: SkillResult | None = await asyncio.to_thread(state.router.handle, router_input, state.ctx)
        if result is not None:
            if result.action == "clear_history":
                await send({"type": "history_cleared"})
            state.db.add_message("assistant", result.speech)
            await _emit_skill(state, send, result.speech, result.intent, speak=speak)
            return

        await _llm_reply(state, send, speak=bool(speak))
    except asyncio.CancelledError:
        # Barge-in / stop: the TTS worker (if any) was cancelled inside _llm_reply.
        raise
    except Exception:
        logger.exception("Chat handling failed")
        with contextlib.suppress(Exception):
            await send({"type": "error", "scope": "server", "message": "Something went sideways, boss."})


async def _announce_reminder(state: AppState, reminder: dict[str, Any]) -> None:
    speech = f"Reminder, boss: {reminder['text']}."
    state.db.add_message("assistant", speech)
    await state.connections.broadcast({
        "type": "reminder",
        "id": reminder["id"],
        "text": reminder["text"],
        "due_label": reminder.get("due_label", ""),
    })
    await _emit_skill(state, state.connections.broadcast, speech, "reminder_due", speak=True)


# ---------------------------------------------------------------------------
# Background loops
# ---------------------------------------------------------------------------
async def _scheduler(state: AppState) -> None:
    while True:
        try:
            due = state.db.pop_due_reminders(time.time())
            for reminder in due:
                await _announce_reminder(state, reminder)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Reminder scheduler error")
        await asyncio.sleep(1.0)


async def _warmup(state: AppState) -> None:
    try:
        await asyncio.to_thread(state.tts.warmup)
    except asyncio.CancelledError:
        raise
    except Exception:
        logger.debug("TTS warmup failed", exc_info=True)
    try:
        await asyncio.to_thread(state.stt.warmup)
    except asyncio.CancelledError:
        raise
    except Exception:
        logger.debug("STT warmup failed", exc_info=True)
    with contextlib.suppress(Exception):
        await state.brain.status(force=True)


# ---------------------------------------------------------------------------
# Request models
# ---------------------------------------------------------------------------
class TextBody(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    speak: bool = False


class NoteBody(BaseModel):
    content: str = Field(min_length=1, max_length=2000)


class MemoryBody(BaseModel):
    content: str = Field(min_length=1, max_length=1000)


class TTSBody(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


# ---------------------------------------------------------------------------
# App factory
# ---------------------------------------------------------------------------
def create_app(
    config: Config | None = None,
    *,
    brain: Any | None = None,
    tts: Any | None = None,
    stt: Any | None = None,
) -> FastAPI:
    cfg = config or load_config()
    cfg.data_dir.mkdir(parents=True, exist_ok=True)
    db = Database(cfg.db_path)
    state = AppState(
        config=cfg,
        db=db,
        router=SkillRouter(),
        ctx=make_skill_context(cfg, db),
        brain=brain if brain is not None else LocalBrain(cfg),
        stt=stt if stt is not None else SpeechToText(cfg),
        tts=tts if tts is not None else TextToSpeech(cfg),
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        tasks = [
            asyncio.create_task(_scheduler(state), name="friday-scheduler"),
            asyncio.create_task(_warmup(state), name="friday-warmup"),
        ]
        try:
            yield
        finally:
            for task in tasks:
                task.cancel()
            for task in tasks:
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task
            with contextlib.suppress(Exception):
                await state.brain.close()

    app = FastAPI(title="F.R.I.D.A.Y.", version=__version__, lifespan=lifespan, docs_url="/api/docs", redoc_url=None)
    app.state.friday = state

    static_dir: Path = cfg.static_dir
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

    # ------------------------------------------------------------------ HUD
    @app.get("/", include_in_schema=False)
    async def index() -> FileResponse:
        return FileResponse(static_dir / "index.html", headers={"Cache-Control": "no-cache"})

    @app.get("/favicon.ico", include_in_schema=False)
    async def favicon() -> FileResponse:
        return FileResponse(static_dir / "assets" / "favicon.svg", media_type="image/svg+xml")

    @app.get("/api/health")
    async def api_health() -> dict[str, Any]:
        return {"ok": True, "name": cfg.identity.name, "version": __version__}

    # --------------------------------------------------------------- status
    @app.get("/api/status")
    async def api_status() -> dict[str, Any]:
        brain_status = await state.brain.status()
        counts = state.db.counts()
        return {
            "app": {
                "name": cfg.identity.name,
                "version": __version__,
                "online_skills": bool(cfg.skills.online),
                "welcome": WELCOME,
            },
            "brain": brain_status.to_dict(),
            "tts": state.tts.status(),
            "stt": state.stt.status(),
            "wake": {
                "enabled_default": bool(cfg.wake.enabled_default),
                "words": list(cfg.identity.wake_words),
            },
            "vitals": system_vitals(blocking=False),
            "counts": counts,
            "clients": state.connections.count,
        }

    @app.get("/api/skills")
    async def api_skills() -> dict[str, Any]:
        return {"skills": state.router.catalog(), "online": bool(cfg.skills.online)}

    # -------------------------------------------------------------- history
    @app.get("/api/history")
    async def api_history(limit: int = Query(default=100, ge=1, le=500)) -> dict[str, Any]:
        return {"messages": state.db.recent_messages(limit)}

    @app.delete("/api/history")
    async def api_clear_history() -> dict[str, Any]:
        cleared = state.db.clear_history()
        await state.connections.broadcast({"type": "history_cleared"})
        return {"ok": True, "cleared": cleared}

    # ------------------------------------------------------------ text chat
    @app.post("/api/text")
    async def api_text(body: TextBody) -> dict[str, Any]:
        text = body.text.strip()
        if not text:
            raise HTTPException(status_code=400, detail="text is required")
        wake = parse_wake(text, cfg.identity.wake_words)
        command = wake.command if wake.triggered else text
        db.add_message("user", text)

        intent: str | None = None
        reply: str
        source: str
        model: str | None = None

        if wake.triggered and not command:
            reply, intent, source = "Yes, boss?", "wake_ack", "skill"
            db.add_message("assistant", reply)
        else:
            router_input = command if wake.triggered else text
            result: SkillResult | None = None
            with contextlib.suppress(Exception):
                result = await asyncio.to_thread(state.router.handle, router_input, state.ctx)
            if result is not None:
                if result.action == "clear_history":
                    db.clear_history()
                reply, intent, source = result.speech, result.intent, "skill"
                db.add_message("assistant", reply)
            else:
                limit = max(2, int(cfg.llm.history_turns) * 2)
                messages = build_messages(
                    db.recent_messages(limit), db.memory_prompt_lines(), now=datetime.now()
                )
                try:
                    reply = (await state.brain.complete(messages)).strip()
                    if not reply:
                        raise BrainError("I've got nothing for that one, boss.")
                    source = "llm"
                    model = (await state.brain.status()).model
                    db.add_message("assistant", reply)
                except BrainError as exc:
                    reply = _fallback_reply(str(exc))
                    source = "fallback"
                except Exception:
                    logger.exception("LLM completion failed")
                    reply = _fallback_reply("My local brain hiccuped, boss.")
                    source = "fallback"

        payload: dict[str, Any] = {
            "reply": reply,
            "source": source,
            "intent": intent,
            "model": model,
        }
        if body.speak and state.tts.local_available:
            try:
                wav = await state.tts.synthesize_async(reply)
                payload["audio"] = base64.b64encode(wav).decode("ascii")
                payload["audio_mime"] = getattr(state.tts, "mime_type", "audio/wav")
            except TTSError as exc:
                payload["tts_error"] = str(exc)
        return payload

    # ---------------------------------------------------------------- notes
    @app.get("/api/notes")
    async def api_notes() -> dict[str, Any]:
        return {"notes": db.list_notes(include_done=True)}

    @app.post("/api/notes")
    async def api_add_note(body: NoteBody) -> dict[str, Any]:
        content = body.content.strip()
        if not content:
            raise HTTPException(status_code=400, detail="content is required")
        return {"note": db.add_note(content)}

    @app.post("/api/notes/{note_id}/done")
    async def api_note_done(note_id: int, done: bool = True) -> dict[str, Any]:
        if not db.complete_note(note_id, done):
            raise HTTPException(status_code=404, detail="Note not found")
        return {"ok": True}

    @app.delete("/api/notes/{note_id}")
    async def api_delete_note(note_id: int) -> dict[str, Any]:
        if not db.delete_note(note_id):
            raise HTTPException(status_code=404, detail="Note not found")
        return {"ok": True}

    @app.delete("/api/notes")
    async def api_clear_notes() -> dict[str, Any]:
        return {"ok": True, "cleared": db.clear_notes(done_only=False)}

    # ------------------------------------------------------------ reminders
    @app.get("/api/reminders")
    async def api_reminders(include_fired: bool = False) -> dict[str, Any]:
        return {"reminders": db.list_reminders(include_fired=include_fired)}

    @app.delete("/api/reminders/{reminder_id}")
    async def api_delete_reminder(reminder_id: int) -> dict[str, Any]:
        if not db.delete_reminder(reminder_id):
            raise HTTPException(status_code=404, detail="Reminder not found")
        return {"ok": True}

    @app.delete("/api/reminders")
    async def api_clear_reminders(pending_only: bool = True) -> dict[str, Any]:
        return {"ok": True, "cleared": db.clear_reminders(pending_only=pending_only)}

    # ------------------------------------------------------------- memories
    @app.get("/api/memories")
    async def api_memories() -> dict[str, Any]:
        return {"memories": db.list_memories()}

    @app.post("/api/memories")
    async def api_add_memory(body: MemoryBody) -> dict[str, Any]:
        content = body.content.strip()
        if not content:
            raise HTTPException(status_code=400, detail="content is required")
        return {"memory": db.add_memory(content)}

    @app.delete("/api/memories/{memory_id}")
    async def api_delete_memory(memory_id: int) -> dict[str, Any]:
        if not db.delete_memory(memory_id):
            raise HTTPException(status_code=404, detail="Memory not found")
        return {"ok": True}

    @app.delete("/api/memories")
    async def api_clear_memories() -> dict[str, Any]:
        return {"ok": True, "cleared": db.clear_memories()}

    # ---------------------------------------------------------------- voice
    @app.post("/api/voice/stt")
    async def api_stt(audio: UploadFile = File(...)) -> dict[str, Any]:
        data = await audio.read(25 * 1024 * 1024 + 1)
        if not data:
            raise HTTPException(status_code=400, detail="Empty recording, boss.")
        if len(data) > 25 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="That recording is too long, boss.")
        stt_status = state.stt.status()
        if not stt_status.get("available"):
            raise HTTPException(status_code=503, detail=stt_status.get("reason") or "Speech recognition isn't ready.")
        filename = audio.filename or "audio.webm"
        try:
            text = await state.stt.transcribe_async(data, filename)
        except STTError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except Exception as exc:
            logger.exception("STT failed")
            raise HTTPException(status_code=500, detail="I couldn't make out that recording, boss.") from exc
        wake = parse_wake(text, cfg.identity.wake_words)
        return {
            "text": text,
            "wake": wake.triggered,
            "wake_word": wake.wake_word,
            "command": wake.command,
        }

    @app.post("/api/voice/tts")
    async def api_tts(body: TTSBody) -> Response:
        if not state.tts.local_available:
            raise HTTPException(
                status_code=503,
                detail=state.tts.status().get("reason") or "No local neural voice is available.",
            )
        text = body.text.strip()
        if not text:
            raise HTTPException(status_code=400, detail="text is required")
        try:
            wav = await state.tts.synthesize_async(text[:2000])
        except TTSError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        return Response(
            content=wav,
            media_type=getattr(state.tts, "mime_type", "audio/wav"),
            headers={"Cache-Control": "no-store"},
        )

    @app.get("/api/voice/status")
    async def api_voice_status() -> dict[str, Any]:
        return {"tts": state.tts.status(), "stt": state.stt.status()}

    # ----------------------------------------------------------- websocket
    @app.websocket("/ws")
    async def ws_endpoint(websocket: WebSocket) -> None:
        await state.connections.connect(websocket)
        try:
            await state.connections.send(websocket, {
                "type": "ready",
                "name": cfg.identity.name,
                "version": __version__,
            })
            while True:
                raw = await websocket.receive_text()
                try:
                    message = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if not isinstance(message, dict):
                    continue
                mtype = message.get("type")
                if mtype == "chat":
                    text = str(message.get("text") or "")
                    speak = message.get("speak", True) is not False
                    source = "voice" if message.get("source") == "voice" else "text"
                    previous = state.active_tasks.pop(websocket, None)
                    if previous is not None and not previous.done():
                        previous.cancel()
                    task = asyncio.create_task(
                        _handle_chat(state, websocket, text, speak=bool(speak), source=source),
                        name="friday-chat",
                    )
                    state.active_tasks[websocket] = task
                elif mtype in ("stop", "interrupt"):
                    task = state.active_tasks.get(websocket)
                    if task is not None and not task.done():
                        task.cancel()
                    await state.connections.send(websocket, {"type": "stopped"})
                elif mtype == "ping":
                    await state.connections.send(websocket, {"type": "pong"})
        except WebSocketDisconnect:
            pass
        except Exception:
            logger.exception("WebSocket handler error")
        finally:
            task = state.active_tasks.pop(websocket, None)
            if task is not None and not task.done():
                task.cancel()
            state.connections.disconnect(websocket)

    return app
