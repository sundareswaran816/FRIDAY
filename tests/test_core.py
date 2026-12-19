"""Tests for wake word, DB, TTS text splitting and the local brain client."""

from __future__ import annotations

import io
import json
import time
import wave
from datetime import datetime

import httpx
import pytest

from friday.brain import BrainError, LocalBrain
from friday.config import ConfigError, load_config
from friday.db import Database
from friday.voice.tts import SentenceStreamSplitter, TextToSpeech, TTSError, split_for_speech
from friday.voice.wake import parse_wake

WAKE_WORDS = ["friday", "hey friday", "friday are you there"]


# ---------------------------------------------------------------------------
# Wake word
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "utterance,command",
    [
        ("Friday, what time is it?", "what time is it?"),
        ("hey Friday, open notepad", "open notepad"),
        ("Hi Friday remind me in 5 minutes", "remind me in 5 minutes"),
        ("OK Friday what's the date", "what's the date"),
        ("Fry day what time is it", "what time is it"),
        ("Freddy, open calculator", "open calculator"),
        ("Friday are you there? what's the time", "what's the time"),
        ("Friday's volume up", "volume up"),
    ],
)
def test_wake_word_extracts_command(utterance, command):
    result = parse_wake(utterance, WAKE_WORDS)
    assert result.triggered is True
    assert result.command == command
    assert result.wake_word


@pytest.mark.parametrize("utterance", ["Friday?", "hey friday", "Friday, are you there?", "friday are you there"])
def test_wake_word_alone_is_triggered_with_empty_command(utterance):
    result = parse_wake(utterance, WAKE_WORDS)
    assert result.triggered is True
    assert result.command == ""


@pytest.mark.parametrize(
    "utterance",
    ["what time is it Friday", "the meeting is on Friday", "fridays are busy", "open notepad"],
)
def test_wake_word_must_be_at_start(utterance):
    result = parse_wake(utterance, WAKE_WORDS)
    assert result.triggered is False
    assert result.command == utterance


def test_wake_word_can_be_customised():
    result = parse_wake("computer, what time is it", ["computer"])
    assert result.triggered is True
    assert result.command == "what time is it"


# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------
def test_messages_history_and_clear(tmp_path):
    db = Database(tmp_path / "db.sqlite")
    for i in range(1, 6):
        db.add_message("user" if i % 2 else "assistant", f"message {i}")
    recent = db.recent_messages(4)
    assert [m["content"] for m in recent] == ["message 2", "message 3", "message 4", "message 5"]
    assert db.counts()["messages"] == 5
    assert db.clear_history() == 5
    assert db.recent_messages(10) == []
    assert db.add_message("user", "   ") == 0
    with pytest.raises(ValueError):
        db.add_message("system", "nope")


def test_notes_crud(tmp_path):
    db = Database(tmp_path / "db.sqlite")
    a = db.add_note("Buy milk")
    b = db.add_note("Call the bank")
    assert [n["content"] for n in db.list_notes(include_done=False)] == ["Call the bank", "Buy milk"]
    assert db.complete_note(a["id"]) is True
    assert [n["content"] for n in db.list_notes(include_done=False)] == ["Call the bank"]
    assert len(db.list_notes(include_done=True)) == 2
    assert db.complete_note(999, True) is False
    assert db.clear_notes(done_only=True) == 1
    assert [n["content"] for n in db.list_notes()] == ["Call the bank"]
    assert db.delete_note(b["id"]) is True
    assert db.delete_note(b["id"]) is False
    assert db.clear_notes() == 0
    with pytest.raises(ValueError):
        db.add_note("  ")


def test_memories_dedupe_search_forget(tmp_path):
    db = Database(tmp_path / "db.sqlite")
    first = db.add_memory("I like tea.")
    assert first["duplicate"] is False
    again = db.add_memory("i like tea")
    assert again["duplicate"] is True
    assert again["id"] == first["id"]
    db.add_memory("My sister is called Aoife")
    db.add_memory("My favourite colour is blue")
    assert len(db.list_memories()) == 3
    hits = db.search_memories("what's my sister called?")
    assert [h["content"] for h in hits] == ["My sister is called Aoife"]
    prompt_lines = db.memory_prompt_lines()
    assert prompt_lines[0] == "I like tea"  # chronological order
    removed = db.forget_matching("favourite colour")
    assert removed == ["My favourite colour is blue"]
    assert db.clear_memories() == 2
    assert db.list_memories() == []


