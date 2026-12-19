"""REST + WebSocket integration tests using a fake brain, STT and TTS."""

from __future__ import annotations

import base64
import re
import time

from fastapi.testclient import TestClient  # noqa: F401  (fixture uses it)


def _recv_until(ws, msg_type: str, limit: int = 50) -> list[dict]:
    msgs: list[dict] = []
    for _ in range(limit):
        message = ws.receive_json()
        msgs.append(message)
        if message.get("type") == msg_type:
            return msgs
    raise AssertionError(f"never received {msg_type!r}; got {[m.get('type') for m in msgs]}")


# ---------------------------------------------------------------------------
# REST
# ---------------------------------------------------------------------------
def test_status_static_and_skills(client):
    r = client.get("/api/status")
    assert r.status_code == 200
    data = r.json()
    assert data["app"]["name"] == "F.R.I.D.A.Y."
    assert data["app"]["online_skills"] is False
    assert data["brain"]["available"] is True and data["brain"]["model"] == "fake-model"
    assert data["tts"]["engine"] == "piper" and data["tts"]["available"] is True
    assert data["stt"]["available"] is True
    assert data["wake"]["words"]
    assert data["counts"] == {"notes": 0, "reminders": 0, "memories": 0, "messages": 0}
    assert data["vitals"] and data["vitals"].get("mem_total_gb", 0) > 0 and data["vitals"].get("cpu_percent", 0.0) >= 0
    assert client.get("/api/health").json()["ok"] is True

    home = client.get("/")
    assert home.status_code == 200 and "text/html" in home.headers["content-type"]
    assert client.get("/static/assets/favicon.svg").status_code == 200

    skills = client.get("/api/skills").json()
    names = [s["name"] for s in skills["skills"]]
    assert names[:4] == ["conversation", "reminders", "notes", "memory"]
    assert {"time_date", "system", "apps", "media", "lock", "screenshot", "maths", "weather"} <= set(names)
    assert skills["online"] is False


def test_rest_text_skill_llm_fallback_and_speech(client, api_env):
    r = client.post("/api/text", json={"text": "what is 2 plus 2"})
    d = r.json()
    assert d["reply"] == "That's 4." and d["source"] == "skill" and d["intent"] == "math"

    r = client.post("/api/text", json={"text": "tell me a story"})
    d = r.json()
    assert d["reply"] == "Grand, boss." and d["source"] == "llm" and d["model"] == "fake-model"

    hist = client.get("/api/history").json()["messages"]
    assert [m["role"] for m in hist] == ["user", "assistant", "user", "assistant"]

    api_env.brain.error = "No local brain at test."
    r = client.post("/api/text", json={"text": "another question"})
    d = r.json()
    assert d["source"] == "fallback"
    assert "Instant commands still work" in d["reply"]
    hist = client.get("/api/history").json()["messages"]
    assert hist[-1]["role"] == "user"  # fallback replies are not stored as assistant turns

    r = client.post("/api/text", json={"text": "thanks", "speak": True})
    d = r.json()
    assert d["source"] == "skill" and d["intent"] == "smalltalk"
    assert base64.b64decode(d["audio"]) == b"RIFFfakewav"
    assert d["audio_mime"] == "audio/wav"

    assert client.delete("/api/history").json()["ok"] is True
    assert client.get("/api/history").json()["messages"] == []


