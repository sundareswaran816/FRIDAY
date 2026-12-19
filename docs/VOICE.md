# F.R.I.D.A.Y. — Voice & Accent Guide

F.R.I.D.A.Y.'s persona is an Irish secretary: composed, direct, practical, with a dry warmth
and a light Kerry lilt in her turns of phrase. Her *voice* is chosen separately from her
*writing*. This page is the honest guide to what is actually available offline.

## Short answer

| Engine (`[voice].engine`) | Accent | Offline? | Setup | Speed (CPU) | Default? |
|---|---|---|---|---|---|
| `piper` — `en_GB-cori-high` | **British English** (female) — *not Irish* | Yes, after a one-time download | `scripts\download_voices.py` | Fast (well under 1 s per sentence) | Yes (via `auto`) |
| `xtts` — XTTS v2 + your reference clip | **Whatever your clip is** — an Irish female clip gives an Irish female voice | Yes, after install + download | `scripts\install_xtts.ps1` + a 10–20 s clip you supply | Slow on CPU (several seconds per sentence); GPU recommended | No — opt in (or `auto` picks it when ready) |
| `edge` — `en-IE-EmilyNeural` | **Irish (en-IE)**, native neural voice | **No — online only** | `uv sync --extra edge`, explicit opt-in | ~1 s (network) | No — disabled by default |
| `browser` — Web Speech API | Whatever browser/OS voices exist (Edge often lists `en-IE` voices; many natural voices are cloud-backed) | Depends on voice | None | Instant | Fallback when no local engine is ready |

**The plain truth:** Piper, the fast offline engine, does **not** ship an Irish voice — its
`en_GB-cori-high` voice is British English. The only *fully offline* way to get an Irish
female accent with this project is **XTTS v2 zero-shot cloning from a reference clip you
provide**. The easiest native Irish voice (`en-IE-EmilyNeural` via `edge-tts`) requires
sending the reply text to Microsoft's speech service, so it is off unless you explicitly
opt in. F.R.I.D.A.Y. will always tell you in the HUD (Voice card + Settings) which engine
is active and why, with no silent switching.

---

## 1. Default: Piper (`en_GB-cori-high`) — fast, local, British English

