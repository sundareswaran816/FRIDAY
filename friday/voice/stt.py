"""Local speech-to-text with faster-whisper (CPU int8 by default).

The model is loaded lazily on the first transcription; after the one-time
download it runs fully offline from ``models/whisper``.
"""

from __future__ import annotations

import asyncio
import importlib.util
import io
import logging
import threading
from typing import Any

from friday.config import Config

logger = logging.getLogger("friday.stt")


class STTError(RuntimeError):
    """Friendly, speakable speech-to-text error."""


class SpeechToText:
    def __init__(self, config: Config):
        self.config = config
        self._model: Any = None
        self._lock = threading.Lock()
        self._load_error: str | None = None

    # ------------------------------------------------------------------ status
    @property
    def installed(self) -> bool:
        return importlib.util.find_spec("faster_whisper") is not None

    @property
    def downloaded(self) -> bool:
        try:
            return any(self.config.whisper_dir.rglob("model.bin"))
        except Exception:
            return False

    @property
    def loaded(self) -> bool:
        return self._model is not None

    def status(self) -> dict[str, Any]:
        installed = self.installed
        downloaded = self.downloaded or self.loaded
        if self.loaded:
            available = True
            reason = None
        elif not installed:
            available = False
            reason = "faster-whisper isn't installed. Run scripts\\setup.ps1."
        elif not downloaded:
            available = False
            reason = (
                f"Speech model '{self.config.stt.model}' isn't downloaded yet. "
                "Run scripts\\download_voices.py once while online."
            )
        else:
            available = True
            reason = None
        return {
            "available": available,
            "loaded": self.loaded,
            "model": self.config.stt.model,
            "device": self.config.stt.device,
            "download_dir": str(self.config.whisper_dir),
            "reason": self._load_error or reason,
        }

    # ------------------------------------------------------------------- model
    def _ensure_model(self) -> Any:
        if self._model is not None:
            return self._model
        with self._lock:
            if self._model is not None:
                return self._model
            try:
                from faster_whisper import WhisperModel  # type: ignore[import-not-found]
            except Exception as exc:
                self._load_error = "faster-whisper isn't installed. Run scripts\\setup.ps1."
                raise STTError(self._load_error) from exc
            try:
                self.config.whisper_dir.mkdir(parents=True, exist_ok=True)
                self._model = WhisperModel(
                    self.config.stt.model,
                    device=self.config.stt.device,
                    compute_type=self.config.stt.compute_type,
                    download_root=str(self.config.whisper_dir),
                )
                self._load_error = None
            except Exception as exc:
                logger.exception("Failed to load faster-whisper model")
                self._load_error = (
                    f"I couldn't load the speech model '{self.config.stt.model}'. "
                    "If this is the first run, go online once and run scripts\\download_voices.py."
                )
                raise STTError(self._load_error) from exc
        return self._model

    def warmup(self) -> None:
        """Load the model ahead of the first request (safe to call in a thread)."""
        try:
            self._ensure_model()
        except STTError:
            pass

    # -------------------------------------------------------------- transcribe
    def transcribe(self, audio: bytes, filename: str = "audio.webm") -> str:
        if not audio:
            raise STTError("That recording was empty, boss.")
        model = self._ensure_model()
        stream = io.BytesIO(audio)
        stream.name = filename or "audio.webm"
        try:
            segments, _info = model.transcribe(
                stream,
                language=self.config.stt.language or "en",
                beam_size=1,
                vad_filter=True,
                condition_on_previous_text=False,
                without_timestamps=True,
            )
            text = " ".join(seg.text.strip() for seg in segments if seg.text).strip()
        except STTError:
            raise
        except Exception as exc:
            logger.exception("Transcription failed")
            raise STTError("I couldn't make out that recording, boss.") from exc
        return " ".join(text.split())

    async def transcribe_async(self, audio: bytes, filename: str = "audio.webm") -> str:
        return await asyncio.to_thread(self.transcribe, audio, filename)
