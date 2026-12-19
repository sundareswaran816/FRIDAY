# F.R.I.D.A.Y.

**Female Replacement Intelligent Digital Assistant Youth** — an offline-first, blue-themed
AI voice assistant for your own PC, with a holographic HUD, instant skills that never touch
an LLM, a local streaming brain (Ollama / LM Studio / llama.cpp), local ears
(faster-whisper), a local voice (Piper), and browser wake-word listening.

F.R.I.D.A.Y. is written as an Irish secretary and chief-of-staff: direct, composed,
practical, quietly loyal, with dry wit and the odd "grand", "right" or "no bother".
Replies are short, speakable sentences meant to be heard, not read.

> ### About the Irish accent — straight answer
> - **Piper** (the default offline voice, `en_GB-cori-high`) is **British English, not Irish**.
> - The only **fully offline Irish female** route here is optional **XTTS v2 zero-shot
>   cloning** from a 10–20 second Irish reference clip *you* supply
>   (`scripts\install_xtts.ps1`, heavy, slow on CPU).
> - `en-IE-EmilyNeural` via `edge-tts` is a native Irish voice but is **online-only** and
>   disabled by default.
> - No voice samples ship with this repo and no actor's voice is cloned. The persona's tone
>   reference is a *writing* note only.
>
> Full details, recording guide and consent notes: **[docs/VOICE.md](docs/VOICE.md)**.
> The HUD's Voice card always tells you which engine is active and why.

---

## Features

* **Offline-first.** After a one-time model download, voice input, voice output, the brain
  and all data live on this PC. No accounts, no API keys, no telemetry, no CDNs. The server
  binds to `127.0.0.1` only.
* **Instant skills (no AI call)** — deterministic regex handlers for conversation, time &
  date, reminders, notes, long-term memory, system vitals, opening whitelisted apps, media
  & volume keys, locking the PC, screenshots, quick maths and (opt-in) weather. They keep
  working when the LLM is offline.
* **Local streaming brain.** Any OpenAI-compatible server on loopback works — Ollama
  (default `http://127.0.0.1:11434/v1`), LM Studio, llama.cpp. Models are discovered
  automatically from `/models` against a fallback list; remote endpoints are refused unless
  you opt in. Tokens stream to the HUD and are spoken sentence by sentence.
* **Local ears.** Hold-to-talk or click-to-talk mic (`MediaRecorder` → faster-whisper
  `base.en`, CPU int8) plus an **always-listening wake mode** with RMS voice-activity
  detection: say *"Friday, what time is it?"* and only clips containing the wake word are
  acted on.
* **Local voice.** Piper neural TTS streamed as per-sentence WAV over the WebSocket, with
  a browser `speechSynthesis` fallback and graceful stop/barge-in.
* **Blue holographic HUD.** Rotating rings, hex-framed avatar, scanlines, live waveform,
  vitals meters, module status, transmission log with intent chips, memory drawer, settings.
  The avatar is the bundled illustration re-coloured from magenta to cobalt/cyan by
  `scripts/recolor_avatar.py`.
* **Memory that persists.** SQLite (`data/friday.db`) stores chat history, facts you ask
  her to remember, notes and reminders. Reminders fire from a server scheduler and are
  announced live with a chime and spoken alert.
* **Zero frontend dependencies.** Vanilla HTML/CSS/JS with local system fonts.

---

## Requirements

* Windows 10/11 (skills like app-launching, media keys, lock and screenshots are
  Windows-specific; the core chat/HUD works anywhere Python runs).
