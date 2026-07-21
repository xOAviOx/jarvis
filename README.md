# Jarvis — a local macOS voice assistant

A personal, always-available voice assistant for Apple Silicon Macs. It listens
on a **push-to-talk hotkey**, transcribes **locally** with whisper.cpp, and (in
Phase 1) sends your words to **headless Claude Code** for the answer, which it
speaks back with the built-in macOS voice.

**Everything runs on-device and free except one thing:** reasoning goes through
`claude -p`, which uses your existing logged-in Claude Code session. No API
keys, no paid cloud STT/TTS, no secrets in the repo. Nothing is ever streamed
continuously to a model — it only acts when you hold the hotkey.

> **Status: Phase 1 (the core pipe).** Hold hotkey → talk → hear Claude's
> answer. Skills, routing, screen perception, and a neural voice come in later
> phases (see the roadmap at the bottom).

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
├── router/            # Phase 2 (empty placeholder)
├── skills/            # Phase 2 (empty placeholder)
└── perception/        # Phase 3 (empty placeholder)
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

> The first Claude call is the slow one (~20s cold) — that's normal for the
> reasoning tier and exactly why instant local skills arrive in Phase 2.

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

---

## Design guarantees

- **One cloud call only.** `claude -p` is the sole network dependency, on your
  subscription. No API keys anywhere.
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

---

## Roadmap

- **Phase 1 ✅** — core pipe (this).
- **Phase 2** — deterministic skill registry + keyword/regex router (open app,
  battery, volume, time…) that runs instantly with no Claude call; escalate
  only when unsure.
- **Phase 3** — screen perception: on escalation, `screencapture` + Apple Vision
  OCR feed on-screen context into the prompt.
- **Phase 4** — swap `say` for Kokoro-82M neural TTS behind the same interface.
- **Phase 5** — smarter Ollama-based router, "Hey Jarvis" wake word, and the
  skill registry exposed to Claude Code as an MCP server.