* Engine: [Piper](https://github.com/OHF-Voice/piper1-gpl) (`piper-tts` package), voice
  `en_GB-cori-high` from [rhasspy/piper-voices](https://huggingface.co/rhasspy/piper-voices).
* Files: `models/piper/en_GB-cori-high.onnx` + `en_GB-cori-high.onnx.json` (~114 MB total).
* Download once, online:

  ```powershell
  uv run python scripts\download_voices.py
  # or just the voice:
  uv run python scripts\download_voices.py --skip-whisper
  ```

* Config:

  ```toml
  [voice]
  engine = "piper"          # or "auto" — picks Piper when XTTS isn't set up
  speed = 1.0               # 0.5 (slow) … 2.0 (fast)
  piper_voice = "en_GB-cori-high"
  ```

* After the download, Piper is 100% offline. Replies are streamed sentence by sentence,
  so speech starts as soon as the first sentence is synthesized.
* Want a different Piper voice? Any name from the `rhasspy/piper-voices` repository works
  with `uv run python scripts\download_voices.py --voice <name>` (the name must look like
  `en_GB-<name>-<quality>`); set `piper_voice` to match. There is still no Irish voice in
  Piper's catalog.

---

## 2. Offline Irish accent: XTTS v2 zero-shot cloning (optional)

This is the recommended route if "offline" and "Irish female accent" are both hard
requirements. It clones the *timbre and accent* of a short reference recording, so an
Irish female reference clip produces an Irish female voice.

* Engine: [coqui-tts](https://github.com/idiap/coqui-ai-TTS) XTTS v2
  (`tts_models/multilingual/multi-dataset/xtts_v2`), optional dependency group `xtts`.
* You supply: `models/voices/friday_irish_reference.wav` — 10–20 seconds of one Irish
  female speaker. This repository ships **no** voice samples.
* Install (large: PyTorch + coqui-tts, then ~1.8 GB XTTS weights):

  ```powershell
  powershell -ExecutionPolicy Bypass -File scripts\install_xtts.ps1
  ```

  The script installs the `xtts` extra, checks your reference clip, and runs
  `scripts\warmup_xtts.py`, which downloads the weights into `models\tts` (via
  `TTS_HOME`) and writes a test line to `data\xtts-test.wav`.

* Config:

  ```toml
  [voice]
  engine = "xtts"           # or "auto": prefers XTTS when installed + reference present
  speed = 1.0
  xtts_reference = "models/voices/friday_irish_reference.wav"
  ```

### Recording a good reference clip

* **10–20 seconds** of one speaker talking naturally and unhurriedly (not a robot voice,
  not shouted, not whispering). Reading a few sentences about your day works well.
* **Quiet room**, no music, no echo, no fans; phone or headset mic at a comfortable
  distance. No clipping.
* **Format:** PCM WAV, mono preferred, 24 kHz or higher (22.05 kHz works but sounds
  duller). If you record `.m4a`/`.mp3`, convert it (Audacity → Export as WAV).
* **Consistency:** XTTS copies the clip's accent, pace and energy. A flat, bored read
  produces a flat voice. A composed, lightly warm read matches F.R.I.D.A.Y.'s persona.

### Consent and copyright — read this

* Use **your own voice**, or a clip recorded by someone who has given you explicit
  permission to clone their voice for this purpose.
* Do **not** feed film, TV, YouTube or podcast audio of an actor or presenter into it.
  F.R.I.D.A.Y.'s persona notes mention a Kerry Condon *tone reference* for the writing
  style; that is not a licence — and this project intentionally ships no actor audio and
  no cloned celebrity voice.
* Voice cloning is regulated in some places (and simply unfair in most). Keep the clip
  and its use local and consensual.

### Performance & caveats

* XTTS v2 is a large model. On a CPU-only machine expect **several seconds per sentence**
  (roughly 0.5–1.5× real-time or slower depending on the CPU). Replies still stream
  sentence by sentence, but speech lags behind the text. A CUDA GPU is used automatically
  when `torch.cuda.is_available()`.
* First call after install downloads weights; `scripts\warmup_xtts.py` does that ahead of
  time. `models/tts` keeps them inside the project.
* coqui-tts XTTS v2 weights are released under the **Coqui Public Model License (CPML)** —
  non-commercial use. Review it before commercial use. Coqui-tts wheels can lag behind
  very new Python/torch releases; if `uv sync --extra xtts` fails on Python 3.13, try
  `uv venv --python 3.11` in a separate checkout or fall back to Piper / opt-in edge.
* Accent fidelity depends mostly on how clean and representative the reference clip is.

---

## 3. Online-only native Irish voice: `edge-tts` (`en-IE-EmilyNeural`)

If you are willing to be online for speech, Microsoft Edge's neural voice
`en-IE-EmilyNeural` is a natural Irish female voice with zero setup beyond a small Python
package. It sends the reply text to Microsoft's online speech service to synthesize audio
— **not offline, not private**.

```powershell
uv sync --extra edge
```

```toml
[voice]
engine = "edge"
edge_voice = "en-IE-EmilyNeural"
allow_online_fallback = true      # required gate; the engine refuses to run without it
```

* `allow_online_fallback = false` (the default) keeps `edge` completely disabled — the
  engine falls back to the browser voice and explains why in the HUD.
* `engine = "auto"` never selects `edge`; you must ask for it explicitly.
* If the network is down mid-reply, the engine reports the failure to the HUD; it does
  not silently send anything elsewhere.

---

## 4. Browser voice fallback (`speechSynthesis`)

When no server-side engine is ready (models not downloaded yet, or `engine = "browser"`),
the HUD falls back to the browser's Web Speech API:

* It prefers a voice with language `en-IE`, then `en-GB`, then any `en*`. In Settings you
  can pin a specific voice for the fallback.
* Rate and pitch are adjustable in Settings (browser voices only).
* Many "Natural/Online" browser voices in Edge are actually cloud-backed; classic SAPI
  voices are local but robotic. The HUD does not claim the browser voice is offline — the
  Voice card always shows the active engine.

---

## 5. How speech flows

```
reply text ──► sentence splitter ──► Piper / XTTS / edge
                                         │
                         base64 audio chunks over WebSocket
                                         ▼
                          HUD audio queue (plays in order, Esc stops)
   (or, when no server engine: whole reply handed to browser speechSynthesis)
```

* Streaming: LLM tokens are split into sentences on the fly and synthesized as soon as a
  sentence boundary appears, so F.R.I.D.A.Y. starts speaking quickly.
* Stop/barge-in: sending a new message or pressing Esc/Stop clears the queue, cancels the
  current synthesis task and cuts off browser speech.
* Mute: the HUD sends `speak: false`, so no synthesis work happens for muted replies.

---

## 6. Troubleshooting

| Symptom | Fix |
|---|---|
| Voice pill says `browser` and reason mentions `download_voices` | Run `uv run python scripts\download_voices.py` while online. |
| Piper loads but no sound is heard | Click the page once (browser autoplay policy), check the Windows volume mixer and output device. |
| XTTS chosen but falls back to browser | The install or reference clip is missing; the HUD's Voice card shows the exact reason. |
| XTTS takes too long | Expected on CPU; switch `engine = "piper"` for day-to-day use. |
| `en-IE` browser voice isn't listed | Install/allow Edge voices, or use the opt-in `edge` engine. |
| `edge` engine says it's gated | Set `[voice].allow_online_fallback = true` and `engine = "edge"`. |
| Speed feels off | `[voice].speed` scales Piper's length and XTTS/edge speed; browser fallback uses Settings → rate/pitch. |