def test_reminders_pop_due_marks_fired(tmp_path):
    db = Database(tmp_path / "db.sqlite")
    now = time.time()
    db.add_reminder("later", now + 300, "in 5 minutes")
    due_id = db.add_reminder("now", now - 5, "now")["id"]
    due = db.pop_due_reminders(now)
    assert [d["id"] for d in due] == [due_id]
    assert db.pop_due_reminders(now) == []
    pending = db.list_reminders(include_fired=False)
    assert [r["text"] for r in pending] == ["later"]
    all_reminders = db.list_reminders(include_fired=True)
    fired = [r for r in all_reminders if r["fired"]]
    assert len(fired) == 1 and fired[0]["fired_at"]
    assert db.clear_reminders(pending_only=True) == 1
    assert db.list_reminders(include_fired=True) == [
        {"id": fired[0]["id"], "text": "now", "due_ts": fired[0]["due_ts"], "due_label": "now",
         "created_at": fired[0]["created_at"], "fired": True, "fired_at": fired[0]["fired_at"]}
    ]
    assert db.delete_reminder(due_id) is True
    assert db.delete_reminder(due_id) is False


# ---------------------------------------------------------------------------
# TTS text helpers & engine selection
# ---------------------------------------------------------------------------
def test_split_for_speech_sentences():
    text = "Right, noted, boss. I'll remind you to call mam at 6:00 PM! Anything else?"
    chunks = split_for_speech(text)
    assert chunks == [
        "Right, noted, boss.",
        "I'll remind you to call mam at 6:00 PM!",
        "Anything else?",
    ]


def test_streaming_splitter_waits_for_boundary_and_keeps_decimals():
    splitter = SentenceStreamSplitter()
    assert splitter.feed("The value is 3") == []
    assert splitter.feed(".") == []
    assert splitter.feed("14 today") == []
    assert splitter.feed(". Next ") == ["The value is 3.14 today."]
    assert splitter.feed("sentence") == []
    assert splitter.flush() == "Next sentence"
    assert splitter.flush() is None


def test_streaming_splitter_strips_markdown():
    splitter = SentenceStreamSplitter()
    chunks = splitter.feed("**Right**, `boss`. Here is a list:\n")
    assert chunks == ["Right, boss.", "Here is a list:"]


def test_tts_falls_back_to_browser_without_models(cfg):
    tts = TextToSpeech(cfg)
    status = tts.status()
    assert status["engine"] == "browser"
    assert status["mode"] == "browser"
    assert status["available"] is False
    assert tts.local_available is False
    assert "download_voices" in status["reason"] or "docs/VOICE.md" in status["reason"]
    with pytest.raises(TTSError):
        tts.synthesize("hello")
    assert tts.mime_type == "audio/wav"


def test_tts_explicit_edge_is_gated_by_online_flag(cfg):
    cfg.voice.engine = "edge"
    cfg.voice.allow_online_fallback = False
    tts = TextToSpeech(cfg)
    status = tts.status()
    assert status["engine"] == "browser"
    assert "online" in status["reason"].lower()
    assert cfg.voice.edge_voice == "en-IE-EmilyNeural"


def test_tts_explicit_xtts_without_setup_explains(cfg):
    cfg.voice.engine = "xtts"
    tts = TextToSpeech(cfg)
    assert tts.engine == "browser"
    assert "XTTS" in tts.status()["reason"] or "coqui" in tts.status()["reason"]


def test_tts_piper_synthesis_with_fake_voice(cfg, monkeypatch):
    """Exercise the Piper adapter path with a stub voice (no model needed)."""
    tts = TextToSpeech(cfg)
    cfg.voice.engine = "piper"
    tts._engine, tts._mode = "piper", "local"  # pretend a Piper voice is installed

    class StubVoice:
        def synthesize_wav(self, text, wav_file, syn_config=None):
            assert text == "Hello, boss."
            assert syn_config is not None and abs(syn_config.length_scale - 2.0) < 1e-9
            wav_file.setnchannels(1)
            wav_file.setsampwidth(2)
            wav_file.setframerate(22050)
            wav_file.writeframes(b"\x00\x01" * 200)

    cfg.voice.speed = 0.5

    class StubSynConfig:
        def __init__(self, length_scale=1.0):
            self.length_scale = length_scale

    tts._piper = StubVoice()
    tts._piper_error = None
    monkeypatch.setattr(tts, "_ensure_piper", lambda: StubVoice())
    import piper_tts

    monkeypatch.setattr(tts, "_piper_module", piper_tts)
    data = tts.synthesize("Hello, boss.")
    assert data[:4] == b"RIFF"
    with wave.open(io.BytesIO(data), "rb") as wf:
        assert wf.getframerate() == 22050
        assert wf.getnframes() == 200


