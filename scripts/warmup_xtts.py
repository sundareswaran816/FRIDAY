#!/usr/bin/env python3
"""Prepare XTTS v2 (optional offline Irish-accent voice cloning).

Checks your reference clip and downloads the XTTS v2 weights into
``models/tts`` (TTS_HOME) the first time.  Needs the optional extra:

    uv sync --extra xtts
    uv run python scripts/warmup_xtts.py

See docs/VOICE.md before choosing a reference clip: use your own voice or a
recording you have explicit permission to use.  Don't clone somebody else's
voice without their consent.
"""

from __future__ import annotations

import os
import sys
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def check_reference(path: Path) -> bool:
    if not path.exists():
        print(f"  [!!] Reference clip not found: {path}")
        print("       Record 10-20 seconds of clean, natural speech from ONE speaker")
        print("       (24 kHz+ mono WAV, quiet room, no music) and save it there.")
        print("       Use your own voice, or a voice you have explicit permission to clone.")
        return False
    try:
        with wave.open(str(path), "rb") as wf:
            channels = wf.getnchannels()
            rate = wf.getframerate()
            seconds = wf.getnframes() / float(rate or 1)
    except Exception as exc:
        print(f"  [!!] Couldn't read {path.name} as PCM WAV ({exc}). Convert it to WAV first.")
        return False
    print(f"  Reference clip: {path.name} — {seconds:.1f}s, {rate} Hz, {channels} channel(s)")
    ok = True
    if seconds < 8:
        print("  [!!] That clip is short; 10-20 seconds gives XTTS much more to work with.")
        ok = False
    elif seconds > 30:
        print("  [~] That clip is long; XTTS only uses the first ~30 seconds.")
    if rate < 22050:
        print("  [~] Low sample rate — 24 kHz or higher sounds noticeably cleaner.")
    if channels > 1:
        print("  [~] Stereo file — XTTS handles it, but mono is recommended.")
    return ok


def main() -> int:
    from friday.config import load_config

    os.environ.setdefault("TTS_HOME", str(ROOT / "models" / "tts"))
    cfg = load_config()
    ref = cfg.xtts_reference_path
    print()
    print("  F.R.I.D.A.Y. — XTTS v2 warm-up (offline Irish voice cloning)")
    print("  ---------------------------------------------------------------")
    if not check_reference(ref):
        print("\n  Fix the reference clip first, then run this again.")
        return 1
    try:
        from TTS.api import TTS  # type: ignore[import-not-found]
    except Exception as exc:
        print(f"  [!!] coqui-tts isn't installed ({exc}). Run: uv sync --extra xtts")
        return 1

    print("  Loading / downloading XTTS v2 weights into models/tts (one-time, ~1.8 GB) ...")
    try:
        tts = TTS(model_name="tts_models/multilingual/multi-dataset/xtts_v2", progress_bar=True)
    except Exception as exc:
        print(f"  [!!] XTTS setup failed: {exc}")
        return 1

    out = ROOT / "data" / "xtts-test.wav"
    out.parent.mkdir(parents=True, exist_ok=True)
    try:
        tts.tts_to_file(
            text="Right, boss. Systems are up and I'm running fully offline.",
            speaker_wav=str(ref),
            language="en",
            file_path=str(out),
        )
    except Exception as exc:
        print(f"  [!!] Test synthesis failed: {exc}")
        return 1
    print(f"  [ok] Test clip written to {out}")
    print("  Set [voice].engine = \"xtts\" (or leave \"auto\") in config/friday.toml.")
    print("  XTTS is slow on CPU — expect several seconds per sentence.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
