# Jarvis — a local macOS voice assistant

A personal, always-available voice assistant for Apple Silicon Macs. It listens
on a **push-to-talk hotkey**, transcribes **locally** with whisper.cpp, and (in
Phase 1) sends your words to **headless Claude Code** for the answer, which it
speaks back with the built-in macOS voice.

**Everything runs on-device and free except one thing:** reasoning goes through
`claude -p`, which uses your existing logged-in Claude Code session. No API
keys, no paid cloud STT/TTS, no secrets in the repo. Nothing is ever streamed
continuously to a model — it only acts when you hold the hotkey.

> **Status: Phase 5 (Claude can act).** Simple, deterministic requests ("open
> Spotify", "what's my battery", "lock the screen") run **instantly and offline
> with no Claude call**. Anything ambiguous or reasoning-heavy escalates to
> Claude — and on escalation it captures the screen and OCRs it so Claude can
> answer about what's on your display ("what does this error mean?"), speaks the
> reply with a **neural voice** (Kokoro, Phase 4), and can now **act on the Mac
> through the same local skills, exposed to Claude as MCP tools** (Phase 5) — so
> "it's too bright and too loud" actually adjusts things. Remaining Phase 5 work
> (smarter router, wake word) is in the roadmap at the bottom.

---

## What's in the box

```
jarvisai/
├── main.py            # Phase 1 orchestrator: hotkey → record → STT → claude → speak
├── config.toml        # single source of truth: hotkey, model, TTS, tool policy
├── config.py          # loads/normalizes config.toml (uses stdlib tomllib)
├── requirements.txt   # sounddevice, numpy, pynput (that's it for Phase 1)
├── models/            # whisper.cpp ggml model lives here (git-ignored)
├── voice/
│   ├── recorder.py    # mic capture → 16 kHz mono WAV
│   ├── stt.py         # whisper.cpp (whisper-cli) transcription
│   ├── tts.py         # speak() — macOS `say` (v1); Kokoro comes in Phase 4
│   └── hotkey.py      # global push-to-talk via pynput
├── claude/
│   └── client.py      # the ONLY cloud call: `claude -p --output-format json`
├── router/
│   └── router.py      # normalized keyword/regex matching → local vs escalate
├── skills/
│   ├── base.py        # normalize_text() + Skill/Match types
│   ├── actions.py     # the handlers — single source of truth (router + MCP)
│   ├── registry.py    # trigger patterns wired to actions
│   └── mcp_server.py  # Phase 5: same handlers exposed to Claude as MCP tools
│                      #          (pure-stdlib stdio JSON-RPC, zero deps)
└── perception/
    ├── screen.py      # `screencapture -x` frame grab
    ├── ocr.py         # Apple Vision (ocrmac) → Tesseract fallback
    └── __init__.py    # Perception: capture + OCR + change-detection cache
```

---

## Setup

### 1. External tools (Homebrew)

```bash
brew install whisper-cpp portaudio    # STT engine + audio backend
```

`say`, `screencapture`, and `pmset` are already built into macOS. The `claude`
CLI must be installed and logged in (it's the reasoning tier).

### 2. Download a whisper model

```bash
mkdir -p models
curl -L -o models/ggml-base.en.bin \
  https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-base.en.bin
```

`base.en` (~141 MB) is a good speed/accuracy default. For better accuracy at
the cost of speed, grab `ggml-small.en.bin` (~488 MB) and point
`stt.model` in `config.toml` at it.

### 3. Python environment

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Python 3.11+ is required (uses the stdlib `tomllib`).

---

## macOS permissions (required — it won't work without these)

Grant these under **System Settings → Privacy & Security**:

| Permission | Why | When you'll be asked |
|---|---|---|
| **Microphone** | record your voice | macOS prompts automatically the first time you record — click Allow |
| **Accessibility** | receive the global hotkey | **No prompt** — you must add it manually. Grant it to the app that launches Jarvis (Terminal / iTerm). If it's missing, the hotkey is silently ignored. |
| **Screen Recording** | not needed until **Phase 3** | later |

To grant **Accessibility**: System Settings → Privacy & Security → Accessibility
→ enable your terminal app. If Jarvis starts but the hotkey does nothing, this
is almost always the cause (you may need to toggle it off/on after an update).

---

## Run it

```bash
source .venv/bin/activate
python main.py
```

Then:

1. **Hold** the hotkey — default is **Control + Option** (`ctrl` + `alt`).
2. **Speak** while holding.
3. **Release** to send. You'll see `heard: …`, then hear the answer.

Say **"new chat"** to clear conversational memory and start a fresh session.
Press **Ctrl+C** in the terminal to quit.

### Phase 1 acceptance test

Hold the hotkey and ask *"what's the capital of France?"* → you should hear
**"Paris"** (with a short spoken sentence). Only the final answer is spoken —
never the agent's tool-use chatter. Ask a follow-up like *"what's its
population?"* without saying "new chat" and it should keep context.

> Escalated (Claude) answers take a few seconds; the first call of a session is
> the slow one (~20s cold). Local skills below answer instantly.

### Phase 2 acceptance test

- *"open Spotify"* → opens instantly, **no Claude call** (you'll see `⚡ open_app (local skill)`).
- *"what's my battery"* → spoken instantly from `pmset`, no Claude call.
- *"summarize this article"* → **escalates** to Claude (`🧠 asking Claude…`).

## Local skills (Phase 2) — instant, offline, no Claude

Matched by normalized keyword/regex. Anything not confidently matched escalates.

| Skill | Say something like | Does |
|---|---|---|
| `open_app` | "open Spotify", "fire up Chrome" | `open -a` |
| `battery` | "what's my battery", "am I charging" | `pmset -g batt` |
| `disk` | "how much disk space", "storage" | `df -h /` |
| `memory` | "how much memory", "RAM" | `sysctl` + `vm_stat` |
| `cpu` | "CPU load", "how busy is it" | load average |
| `macos_version` | "what macOS version" | `sw_vers` |
| `system_status` | "how's my Mac", "system status" | battery+mem+disk+cpu |
| `time` / `date` | "what time is it", "what's the date" | local clock |
| `volume` | "volume up", "mute", "set volume to 30" | `osascript` |
| `brightness` | "brightness up", "dimmer" | System Events keys* |
| `lock_screen` | "lock the screen", "lock it" | Cmd+Ctrl+Q |

\* Brightness uses simulated brightness keys and is best-effort per display.
Tune the local-vs-escalate cutoff with `[router] threshold` in `config.toml`.

---

## Screen perception (Phase 3)

**Only when a request escalates to Claude**, Jarvis captures the screen with
`screencapture -x`, OCRs it (Apple Vision via `ocrmac`, falling back to
Tesseract if present), and folds the text into the prompt so Claude can answer
about what's on your display. A change-detection cache (exact frame hash) skips
re-OCRing an identical back-to-back frame. Local skills never trigger capture,
and nothing is ever streamed.

- **Try it:** leave an error/traceback visible, hold the hotkey and ask *"what
  does this error mean?"* → it answers from what's on screen (you'll see
  `👁️ screen: N chars (vision OCR)`).
- **Needs Screen Recording permission** for your terminal, or capture returns
  only the wallpaper. Toggle it off in `config.toml` with `[perception] enabled = false`.

---

## Skills as Claude tools (Phase 5)

The deterministic skills answer instantly on a confident keyword match. But a
request the router *can't* confidently match ("it's too bright and too loud",
"open my mail and my calendar") escalates to Claude — and now, on escalation,
Claude can **call those same skills as tools** instead of only describing what to
do. The handlers in `skills/actions.py` stay the single source of truth; a
small **pure-stdlib stdio MCP server** (`skills/mcp_server.py`) wraps them, and
`claude -p` loads it via `--mcp-config` with `--strict-mcp-config`.

- **Local only, still one cloud call.** The tools run the same offline macOS
  built-ins as the instant tier — no new network. `--strict-mcp-config` means
  each Claude call sees *only* Jarvis's server, never any global MCP servers you
  have configured, so the tool surface stays narrow and predictable.
- **No new dependencies.** The server is standard-library JSON-RPC over stdio,
  run by the same Python as Jarvis. (Chosen over the `mcp` SDK precisely because
  the app runs on Python 3.14, where the SDK's native deps can lack wheels.)
- **Tools exposed:** `open_app`, `set_volume`, `set_brightness`, `lock_screen`,
  and read-only `get_battery` / `get_disk` / `get_memory` / `get_cpu` /
  `get_macos_version` / `get_system_status` / `get_time` / `get_date`.

### Phase 5 acceptance test

- *"it's too bright and a bit too loud"* → **escalates**, and Claude calls
  `set_brightness` (down) and `set_volume` (down), then gives a short spoken
  confirmation. (A single "brightness down" still runs **instantly** as a local
  skill — escalation is for the requests the router can't match.)
- Inspect what's wired: `python skills/mcp_server.py --list-tools`.
- Turn it off any time with `[mcp] enabled = false`.

---

## Configuration (`config.toml`)

- **`[hotkey] keys`** — push-to-talk combo. Default `["ctrl","alt"]`. Other
  options: `["alt_r"]` (right Option, single-key), `["f8"]`, `["cmd","shift"]`.
- **`[stt]`** — whisper binary + model path + language.
- **`[audio]`** — sample rate (keep 16000), channels, optional mic name.
  List mics with `python -m voice.recorder`.
- **`[tts]`** — `engine` (`say` now, `kokoro` in Phase 4), voice, rate.
  List `say` voices with `say -v '?'`.
- **`[claude]`** — `allowed_tools` (kept to `["Read"]`, read-only, in Phase 1),
  the spoken-style hint, and reset phrases.
- **`[mcp]`** — Phase 5. `enabled` exposes the local skills to Claude as MCP
  tools; `strict = true` keeps each Claude call to *only* Jarvis's server
  (ignoring any global MCP servers). `python` selects the interpreter for the
  stdio server (empty = the one running Jarvis). `tool_hint` tells Claude it may
  act via those tools.

---

## Design guarantees

- **One cloud call only.** `claude -p` is the sole network dependency, on your
  subscription. No API keys anywhere. The Phase 5 MCP tools Claude can call are
  all **local** (the same offline macOS built-ins as the skill tier), and
  `--strict-mcp-config` keeps each call scoped to *only* Jarvis's own server.
- **Event-driven, never streaming.** Audio/screen are only touched on a hotkey
  press — nothing is streamed continuously to any model.
- **Only `.result` is spoken.** We always use `--output-format json` and read
  just the final answer, never the tool-use loop.
- **Narrow tools.** `--allowedTools` stays as tight as possible per phase.

---

## Troubleshooting

- **Hotkey does nothing** → Accessibility isn't granted to your terminal (see
  above). Toggle it off and on, then restart Jarvis.
- **No audio recorded / PortAudio error** → `brew install portaudio`, and allow
  Microphone access.
- **`whisper model not found`** → download step #2, or fix `stt.model` path.
- **`claude -p failed`** → make sure `claude` is on PATH and logged in
  (`claude` once interactively to confirm).
- **Two voices / it speaks twice** → two instances were running. A single-
  instance lock (`/tmp/jarvis.lock`) now prevents this; a second launch refuses
  with "already running". If it ever refuses wrongly after a hard kill, delete
  that stale lock file.

---

## Roadmap

- **Phase 1 ✅** — core pipe.
- **Phase 2 ✅** — deterministic skill registry + keyword/regex router (open app,
  battery, volume, time…) that runs instantly with no Claude call; escalate
  only when unsure.
- **Phase 3 ✅** — screen perception: on escalation, `screencapture` + Apple Vision
  OCR feed on-screen context into the prompt, with a change-detection cache.
- **Phase 4 ✅** — swap `say` for Kokoro-82M neural TTS behind the same interface,
  with automatic fallback to `say` if it can't start.
- **Phase 5 🚧** — three parts:
  - ✅ **skill registry exposed to Claude as an MCP server** (`skills/mcp_server.py`),
    so escalated requests can *act*, not just answer. **(this)**
  - ⬜ smarter **Ollama-based router** (local LLM intent classifier) behind the
    existing router interface.
  - ⬜ **"Hey Jarvis" wake word** so push-to-talk becomes optional.
