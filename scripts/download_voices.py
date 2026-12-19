#!/usr/bin/env python3
"""One-time online download of F.R.I.D.A.Y.'s local speech models.

Run this ONCE while online (from the project root):

    uv run python scripts/download_voices.py

It fetches, into this project's ``models/`` folder:

* Piper neural voice ``en_GB-cori-high`` (~114 MB)  -> models/piper/
    A fast, fully-offline FEMALE voice with a British (English) accent.
    Piper has no Irish voice; see docs/VOICE.md for the Irish options.
* faster-whisper ``base.en`` (~145 MB)              -> models/whisper/
    Local speech-to-text ("ears") for the mic and wake mode.

Afterwards, F.R.I.D.A.Y. runs with no internet connection at all.
Nothing leaves this machine except the downloads performed by this script.
"""

from __future__ import annotations

import argparse
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

PIPER_BASE = "https://huggingface.co/rhasspy/piper-voices/resolve/main"


def _human(n: float) -> str:
    return f"{n / 1_000_000:.1f} MB"


def _download(url: str, dest: Path, label: str, retries: int = 3) -> bool:
    """Stream ``url`` to ``dest`` with progress, retries and atomic replace."""
    part = dest.with_name(dest.name + ".part")
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "friday-assistant/0.1 (local setup)"})
            with urllib.request.urlopen(req, timeout=60) as resp:
                total = int(resp.headers.get("Content-Length") or 0)
                print(f"  {label}" + (f" ({_human(total)})" if total else ""))
                done = 0
                started = time.monotonic()
                last = 0.0
                with part.open("wb") as fh:
                    while True:
                        chunk = resp.read(1 << 16)
                        if not chunk:
                            break
                        fh.write(chunk)
                        done += len(chunk)
                        now = time.monotonic()
                        if now - last >= 0.4:
                            last = now
                            speed = done / max(now - started, 0.001) / 1_000_000
                            if total:
                                print(
                                    f"\r    {_human(done):>10} / {_human(total)}  ({done * 100 // total:3d}%)  {speed:5.1f} MB/s",
                                    end="", flush=True,
                                )
                            else:
                                print(f"\r    {_human(done):>10}  {speed:5.1f} MB/s", end="", flush=True)
                print()
            if total and done != total:
                raise OSError(f"incomplete download ({done} of {total} bytes)")
            part.replace(dest)
            return True
        except (urllib.error.URLError, OSError, TimeoutError) as exc:
            print(f"\n  attempt {attempt}/{retries} failed: {exc}")
            try:
                part.unlink(missing_ok=True)
            except OSError:
                pass
            if attempt == retries:
                print(f"  [!!] Could not download {label}. Check your connection and run this script again.")
                return False
            time.sleep(1.5 * attempt)
    return False


def download_piper(voice: str, force: bool = False) -> bool:
    from friday.config import load_config

    cfg = load_config()
    parts = voice.split("-")
    if len(parts) != 3 or "_" not in parts[0]:
        print(f"  [!!] '{voice}' doesn't look like a Piper voice name (expected e.g. en_GB-cori-high).")
        return False
    lang, name, quality = parts
    prefix = f"{PIPER_BASE}/{lang.split('_')[0]}/{lang}/{name}/{quality}/{voice}"
    out_dir = cfg.piper_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    ok = True
    for suffix in (".onnx", ".onnx.json"):
        dest = out_dir / f"{voice}{suffix}"
        if dest.exists() and dest.stat().st_size > 1000 and not force:
            print(f"  [ok] {dest.relative_to(ROOT)} already present ({_human(dest.stat().st_size)})")
            continue
        ok = _download(prefix + suffix, dest, f"{voice}{suffix}") and ok
    return ok


def download_whisper(model: str, force: bool = False) -> bool:
    from friday.config import load_config

    cfg = load_config()
    out_dir = cfg.whisper_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    if not force and any(out_dir.rglob("model.bin")):
        print(f"  [ok] faster-whisper model already present in {out_dir.relative_to(ROOT)}")
        return True
    try:
        from faster_whisper import WhisperModel  # type: ignore[import-not-found]
    except Exception as exc:
        print(f"  [!!] faster-whisper isn't installed ({exc}). Run: uv sync --extra dev")
        return False
    print(f"  Downloading faster-whisper '{model}' into {out_dir.relative_to(ROOT)} ...")
    try:
        WhisperModel(model, device="cpu", compute_type="int8", download_root=str(out_dir))
    except Exception as exc:
        print(
            f"  [!!] Whisper download failed: {exc}\n"
            "       Check that huggingface.co is reachable, then run this script again."
        )
        return False
    print("  [ok] speech-to-text model ready")
    return True


def main(argv: list[str] | None = None) -> int:
    from friday.config import load_config

    cfg = load_config()
    parser = argparse.ArgumentParser(description="Download F.R.I.D.A.Y.'s local Piper + Whisper models (one-time, online).")
    parser.add_argument("--voice", default=cfg.voice.piper_voice, help="Piper voice name (default from config: %(default)s)")
    parser.add_argument("--stt-model", default=cfg.stt.model, help="faster-whisper model (default from config: %(default)s)")
    parser.add_argument("--skip-piper", action="store_true", help="Don't download the Piper voice")
    parser.add_argument("--skip-whisper", action="store_true", help="Don't download the faster-whisper model")
    parser.add_argument("--force", action="store_true", help="Re-download files that already exist")
    args = parser.parse_args(argv)

    print()
    print("  F.R.I.D.A.Y. voice pack download")
    print("  --------------------------------")
    print(f"  Project: {ROOT}")
    print("  Everything lands in .\\models\\ — after this, voice runs offline.")
    if args.voice.startswith("en_GB") or args.voice.startswith("en_US"):
        print("  Note: Piper voices are British/US English. Piper has no Irish voice;")
        print("        see docs/VOICE.md for the offline Irish option (XTTS + your clip).")
    print()

    ok = True
    if not args.skip_piper:
        print("  [1/2] Piper text-to-speech voice")
        ok = download_piper(args.voice, force=args.force) and ok
    if not args.skip_whisper:
        print("  [2/2] faster-whisper speech-to-text model")
        ok = download_whisper(args.stt_model, force=args.force) and ok

    print()
    if ok:
        print("  Done. Start F.R.I.D.A.Y. with:  uv run friday")
        return 0
    print("  Finished with errors — see messages above.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
