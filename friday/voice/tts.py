"""Text-to-speech engines for F.R.I.D.A.Y.

Engines (selected by ``[voice].engine``):

* ``piper``  - fast local neural TTS (default voice en_GB-cori-high, British English)
* ``xtts``   - offline zero-shot voice cloning with coqui-tts XTTS v2 using a
               user-supplied Irish female reference clip (true Irish accent)
* ``edge``   - ONLINE Microsoft Edge neural voice en-IE-EmilyNeural (opt-in only)
* ``browser``- the browser's built-in speechSynthesis (Web Speech API)
* ``auto``   - XTTS if installed + reference clip present, else Piper, else browser

Piper has no Irish voice.  The only offline route to an Irish *female* accent
here is XTTS zero-shot cloning from a reference clip you provide yourself;
see docs/VOICE.md.  Nothing here downloads or ships copyrighted audio.
"""

from __future__ import annotations

import asyncio
import importlib.util
import io
import logging
import re
import threading
import wave
from typing import Any

from friday.config import Config

logger = logging.getLogger("friday.tts")


class TTSError(RuntimeError):
    """Friendly, speakable TTS error."""


# ---------------------------------------------------------------------------
# Streaming sentence splitting (for low-latency speech while tokens arrive)
# ---------------------------------------------------------------------------
_BOUNDARY = re.compile(r"(?:[.!?]+[\"')\]]*(?:\s+|\n+)|\n+)")
_ABBREVIATIONS = {"mr", "mrs", "ms", "dr", "prof", "sr", "jr", "st", "vs", "etc", "e.g", "i.e"}
_WHITESPACE = re.compile(r"\s+")


def _speakable(text: str) -> str:
    """Light markdown cleanup so TTS doesn't read asterisks and backticks aloud."""
    cleaned = text.replace("*", "").replace("`", "")
    cleaned = re.sub(r"^\s*#{1,6}\s+", "", cleaned)
    cleaned = re.sub(r"^\s*[-•]\s+", "", cleaned)
    return _WHITESPACE.sub(" ", cleaned).strip()


class SentenceStreamSplitter:
    """Incrementally split streamed LLM text into speakable sentences."""

    def __init__(self, max_chars: int = 320):
        self._buf = ""
        self._max = max(80, int(max_chars))

    def feed(self, piece: str) -> list[str]:
        if not piece:
            return []
        self._buf += piece
        out: list[str] = []
        search_from = 0
        while True:
            match = _BOUNDARY.search(self._buf, search_from)
            if not match:
                break
            chunk = self._buf[: match.end()].strip()
            if chunk.endswith("."):
                last_word = re.findall(r"[A-Za-z.]+", chunk[:-1])
                if last_word and last_word[-1].lower() in _ABBREVIATIONS:
                    search_from = match.end()
                    continue
            clean = _speakable(chunk)
            self._buf = self._buf[match.end():]
            search_from = 0
            if clean:
                out.append(clean)
        if len(self._buf) > self._max:
            cut = self._buf.rfind(" ", 0, self._max)
            if cut <= 0:
                cut = self._max
            chunk, self._buf = self._buf[:cut], self._buf[cut:]
            clean = _speakable(chunk)
            if clean:
                out.append(clean)
        return out

    def flush(self) -> str | None:
        clean = _speakable(self._buf)
        self._buf = ""
        return clean or None


def split_for_speech(text: str) -> list[str]:
    """Split a complete reply into speakable sentences."""
    splitter = SentenceStreamSplitter()
    chunks = splitter.feed((text or "").strip() + "\n")
    tail = splitter.flush()
    if tail:
        chunks.append(tail)
    return [c for c in chunks if c.strip()]