# ---------------------------------------------------------------------------
# LocalBrain with httpx.MockTransport
# ---------------------------------------------------------------------------
def _sse(*chunks: dict | str) -> bytes:
    lines = []
    for chunk in chunks:
        payload = chunk if isinstance(chunk, str) else json.dumps(chunk)
        lines.append(f"data: {payload}\n\n")
    return "".join(lines).encode("utf-8")


def _chat_chunk(content: str) -> dict:
    return {"choices": [{"delta": {"content": content}}]}


@pytest.mark.asyncio
async def test_brain_discovers_fallback_model_and_streams(cfg):
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen[request.url.path] = seen.get(request.url.path, 0) + 1
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "llama3.2:3b"}, {"id": "nomic-embed-text"}]})
        if request.url.path == "/v1/chat/completions":
            seen["payload"] = json.loads(request.content)
            return httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                content=_sse(_chat_chunk("Grand, "), _chat_chunk("boss."), "[DONE]"),
            )
        return httpx.Response(404)

    brain = LocalBrain(cfg, transport=httpx.MockTransport(handler))
    status = await brain.status()
    assert status.available is True
    assert status.model == "llama3.2:3b"  # configured qwen2.5:3b-instruct isn't installed
    assert "qwen2.5:3b-instruct" not in status.models

    pieces = [p async for p in brain.stream_chat([{"role": "user", "content": "hi"}])]
    assert pieces == ["Grand, ", "boss."]
    assert seen["payload"]["model"] == "llama3.2:3b"
    assert seen["payload"]["stream"] is True
    assert seen["payload"]["messages"][0]["content"] == "hi"
    assert await brain.complete([{"role": "user", "content": "again"}]) == "Grand, boss."
    assert seen["/v1/models"] == 1  # status cached
    await brain.close()


@pytest.mark.asyncio
async def test_brain_picks_configured_model_when_present(cfg):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "llama3.2:3b"}, {"id": "qwen2.5:3b-instruct"}]})
        raise AssertionError("no chat call expected")

    brain = LocalBrain(cfg, transport=httpx.MockTransport(handler))
    status = await brain.status()
    assert status.model == "qwen2.5:3b-instruct"
    await brain.close()


@pytest.mark.asyncio
async def test_brain_reports_when_no_models(cfg):
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json={"data": []}))
    brain = LocalBrain(cfg, transport=transport)
    status = await brain.status()
    assert status.available is False
    assert "ollama pull" in (status.reason or "")
    with pytest.raises(BrainError):
        await brain.complete([{"role": "user", "content": "hi"}])
    await brain.close()


@pytest.mark.asyncio
async def test_brain_reports_when_server_down(cfg):
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    brain = LocalBrain(cfg, transport=httpx.MockTransport(handler))
    status = await brain.status()
    assert status.available is False
    assert "No local brain answering" in (status.reason or "")
    await brain.close()


@pytest.mark.asyncio
async def test_brain_blocks_remote_endpoint_by_default(cfg):
    cfg.llm.base_url = "http://192.168.1.50:11434/v1"
    brain = LocalBrain(cfg)
    status = await brain.status()
    assert status.available is False
    assert status.remote is True
    assert "allow_remote_llm" in (status.reason or "")
    await brain.close()


@pytest.mark.asyncio
async def test_brain_maps_http_errors_to_friendly_errors(cfg):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "qwen2.5:3b-instruct"}]})
        return httpx.Response(500, json={"error": {"message": "out of memory"}})

    brain = LocalBrain(cfg, transport=httpx.MockTransport(handler))
    with pytest.raises(BrainError) as excinfo:
        await brain.complete([{"role": "user", "content": "hi"}])
    assert "out of memory" in str(excinfo.value)
    await brain.close()


def test_config_validation_rules(tmp_path):
    real = load_config()
    assert real.server.host == "127.0.0.1"
    assert real.voice.engine in {"auto", "piper", "xtts", "edge", "browser"}

    bad = tmp_path / "bad.toml"
    bad.write_text('[server]\nhost = "0.0.0.0"\nport = 8765\n', encoding="utf-8")
    with pytest.raises(ConfigError, match="loopback"):
        load_config(bad)

    with pytest.raises(ConfigError, match="not found"):
        load_config(tmp_path / "missing.toml")