* [uv](https://docs.astral.sh/uv/) (manages Python 3.13 and the environment).
* Chrome or Edge for microphone features (wake mode needs `MediaRecorder` + Web Audio).
* Optional: [Ollama](https://ollama.com/) for open-ended conversation.
* ~400 MB disk for the speech models; ~2–6 GB more if you add a local LLM.

---

## Quick start (Windows)

```powershell
# from the folder where you cloned or copied this repo:
cd FRIDAY

# 1. One-time setup: Python 3.13 venv + deps, then downloads Piper + faster-whisper models
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1

# 2. Optional: give the brain a model (needs Ollama; pick one that fits your RAM)
powershell -ExecutionPolicy Bypass -File scripts\pull-models.ps1           # qwen2.5:3b-instruct
powershell -ExecutionPolicy Bypass -File scripts\pull-models.ps1 -Tiny     # qwen2.5:0.5b-instruct

# 3. Start F.R.I.D.A.Y. (opens http://127.0.0.1:8765 in your browser)
uv run friday
# or
powershell -ExecutionPolicy Bypass -File scripts\start.ps1
```

Manual equivalent of step 1:

```powershell
uv sync --extra dev
uv run python scripts\download_voices.py        # Piper en_GB-cori-high + faster-whisper base.en
```

No Ollama yet? Everything except open-ended chat still works: the HUD shows BRAIN offline
and F.R.I.D.A.Y. says so gracefully, while all instant skills keep answering.

### Ideas to try

| Say or type | What happens |
|---|---|
| `Friday, what time is it?` | Instant answer, no LLM |
| `remind me in 10 minutes to check the oven` | Reminder set; announced + spoken when due |
| `remind me to call mam at 6pm` | Reminder for 6:00 PM (rolls to tomorrow if past) |
| `take a note: buy milk` / `show my notes` | Notes skill (also in the Memory drawer) |
| `remember that I like tea` | Saved to long-term memory and injected into the brain's system prompt |
| `what do you remember about me` / `forget about my sister` | Recall / forget |
| `system status`, `cpu usage`, `disk space`, `battery` | Live vitals |
| `open notepad`, `open chrome` | Launches whitelisted apps |
| `volume up`, `mute`, `pause the music`, `next track` | Media keys |
| `lock the pc` | Locks the workstation |
| `take a screenshot` | Saves `data/screenshots/friday-shot.png` (needs Pillow) |
| `what's 12 times 7`, `15% of 240`, `square root of 144` | Safe arithmetic |
| `help`, `who are you`, `thanks`, `clear the chat` | Conversation skills |
| anything else | Streamed from your local LLM |

---

## CLI & environment

```
uv run friday [--config PATH] [--host HOST] [--port PORT] [--no-browser]
```

| Option | Meaning |
|---|---|
| `--config` | Path to `friday.toml` (default `config/friday.toml`) |
| `--host` / `--port` | Override bind address (loopback only — non-loopback is rejected) |
| `--no-browser` | Don't open the HUD automatically |

`FRIDAY_CONFIG` sets the config path when `--config` isn't passed. The `friday` console
script (installed by `uv sync`) is equivalent to `python -m friday`.

---

## Using the HUD

* **Mic button** — click to start recording, click again to transcribe and send (30 s max).
  Esc cancels a recording. If wake mode is on, the mic button switches it off and starts PTT.
* **Wake button** — always-listening mode. Say *"Friday, …"* (or *"Hey Friday, …"*,
  *"Friday, are you there?"*). Speech is segmented by RMS voice activity: when you pause for
  ~0.9 s the clip goes to faster-whisper; if it doesn't start with the wake word it is
  ignored. Bare *"Friday?"* gets a quick *"Yes, boss?"*. Listening pauses while F.R.I.D.A.Y.
  is thinking or speaking to avoid feedback loops.
* **Voice button** — mute/unmute spoken replies (persisted).
* **Stop / Esc** — cancels the current reply, clears queued audio and cuts off speech.
* **Memory** — opens the drawer with tabs for Memories, Notes and Reminders (add, complete,
  delete).
* **Settings** — speak replies, startup wake mode, browser voice fallback, browser
  rate/pitch, wake sensitivity and silence timeout. Stored in `localStorage`.
* **Clear** — clears chat history.
* Header pills show `LINK`, `BRAIN`, `VOICE`, `EARS` and mode; the left panel shows live
  CPU / memory / disk / battery and each module's state, refreshed every 5 s.

---

## Configuration (`config/friday.toml`)

All settings are optional; defaults live in `friday/config.py`.

| Section | Key | Default | Notes |
|---|---|---|---|
| `server` | `host` / `port` | `127.0.0.1` / `8765` | Non-loopback hosts are rejected at startup. |
| `server` | `open_browser` | `true` | Open the HUD on launch. |
| `identity` | `wake_words` | `["friday", "hey friday", "friday are you there"]` | Matched at the start of an utterance; common STT mishearings ("fry day", "freddy") are tolerated. |
| `llm` | `base_url` | `http://127.0.0.1:11434/v1` | OpenAI-compatible `/v1` endpoint. |
| `llm` | `model` | `qwen2.5:3b-instruct` | Preferred model; discovered from `/models`. |
| `llm` | `fallbacks` | list of Qwen/Llama/Phi/Mistral chat models | First installed model wins; otherwise first non-embedding model found. |
| `llm` | `api_key` | `ollama` | Ignored by Ollama; used for other local servers. |
| `llm` | `temperature` / `max_tokens` | `0.6` / `400` | Keep replies short enough to speak. |
| `llm` | `history_turns` | `8` | User+assistant turns sent as context. |
| `llm` | `timeout_seconds` | `60.0` | Streaming read timeout (CPU models can be slow). |
| `llm` | `allow_remote_llm` | `false` | Must be `true` to use a non-loopback LLM URL. |
| `voice` | `engine` | `auto` | `auto` → XTTS if ready → Piper → browser. Or force `piper`, `xtts`, `edge`, `browser`. |
| `voice` | `speed` | `1.0` | 0.5–2.0. |
| `voice` | `piper_voice` | `en_GB-cori-high` | British English (Piper has no Irish voice). |
| `voice` | `xtts_reference` | `models/voices/friday_irish_reference.wav` | Your Irish reference clip. |
| `voice` | `edge_voice` / `allow_online_fallback` | `en-IE-EmilyNeural` / `false` | Online-only; gated by the flag. |
| `stt` | `model` / `device` / `compute_type` / `language` | `base.en` / `cpu` / `int8` / `en` | faster-whisper settings. |
| `wake` | `enabled_default` | `false` | Start with wake mode on (browser setting can also request it). |
| `skills` | `online` | `false` | Enables the weather skill (wttr.in over HTTPS). |
| `skills` | `weather_city` / `weather_timeout_seconds` | `Dublin` / `6.0` | Default city when none is named. |

### Optional extras

```powershell
uv pip install pillow              # enables the screenshot skill
uv sync --extra edge               # online en-IE neural voice (requires allow_online_fallback = true)
uv sync --extra xtts               # offline XTTS v2 voice cloning (see docs/VOICE.md)
```

For weather, set `[skills].online = true`; ask *"what's the weather in Cork?"*.

---

## HTTP & WebSocket API

Base URL `http://127.0.0.1:8765` (loopback only; no auth — never expose it).

| Method & path | Purpose |
|---|---|
| `GET /` | HUD (`friday/static/index.html`) |
| `GET /api/status` | Brain / TTS / STT / wake / vitals / counts / welcome text |
| `GET /api/skills` | Skill catalog with examples |
| `GET /api/history?limit=100`, `DELETE /api/history` | Recent messages / clear history |
| `POST /api/text` | `{text, speak?}` → `{reply, source, intent?, model?, audio?, audio_mime?}` — REST twin of WebSocket chat (`source`: `skill` / `llm` / `fallback`) |
| `GET/POST /api/notes`, `DELETE /api/notes`, `POST /api/notes/{id}/done`, `DELETE /api/notes/{id}` | Notes CRUD |
| `GET /api/reminders`, `DELETE /api/reminders/{id}`, `DELETE /api/reminders` | Reminders |
| `GET/POST /api/memories`, `DELETE /api/memories/{id}`, `DELETE /api/memories` | Long-term memories |
| `POST /api/voice/stt` | multipart `audio` → `{text, wake, wake_word, command}` |
| `POST /api/voice/tts` | `{text}` → audio bytes (WAV, or MP3 for edge) |
| `GET /api/voice/status` | TTS + STT status |
| `GET /api/docs` | Interactive OpenAPI docs |
| `GET /api/health` | Minimal liveness probe → `{ok, name, version}` |

### WebSocket `/ws`

Client → server:

```jsonc
{"type": "chat", "text": "Friday, what time is it?", "speak": true, "source": "text" | "voice"}
{"type": "stop"}      // cancel the active reply + queued speech
{"type": "ping"}
```

Server → client:

```jsonc
{"type": "ready", "name": "F.R.I.D.A.Y.", "version": "0.1.0"}
{"type": "user_message", "text": "..."}
{"type": "intent", "intent": "time"}                  // skill matched (or reminder_due, wake_ack)
{"type": "assistant_start"}
{"type": "token", "text": "It's "}                    // streamed piece
{"type": "assistant_done", "text": "It's 3:00 PM.", "source": "skill" | "llm" | "fallback",
 "intent": "time", "model": "qwen2.5:3b-instruct", "duration_ms": 120}
{"type": "audio", "mime": "audio/wav", "data": "<base64>", "text": "It's 3:00 PM."}
{"type": "reminder", "id": 3, "text": "check the oven", "due_label": "at 3:10 PM"}
{"type": "history_cleared"}
{"type": "error", "scope": "brain" | "tts" | "input" | "server", "message": "..."}
{"type": "stopped"}
```

Skill flow emits `user_message → intent → assistant_start → token → assistant_done → audio…`.
LLM flow streams tokens and speaks each sentence as it completes. A new `chat` cancels the
previous task on that connection; `stop` cancels streaming/audio. Fallback replies (brain
unavailable) are spoken but deliberately not stored as assistant turns.

---

## How it works

```
Wake mode (AnalyserNode RMS VAD) ─┐
Push-to-talk (MediaRecorder) ─────┴─► POST /api/voice/stt ─► faster-whisper ─► text
                                                                              │
HUD text input ────────────────────────────────────────────────────────────► WebSocket
                                                                              │
                     parse wake word → strip "Friday, …" ─► SkillRouter (regex, fixed order)
                                                              │ matched                 │ no match
                                                     SkillResult (instant, no LLM)     ▼
                                                              │            LocalBrain ─► /v1/chat/completions (SSE)
                                                              ▼                              │ tokens
                                                    sentence splitter ─► Piper / XTTS ───────┤
                                                              │                              ▼
                                                        audio queue ◄──────────── browser speechSynthesis (fallback)
```

* **Skills** (`friday/skills/`): pure handlers receiving a `SkillContext` with the config,
  database, `now_fn` and injectable actions (`open_app`, `media_press`, `lock_workstation`,
  `take_screenshot`, `fetch_weather`) — which is why the tests can exercise every skill
  without touching the OS.
* **Brain** (`friday/brain.py`): cached model discovery, loopback enforcement, SSE
  streaming, friendly one-liner errors.
* **Voice** (`friday/voice/`): `wake.py` parser, `stt.py` lazy faster-whisper,
  `tts.py` engine selection + Piper/XTTS/edge adapters + streaming sentence splitter.
* **Server** (`friday/server.py`): FastAPI app, REST + WebSocket, reminder scheduler
  (1 s poll), TTS warm-up and STT warm-up in background threads, per-connection task
  cancellation.
* **Database** (`friday/db.py`): SQLite with WAL, messages / notes / reminders / memories.

The persona and prompt live in `friday/persona.py` (a hard-coded "no tools, never pretend,
no markdown, speakable sentences" system prompt plus injected memories and current local
time).

---

## Project layout

```
FRIDAY/
├─ config/friday.toml          runtime configuration
├─ friday/
│  ├─ __main__.py              CLI entry (friday / python -m friday)
│  ├─ config.py                TOML loading, validation, path helpers
│  ├─ persona.py               persona, system prompt, WELCOME
│  ├─ brain.py                 local OpenAI-compatible streaming client
│  ├─ db.py                    SQLite persistence
│  ├─ router.py                SkillRouter + SkillContext/SkillResult
│  ├─ server.py                FastAPI app, WS, REST, scheduler
│  ├─ sysinfo.py               psutil vitals
│  ├─ skills/                  conversation, reminders, notes, memory, time_date,
│  │                           system, apps, media, lock, screenshot, maths, weather, actions
│  ├─ voice/                   wake.py, stt.py, tts.py
│  └─ static/                  index.html, css/friday.css, js/friday.js, assets/ (avatar, favicon)
├─ scripts/                    setup.ps1, start.ps1, pull-models.ps1, download_voices.py,
│                              install_xtts.ps1, warmup_xtts.py, recolor_avatar.py
├─ docs/VOICE.md               voice/accent options, XTTS clip guide, consent notes
├─ models/                     piper/ whisper/ voices/ tts/   (downloaded separately)
├─ data/                       friday.db, screenshots/, xtts-test.wav  (created at runtime)
└─ tests/                      pytest suite (core, skills, API/WebSocket)
```

---

## Testing

```powershell
uv run pytest -q
```

68 tests cover wake-word parsing, config validation and loopback enforcement, SQLite CRUD,
the local brain client (via `httpx.MockTransport`), TTS sentence splitting and engine
selection, every instant skill with a fixed clock and fake action callbacks, the REST
endpoints, WebSocket event order/streaming/audio, stop/clear flows, and the reminder
scheduler — all without a microphone, LLM, or network.

---

## Privacy & security

* The web server binds to `127.0.0.1` (loopback) and refuses non-loopback hosts. There is
  no login: anything running on your PC could call the API, so don't expose the port.
* By default: no outbound network calls at runtime. The brain URL must be loopback unless
  `allow_remote_llm = true`; the weather skill is off; the edge voice is gated; the HUD has
  no CDNs or external fonts/images.
* Data lives in `data/friday.db` and `models/` inside this project. Delete them to wipe
  everything.
* The only online steps are the ones you run yourself while setting up: `uv sync`,
  `download_voices.py`, `pull-models.ps1`, optional `install_xtts.ps1`.

---

## Limitations (honest list)

* **Accent:** the default Piper voice is British English. Truly offline Irish female speech
  needs the optional XTTS route (heavy, CPU-slow, depends on your clip). See docs/VOICE.md.
* **Small local models** are limited and can be wrong; the persona tells F.R.I.D.A.Y. to
  admit uncertainty and never pretend to have performed actions.
* **Wake mode** relies on browser RMS VAD, not a dedicated wake-word neural net — it
  records when it hears a sound, transcribes it locally, and acts only if the text starts
  with the wake phrase. Expect occasional misses/pauses; tune sensitivity in Settings.
* **Speech-to-text** accuracy depends on `base.en` and your mic; you can switch `[stt].model`
  to `small.en` and re-run `download_voices.py --stt-model small.en`.
* **Reminders** are parsed from natural-language durations ("in 10 minutes", "in 2 days",
  "in an hour and a half") and clock times ("at 6pm", "tomorrow at 9:30 am", "tonight at 8")
  — not full calendar dates or recurring schedules. Reminders fire while the server runs.
* **Screenshot** needs Pillow; **app launching** is a whitelist; **weather** needs
  `[skills].online = true`; system actions are Windows-oriented.
* **XTTS** on CPU is slow and its weights are non-commercial (CPML).

---

## Troubleshooting

| Problem | Fix |
|---|---|
| Voice pill says `browser` | Run `uv run python scripts\download_voices.py`; check the Voice card for the exact reason. |
| Mic button says ears aren't ready | The faster-whisper model isn't downloaded; run `download_voices.py`. |
| No sound in browser | Click the page once (autoplay policy); check Windows output device; ensure you're not muted. |
| Mic won't start | Allow microphone permission for `http://127.0.0.1:8765`; close other apps holding the mic; check Windows privacy settings. |
| Brain shows `offline` | Start Ollama (it runs on `127.0.0.1:11434`) and pull a model (`scripts\pull-models.ps1`), or point `[llm].base_url` at LM Studio/llama.cpp. |
| Port 8765 already in use | Stop the other instance or run `uv run friday --port 8766`. |
| Ollama is slow | Use a smaller model (`qwen2.5:1.5b-instruct` or `:0.5b-instruct`); raise `[llm].timeout_seconds` if needed. |
| HUD looks plain | Use Chrome/Edge; Bahnschrift and Cascadia Mono ship with Windows. |

---

## Credits & licenses

* Code: MIT (see `pyproject.toml`).
* Inspired by the local-assistant HUD idea of OpenUltron; this is an original Python/JS
  implementation with its own persona and voice pipeline.
* Piper (`piper-tts`) and the `rhasspy/piper-voices` models have their own licenses —
  check the model cards before redistribution.
* XTTS v2 via `coqui-tts` is under the Coqui Public Model License (non-commercial).
* `faster-whisper` (MIT) runs OpenAI Whisper-derived CTranslate2 models; check the model
  card for your chosen size.
* The avatar is a locally re-coloured copy of the illustration supplied for this project;
  the original is kept at `friday/static/assets/friday-avatar-source.jpg`.