# ---------------------------------------------------------------------------
# Engine helpers
# ---------------------------------------------------------------------------
def _module_available(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except Exception:
        return False


def _pcm16_to_wav(samples: Any, sample_rate: int) -> bytes:
    """Convert a float sequence (-1..1) into 16-bit mono WAV bytes."""
    import array

    floats = list(samples)
    pcm = array.array("h")
    for value in floats:
        if value > 1.0:
            value = 1.0
        elif value < -1.0:
            value = -1.0
        pcm.append(int(round(value * 32767.0)))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(int(sample_rate or 24000))
        wav.writeframes(pcm.tobytes())
    return buf.getvalue()


class TextToSpeech:
    def __init__(self, config: Config):
        self.config = config
        self._piper: Any = None
        self._piper_module: Any = None
        self._piper_cls: Any = None
        self._piper_error: str | None = None
        self._xtts: Any = None
        self._xtts_error: str | None = None
        self._lock = threading.Lock()
        self._engine, self._mode, self._reason, self._note = self._resolve_engine()

    # ------------------------------------------------------------- selection
    def _piper_ready(self) -> bool:
        has_module = _module_available("piper_tts") or _module_available("piper")
        return has_module and self.config.piper_model_path.exists()

    def _xtts_ready(self) -> bool:
        return _module_available("TTS") and self.config.xtts_reference_path.exists()

    def _resolve_engine(self) -> tuple[str, str, str | None, str | None]:
        v = self.config.voice
        requested = v.engine
        piper_note = (
            "Piper's en_GB-cori-high is British English, not Irish. "
            "For an Irish accent, switch to XTTS with your own reference clip (docs/VOICE.md)."
        )

        if requested == "auto":
            if self._xtts_ready():
                return "xtts", "local", None, None
            if self._piper_ready():
                return "piper", "local", None, piper_note
            if not self.config.piper_model_path.exists():
                reason = (
                    "No local neural voice is installed yet. Run scripts\\download_voices.py "
                    "once while online (Piper), or set up XTTS for an Irish accent (docs/VOICE.md). "
                    "Using your browser's voice in the meantime."
                )
            else:
                reason = "The Piper TTS package isn't installed. Run scripts\\setup.ps1."
            return "browser", "browser", reason, None

        if requested == "piper":
            if self._piper_ready():
                return "piper", "local", None, piper_note
            if not self.config.piper_model_path.exists():
                reason = (
                    f"Piper voice '{v.piper_voice}' isn't downloaded yet. "
                    "Run scripts\\download_voices.py while online. Using the browser voice meanwhile."
                )
            else:
                reason = "The Piper TTS package isn't installed. Run scripts\\setup.ps1."
            return "browser", "browser", reason, None

        if requested == "xtts":
            if self._xtts_ready():
                return "xtts", "local", None, None
            if not _module_available("TTS"):
                reason = (
                    "coqui-tts (XTTS) isn't installed. Run scripts\\install_xtts.ps1 — it's a big "
                    "download. See docs/VOICE.md. Using the browser voice meanwhile."
                )
            elif not self.config.xtts_reference_path.exists():
                reason = (
                    "XTTS needs a 10–20 second Irish female reference clip at "
                    "models/voices/friday_irish_reference.wav. See docs/VOICE.md. "
                    "Using the browser voice meanwhile."
                )
            else:
                reason = "XTTS isn't available. See docs/VOICE.md."
            return "browser", "browser", reason, None

        if requested == "edge":
            if not v.allow_online_fallback:
                reason = (
                    "The edge-tts voice (en-IE-EmilyNeural) is online-only, so it stays off until "
                    "[voice].allow_online_fallback = true in the config."
                )
                return "browser", "browser", reason, None
            if _module_available("edge_tts"):
                return "edge", "online", None, "Online voice: generated by Microsoft Edge's speech service."
            reason = "edge-tts isn't installed. Run: uv sync --extra edge"
            return "browser", "browser", reason, None

        return "browser", "browser", "Using the browser's built-in speechSynthesis voice.", None

    # ---------------------------------------------------------------- status
    @property
    def engine(self) -> str:
        return self._engine

    @property
    def mode(self) -> str:
        return self._mode

    @property
    def local_available(self) -> bool:
        """True when a server-side engine (Piper / XTTS / opt-in edge) is active."""
        return self._engine != "browser"

    @property
    def mime_type(self) -> str:
        return "audio/mpeg" if self._engine == "edge" else "audio/wav"

    def _voice_label(self) -> str:
        v = self.config.voice
        if self._engine == "piper":
            return f"Piper · {v.piper_voice} (British English)"
        if self._engine == "xtts":
            return "XTTS v2 · your Irish reference clip"
        if self._engine == "edge":
            return f"Edge Neural · {v.edge_voice} (online)"
        return "Browser speechSynthesis"

    def status(self) -> dict[str, Any]:
        return {
            "engine": self._engine,
            "requested": self.config.voice.engine,
            "mode": self._mode,
            "available": self.local_available,
            "voice": self._voice_label(),
            "piper_voice": self.config.voice.piper_voice,
            "piper_installed": self._piper_ready(),
            "xtts_reference": str(self.config.xtts_reference_path),
            "xtts_reference_present": self.config.xtts_reference_path.exists(),
            "edge_voice": self.config.voice.edge_voice,
            "allow_online_fallback": bool(self.config.voice.allow_online_fallback),
            "speed": float(self.config.voice.speed),
            "reason": self._reason,
            "note": self._note,
            "loaded": bool(self._piper is not None or self._xtts is not None),
        }

    # ---------------------------------------------------------------- warmup
    def warmup(self) -> None:
        """Load the active engine ahead of the first spoken reply."""
        try:
            if self._engine == "piper":
                self._ensure_piper()
            elif self._engine == "xtts":
                self._ensure_xtts()
        except TTSError as exc:
            logger.info("TTS warmup skipped: %s", exc)

    # ---------------------------------------------------------------- piper
    def _import_piper(self) -> None:
        if self._piper_module is not None:
            return
        mod = None
        try:
            import piper_tts as mod  # type: ignore[import-not-found]
        except Exception:
            try:
                import piper as mod  # type: ignore[import-not-found,no-redef]
            except Exception as exc:
                raise TTSError("The Piper TTS package isn't installed. Run scripts\\setup.ps1.") from exc
        self._piper_module = mod
        self._piper_cls = getattr(mod, "PiperVoice", None) or getattr(
            getattr(mod, "voice", None), "PiperVoice", None
        )
        if self._piper_cls is None:
            raise TTSError("The installed Piper package doesn't expose PiperVoice.")

    def _ensure_piper(self) -> Any:
        if self._piper is not None:
            return self._piper
        if self._piper_error:
            raise TTSError(self._piper_error)
        with self._lock:
            if self._piper is not None:
                return self._piper
            model = self.config.piper_model_path
            cfg_path = self.config.piper_config_path
            if not model.exists():
                self._piper_error = (
                    f"Piper voice '{self.config.voice.piper_voice}' isn't downloaded yet. "
                    "Run scripts\\download_voices.py while online."
                )
                raise TTSError(self._piper_error)
            try:
                self._import_piper()
                kwargs: dict[str, Any] = {}
                if cfg_path.exists():
                    kwargs["config_path"] = str(cfg_path)
                self._piper = self._piper_cls.load(str(model), **kwargs)
            except TTSError as exc:
                self._piper_error = str(exc)
                raise
            except Exception as exc:
                logger.exception("Failed to load Piper voice")
                self._piper_error = f"Piper wouldn't load, boss: {exc}"
                raise TTSError(self._piper_error) from exc
        return self._piper

    def _synth_piper(self, text: str) -> bytes:
        voice = self._ensure_piper()
        syn_config = None
        syn_cls = getattr(self._piper_module, "SynthesisConfig", None)
        if syn_cls is not None:
            try:
                # Piper's length_scale: >1 is slower, <1 is faster.
                syn_config = syn_cls(length_scale=1.0 / float(self.config.voice.speed))
            except Exception:
                syn_config = None
        buf = io.BytesIO()
        try:
            with wave.open(buf, "wb") as wav_file:
                try:
                    voice.synthesize_wav(text, wav_file, syn_config=syn_config)
                except TypeError:
                    voice.synthesize_wav(text, wav_file)
        except TTSError:
            raise
        except Exception as exc:
            logger.exception("Piper synthesis failed")
            raise TTSError("The local voice couldn't speak that just now, boss.") from exc
        data = buf.getvalue()
        if len(data) <= 44:
            raise TTSError("The local voice came back empty, boss.")
        return data

    # ----------------------------------------------------------------- xtts
    def _ensure_xtts(self) -> Any:
        if self._xtts is not None:
            return self._xtts
        if self._xtts_error:
            raise TTSError(self._xtts_error)
        with self._lock:
            if self._xtts is not None:
                return self._xtts
            reference = self.config.xtts_reference_path
            if not reference.exists():
                self._xtts_error = (
                    "XTTS needs a 10–20 second Irish female reference clip at "
                    "models/voices/friday_irish_reference.wav. See docs/VOICE.md."
                )
                raise TTSError(self._xtts_error)
            try:
                import os

                os.environ.setdefault("TTS_HOME", str(self.config.root / "models" / "tts"))
                from TTS.api import TTS  # type: ignore[import-not-found]
            except Exception as exc:
                self._xtts_error = (
                    "coqui-tts (XTTS) isn't installed. Run scripts\\install_xtts.ps1 — see docs/VOICE.md."
                )
                raise TTSError(self._xtts_error) from exc
            try:
                tts = TTS(model_name="tts_models/multilingual/multi-dataset/xtts_v2", progress_bar=False)
                try:
                    import torch  # type: ignore[import-not-found]

                    if torch.cuda.is_available():
                        tts.to("cuda")
                except Exception:
                    pass
                self._xtts = tts
            except Exception as exc:
                logger.exception("Failed to load XTTS")
                self._xtts_error = (
                    "XTTS wouldn't load (the model may not be downloaded yet). "
                    "See docs/VOICE.md."
                )
                raise TTSError(self._xtts_error) from exc
        return self._xtts

    def _synth_xtts(self, text: str) -> bytes:
        tts = self._ensure_xtts()
        reference = str(self.config.xtts_reference_path)
        language = "en"
        try:
            try:
                samples = tts.tts(text=text, speaker_wav=reference, language=language, speed=float(self.config.voice.speed))
            except TypeError:
                samples = tts.tts(text=text, speaker_wav=reference, language=language)
        except TTSError:
            raise
        except Exception as exc:
            logger.exception("XTTS synthesis failed")
            raise TTSError("XTTS couldn't speak that just now, boss.") from exc
        if samples is None or len(samples) == 0:
            raise TTSError("XTTS came back empty, boss.")
        try:
            sample_rate = int(getattr(getattr(tts, "synthesizer", None), "output_sample_rate", 24000) or 24000)
            return _pcm16_to_wav(samples, sample_rate)
        except Exception as exc:
            raise TTSError("XTTS produced audio I couldn't package, boss.") from exc

    # ----------------------------------------------------------------- edge
    async def _synth_edge(self, text: str) -> bytes:
        try:
            import edge_tts  # type: ignore[import-not-found]
        except Exception as exc:
            raise TTSError("edge-tts isn't installed. Run: uv sync --extra edge") from exc
        speed_delta = int(round((float(self.config.voice.speed) - 1.0) * 100))
        rate = f"{speed_delta:+d}%"
        communicate = edge_tts.Communicate(text, self.config.voice.edge_voice, rate=rate)
        buf = io.BytesIO()
        try:
            async for chunk in communicate.stream():
                if chunk.get("type") == "audio" and chunk.get("data"):
                    buf.write(chunk["data"])
        except Exception as exc:
            raise TTSError("The online voice couldn't be reached, boss.") from exc
        data = buf.getvalue()
        if not data:
            raise TTSError("The online voice returned no audio, boss.")
        return data

    # ------------------------------------------------------------- synthesis
    async def synthesize_async(self, text: str) -> bytes:
        text = (text or "").strip()
        if not text:
            return b""
        if self._engine == "piper":
            return await asyncio.to_thread(self._synth_piper, text)
        if self._engine == "xtts":
            return await asyncio.to_thread(self._synth_xtts, text)
        if self._engine == "edge":
            return await self._synth_edge(text)
        raise TTSError("No server-side voice is active, boss.")

    def synthesize(self, text: str) -> bytes:
        """Synchronous synthesis (Piper / XTTS).  edge-tts is async-only."""
        text = (text or "").strip()
        if not text:
            return b""
        if self._engine == "piper":
            return self._synth_piper(text)
        if self._engine == "xtts":
            return self._synth_xtts(text)
        if self._engine == "edge":
            raise TTSError("The online edge-tts voice is async-only; use synthesize_async.")
        raise TTSError("No server-side voice is active, boss.")