def test_rest_notes_reminders_memories_crud(client, api_env):
    note = client.post("/api/notes", json={"content": "Buy milk"}).json()["note"]
    assert note["content"] == "Buy milk" and note["done"] is False
    assert client.post(f"/api/notes/{note['id']}/done").status_code == 200
    notes = client.get("/api/notes").json()["notes"]
    assert notes[0]["id"] == note["id"] and notes[0]["done"] is True
    assert client.delete(f"/api/notes/{note['id']}").status_code == 200
    assert client.delete(f"/api/notes/{note['id']}").status_code == 404
    assert client.post("/api/notes", json={"content": "one more"}).status_code == 200
    assert client.delete("/api/notes").json()["cleared"] == 1

    reminder = api_env.state.db.add_reminder("call mam", 4102444800.0, "on 1 January 2100 at 12:00 AM")
    listed = client.get("/api/reminders").json()["reminders"]
    assert [r["text"] for r in listed] == ["call mam"]
    assert client.delete(f"/api/reminders/{reminder['id']}").status_code == 200
    assert client.delete(f"/api/reminders/{reminder['id']}").status_code == 404
    assert client.get("/api/reminders").json()["reminders"] == []

    mem = client.post("/api/memories", json={"content": "I like blue"}).json()["memory"]
    assert mem["content"] == "I like blue"
    dup = client.post("/api/memories", json={"content": "i like blue."}).json()["memory"]
    assert dup["duplicate"] is True
    assert len(client.get("/api/memories").json()["memories"]) == 1
    assert client.delete(f"/api/memories/{mem['id']}").status_code == 200
    assert client.delete(f"/api/memories/{mem['id']}").status_code == 404
    assert client.delete("/api/memories").json()["cleared"] == 0


def test_voice_endpoints(client, api_env):
    r = client.post("/api/voice/stt", files={"audio": ("audio.webm", b"fake-ogg-bytes", "audio/webm")})
    assert r.status_code == 200
    d = r.json()
    assert d == {
        "text": "Friday, what time is it?",
        "wake": True,
        "wake_word": "Friday",
        "command": "what time is it?",
    }
    assert api_env.stt.received == [b"fake-ogg-bytes"]

    r = client.post("/api/voice/tts", json={"text": "Hello, boss."})
    assert r.status_code == 200
    assert r.content == b"RIFFfakewav" and r.headers["content-type"].startswith("audio/wav")
    assert client.get("/api/voice/status").json()["tts"]["engine"] == "piper"

    api_env.stt.available = False
    r = client.post("/api/voice/stt", files={"audio": ("a.webm", b"x", "audio/webm")})
    assert r.status_code == 503 and "downloaded" in r.json()["detail"]

    api_env.tts.available = False
    api_env.tts.local_available = False
    r = client.post("/api/voice/tts", json={"text": "hi"})
    assert r.status_code == 503

    r = client.post("/api/voice/stt", files={"audio": ("empty.webm", b"", "audio/webm")})
    assert r.status_code == 400


# ---------------------------------------------------------------------------
# WebSocket chat
# ---------------------------------------------------------------------------
def test_ws_skill_chat_events_and_audio(client):
    with client.websocket_connect("/ws") as ws:
        ready = ws.receive_json()
        assert ready["type"] == "ready" and ready["name"] == "F.R.I.D.A.Y."
        ws.send_json({"type": "chat", "text": "Friday, what time is it?"})
        msgs = _recv_until(ws, "assistant_done")
        assert [m["type"] for m in msgs] == [
            "user_message", "intent", "assistant_start", "token", "assistant_done",
        ]
        assert msgs[0]["text"] == "Friday, what time is it?"
        assert msgs[1]["intent"] == "time"
        done = msgs[-1]
        assert done["source"] == "skill" and done["intent"] == "time"
        assert re.fullmatch(r"It's \d{1,2}:\d{2} (AM|PM)\.", done["text"])
        assert msgs[3]["text"] == done["text"]

        audio = ws.receive_json()
        assert audio["type"] == "audio" and audio["mime"] == "audio/wav"
        assert audio["text"] == done["text"]
        assert base64.b64decode(audio["data"]) == b"RIFFfakewav"


def test_ws_llm_chat_streams_tokens_and_per_sentence_audio(client, api_env):
    api_env.brain.pieces = ["Right, ", "here's the plan. ", "First, ", "breathe."]
    with client.websocket_connect("/ws") as ws:
        ws.receive_json()
        ws.send_json({"type": "chat", "text": "give me a plan"})
        tokens: list[str] = []
        audio: list[dict] = []
        done = None
        for _ in range(40):
            m = ws.receive_json()
            if m["type"] == "token":
                tokens.append(m["text"])
            elif m["type"] == "assistant_done":
                done = m
            elif m["type"] == "audio":
                audio.append(m)
            if done is not None and len(audio) >= 2:
                break
        assert done is not None
        text = "Right, here's the plan. First, breathe."
        assert "".join(tokens) == text
        assert done["source"] == "llm" and done["text"] == text and done["model"] == "fake-model"
        assert [a["text"] for a in audio] == ["Right, here's the plan.", "First, breathe."]
        assert all(base64.b64decode(a["data"]) == b"RIFFfakewav" for a in audio)

    messages = api_env.brain.calls[-1]
    assert messages[0]["role"] == "system" and "F.R.I.D.A.Y." in messages[0]["content"]
    assert messages[-1] == {"role": "user", "content": "give me a plan"}


