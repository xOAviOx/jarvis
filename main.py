#!/usr/bin/env python3
"""Jarvis — Phase 1: the core pipe.

    hold hotkey → record mic → whisper.cpp → text → claude -p → speak .result

No skills, no router, no screen yet (those are Phases 2–3). Every transcript
goes straight to the Claude reasoning tier. Say a reset phrase (e.g. "new chat")
to clear conversational memory.
"""
from __future__ import annotations

import os
import sys
import threading

from config import load_config
from voice.recorder import Recorder, resolve_input_device
from voice.stt import WhisperSTT
from voice.tts import Speaker
from voice.hotkey import PushToTalk
from claude.client import ClaudeSession

BANNER = r"""
   __ ___ _____   _____ ___
  |  |   |  _  | | __  |   |  ___    Jarvis · Phase 1 (core pipe)
  |  | | |     | |    -| | |  |_ -|   local voice → whisper.cpp → claude -p → say
  |____/|__|__| |__|__|___|  |___|
"""


def print_permission_notes(keys: list[str]) -> None:
    combo = " + ".join(keys)
    print("macOS permissions this needs (System Settings → Privacy & Security):")
    print("  • Microphone .... macOS will prompt on first recording. Allow it.")
    print("  • Accessibility . REQUIRED for the global hotkey. Grant it to your")
    print("      terminal app (Terminal / iTerm). Without it, the hotkey is")
    print("      silently ignored — no prompt, it just won't fire.")
    print("  • Screen Recording is NOT needed until Phase 3.")
    print()
    print(f"Push-to-talk: HOLD [{combo}], speak, RELEASE to send.  Ctrl+C to quit.")
    print("Say \"new chat\" to start a fresh conversation.\n")


def main() -> int:
    cfg = load_config()

    # ── Build the pipeline components ────────────────────────────────────
    try:
        device = resolve_input_device(cfg["audio"].get("input_device") or None)
    except ValueError as e:
        print(f"❌ {e}")
        return 1

    recorder = Recorder(
        samplerate=cfg["audio"]["samplerate"],
        channels=cfg["audio"]["channels"],
        device=device,
    )

    try:
        stt = WhisperSTT(
            binary=cfg["stt"]["binary"],
            model=cfg["stt"]["model"],
            language=cfg["stt"]["language"],
        )
    except FileNotFoundError as e:
        print(f"❌ {e}")
        return 1

    speaker = Speaker(
        engine=cfg["tts"]["engine"],
        voice=cfg["tts"].get("voice", ""),
        rate=cfg["tts"].get("rate", 190),
    )

    session = ClaudeSession(
        allowed_tools=cfg["claude"]["allowed_tools"],
        append_system_prompt=cfg["claude"].get("spoken_hint"),
        binary=cfg["claude"].get("binary", "claude"),
    )

    reset_phrases = [p.lower() for p in cfg["claude"].get("reset_phrases", [])]
    keys = cfg["hotkey"]["keys"]

    print(BANNER)
    print_permission_notes(keys)

    # ── The pipeline ─────────────────────────────────────────────────────
    state = {"busy": False}

    def handle(text: str) -> None:
        normalized = text.lower().strip().rstrip(".!?")
        if any(phrase in normalized for phrase in reset_phrases):
            session.reset()
            print("🔄 new conversation (memory cleared)")
            speaker.speak("Okay, starting a new conversation.")
            return

        mode = "resume" if session.session_id else "new"
        print(f"🧠 asking Claude ({mode} session)… this can take a bit")
        try:
            answer = session.ask(text)
        except Exception as e:  # noqa: BLE001 — surface any failure out loud
            print(f"❌ {e}")
            speaker.speak("Sorry, I ran into an error talking to Claude.")
            return

        print(f"💬 {answer}\n")
        speaker.speak(answer)

    def process(wav_path: str) -> None:
        try:
            text = stt.transcribe(wav_path)
            if not text:
                print("… no speech detected\n")
                return
            print(f"📝 heard: {text}")
            handle(text)
        except Exception as e:  # noqa: BLE001
            print(f"❌ {e}")
        finally:
            try:
                os.remove(wav_path)
            except OSError:
                pass
            state["busy"] = False

    def on_start() -> None:
        if state["busy"]:
            print("⏳ still working on the last request — ignoring.")
            return
        recorder.start()
        print("🎙️  recording… (release to send)")

    def on_stop() -> None:
        if state["busy"]:
            return
        wav_path = recorder.stop()
        if not wav_path:
            print("… too short, ignored\n")
            return
        state["busy"] = True
        threading.Thread(target=process, args=(wav_path,), daemon=True).start()

    ptt = PushToTalk(keys, on_start=on_start, on_stop=on_stop)
    ptt.start()
    try:
        ptt.join()
    except KeyboardInterrupt:
        print("\n👋 bye")
        ptt.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
