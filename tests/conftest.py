"""Shared pytest fixtures and fakes for F.R.I.D.A.Y. tests."""

from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from friday.brain import BrainError, BrainStatus
from friday.config import load_config
from friday.db import Database
from friday.router import SkillRouter
from friday.skills.base import SkillContext
from friday.voice.stt import STTError

NOW = datetime(2026, 12, 19, 15, 0, 0)  # Saturday afternoon, local time


# ---------------------------------------------------------------------------
# Fakes for API / server tests
# ---------------------------------------------------------------------------
class FakeBrain:
    def __init__(self, pieces: list[str] | None = None, error: str | None = None, available: bool = True):
        self.pieces = pieces if pieces is not None else ["Grand, ", "boss."]
        self.error = error
        self.available = available
        self.calls: list[list[dict]] = []
        self.closed = False

    async def status(self, force: bool = False) -> BrainStatus:
        if self.available and not self.error:
            return BrainStatus(
                available=True, model="fake-model", configured_model="fake-model",
                base_url="http://127.0.0.1:11434/v1", models=["fake-model"],
            )
        return BrainStatus(
            available=False, model=None, configured_model="fake-model",
            base_url="http://127.0.0.1:11434/v1", reason="No local brain answering at test.",
        )

    async def stream_chat(self, messages):
        self.calls.append(messages)
        if self.error:
            raise BrainError(self.error)
        for piece in self.pieces:
            yield piece

    async def complete(self, messages) -> str:
        self.calls.append(messages)
        if self.error:
            raise BrainError(self.error)
        return "".join(self.pieces)

    async def close(self) -> None:
        self.closed = True


class FakeSTT:
    def __init__(self, text: str = "Friday, what time is it?", available: bool = True):
        self.text = text
        self.available = available
        self.warm = 0
        self.received: list[bytes] = []

    def status(self) -> dict:
        return {
            "available": self.available,
            "loaded": self.available,
            "model": "fake-stt",
            "reason": None if self.available else "Speech model isn't downloaded yet.",
        }

    def warmup(self) -> None:
        self.warm += 1

    async def transcribe_async(self, data: bytes, filename: str = "audio.webm") -> str:
        self.received.append(data)
        if not self.available:
            raise STTError("Speech model isn't downloaded yet.")
        return self.text


class FakeTTS:
    engine = "piper"
    mode = "local"
    mime_type = "audio/wav"

    def __init__(self, available: bool = True):
        self.available = available
        self.local_available = available
        self.texts: list[str] = []
        self.warm = 0

    def status(self) -> dict:
        if self.available:
            return {
                "engine": "piper", "mode": "local", "available": True,
                "voice": "Fake Piper", "reason": None, "note": None,
            }
        return {
            "engine": "browser", "mode": "browser", "available": False,
            "voice": "Browser speechSynthesis", "reason": "No local voice installed.", "note": None,
        }

    def warmup(self) -> None:
        self.warm += 1

    async def synthesize_async(self, text: str) -> bytes:
        if not self.available:
            raise RuntimeError("not available")
        self.texts.append(text)
        return b"RIFFfakewav"


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------
@pytest.fixture
def cfg(tmp_path):
    c = load_config()
    c.root = tmp_path  # isolate data/ and models/ inside the temp dir
    return c


@pytest.fixture
def env(cfg, tmp_path):
    db = Database(tmp_path / "friday-test.db")
    calls: dict = {"app": [], "media": [], "lock": 0, "screens": 0, "weather": []}
    app_error = {"msg": None}
    shot_error = {"msg": None}
    weather_error = {"msg": None}
    weather_data = {
        "city": "Cork", "temp_c": 12, "feels_c": 9, "humidity": 85,
        "wind_kmph": 14, "description": "light rain",
    }

    def open_app(key: str):
        calls["app"].append(key)
        return app_error["msg"]

    def media_press(key: str, presses: int):
        calls["media"].append((key, presses))

    def lock():
        calls["lock"] += 1

    def screenshot():
        calls["screens"] += 1
        if shot_error["msg"]:
            raise RuntimeError(shot_error["msg"])
        return str(tmp_path / "friday-shot.png")

    def fetch_weather(city: str):
        calls["weather"].append(city)
        if weather_error["msg"]:
            raise RuntimeError(weather_error["msg"])
        data = dict(weather_data)
        data["requested"] = city
        return data

    ctx = SkillContext(
        config=cfg, db=db, now_fn=lambda: NOW,
        open_app=open_app, media_press=media_press, lock_workstation=lock,
        take_screenshot=screenshot, fetch_weather=fetch_weather,
    )
    router = SkillRouter()
    return SimpleNamespace(
        ctx=ctx, db=db, calls=calls, router=router, cfg=cfg, now=NOW,
        app_error=app_error, shot_error=shot_error,
        weather_error=weather_error, weather_data=weather_data,
    )


@pytest.fixture
def ask(env):
    return lambda text: env.router.handle(text, env.ctx)


@pytest.fixture
def api_env(tmp_path, cfg):
    """Build an app with fake brain/STT/TTS and a minimal static dir."""
    from friday.server import create_app

    static = tmp_path / "friday" / "static"
    (static / "assets").mkdir(parents=True, exist_ok=True)
    (static / "index.html").write_text("<!doctype html><title>FRIDAY</title>", encoding="utf-8")
    (static / "assets" / "favicon.svg").write_text(
        "<svg xmlns='http://www.w3.org/2000/svg'></svg>", encoding="utf-8"
    )
    brain, stt, tts = FakeBrain(), FakeSTT(), FakeTTS()
    app = create_app(cfg, brain=brain, tts=tts, stt=stt)
    return SimpleNamespace(app=app, brain=brain, stt=stt, tts=tts, cfg=cfg, state=app.state.friday)


@pytest.fixture
def client(api_env):
    from fastapi.testclient import TestClient

    with TestClient(api_env.app) as test_client:
        yield test_client