def test_ws_memory_is_injected_into_system_prompt(client, api_env):
    api_env.state.db.add_memory("My name is Ciarán")
    with client.websocket_connect("/ws") as ws:
        ws.receive_json()
        ws.send_json({"type": "chat", "text": "hello there, who am I"})
        _recv_until(ws, "assistant_done")
    system_prompt = api_env.brain.calls[-1][0]["content"]
    assert "My name is Ciarán" in system_prompt


def test_ws_llm_failure_speaks_fallback(client, api_env):
    api_env.brain.error = "No local brain answering at test."
    with client.websocket_connect("/ws") as ws:
        ws.receive_json()
        ws.send_json({"type": "chat", "text": "explain quantum tunnelling"})
        msgs = _recv_until(ws, "assistant_done")
        done = msgs[-1]
        assert done["source"] == "fallback"
        assert done["text"].startswith("No local brain answering at test.")
        assert "Instant commands still work" in done["text"]
        audio = [ws.receive_json() for _ in (0, 1)]
        assert all(a["type"] == "audio" and a["mime"] == "audio/wav" for a in audio)
        assert " ".join(a["text"] for a in audio) == done["text"]


def test_ws_bare_wake_word_acknowledged(client):
    with client.websocket_connect("/ws") as ws:
        ws.receive_json()
        ws.send_json({"type": "chat", "text": "Hey Friday"})
        msgs = _recv_until(ws, "assistant_done")
        assert msgs[1]["type"] == "intent" and msgs[1]["intent"] == "wake_ack"
        assert msgs[-1]["text"] == "Yes, boss?"
        assert ws.receive_json()["type"] == "audio"


def test_ws_clear_chat_history(client, api_env):
    api_env.state.db.add_message("user", "old message")
    with client.websocket_connect("/ws") as ws:
        ws.receive_json()
        ws.send_json({"type": "chat", "text": "clear the chat"})
        msgs = _recv_until(ws, "assistant_done")
        types = [m["type"] for m in msgs]
        assert types[:3] == ["user_message", "history_cleared", "intent"]
        assert msgs[-1]["text"] == "Clean slate, boss."
        hist = api_env.state.db.recent_messages(10)
        assert [m["role"] for m in hist] == ["assistant"]
        assert hist[0]["content"] == "Clean slate, boss."


def test_ws_stop_and_ping(client):
    with client.websocket_connect("/ws") as ws:
        ws.receive_json()
        ws.send_json({"type": "ping"})
        assert ws.receive_json() == {"type": "pong"}
        ws.send_json({"type": "stop"})
        assert ws.receive_json() == {"type": "stopped"}


def test_scheduler_broadcasts_due_reminder(client, api_env):
    with client.websocket_connect("/ws") as ws:
        assert ws.receive_json()["type"] == "ready"
        api_env.state.db.add_reminder("call mam", time.time() - 1, "now")
        msgs = [ws.receive_json() for _ in range(6)]
        assert msgs[0]["type"] == "reminder" and msgs[0]["text"] == "call mam"
        assert msgs[1]["type"] == "intent" and msgs[1]["intent"] == "reminder_due"
        done = next(m for m in msgs if m["type"] == "assistant_done")
        assert done["text"] == "Reminder, boss: call mam." and done["source"] == "skill"
        assert any(m["type"] == "audio" for m in msgs)
    assert api_env.state.db.list_reminders() == []
    hist = api_env.state.db.recent_messages(5)
    assert hist[-1]["role"] == "assistant" and "call mam" in hist[-1]["content"]
