#!/usr/bin/env python3
"""Jarvis — orchestrator.

    hold hotkey → record → whisper.cpp → route → local skill  (instant, no AI)
                                              └→ escalate → screen OCR + claude -p → speak

Local skills answer instantly and offline. Ambiguous/reasoning-heavy requests
escalate to Claude, with on-screen text (capture + OCR) folded into the prompt.
Say a reset phrase (e.g. "new chat") to clear conversational memory.
"""
from __future__ import annotations

import atexit
import os
import sys
import threading

from config import load_config
from voice.recorder import Recorder, resolve_input_device, SILENCE_PEAK
from voice.stt import WhisperSTT
from voice.tts import Speaker
from voice.hotkey import PushToTalk
from claude.client import ClaudeSession
from router.router import Router, LOCAL
from perception import Perception

BANNER = r"""
   __ ___ _____   _____ ___
  |  |   |  _  | | __  |   |  ___    Jarvis · Phase 3 (screen perception)
  |  | | |     | |    -| | |  |_ -|   voice → route → skill | screen OCR + claude -p → say
  |____/|__|__| |__|__|___|  |___|
"""


LOCK_PATH = "/tmp/jarvis.lock"


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def acquire_singleton_lock() -> bool:
    """Prevent a second instance — two listeners would record and speak twice.

    Handles stale locks: if the recorded PID is dead, we take over. Returns
    False (and prints why) if another live instance already holds the lock.
    """
    if os.path.exists(LOCK_PATH):
        try:
            pid = int(open(LOCK_PATH).read().strip())
        except (ValueError, OSError):
            pid = None
        if pid and pid != os.getpid() and _pid_alive(pid):
            print(f"❌ Jarvis is already running (pid {pid}). Not starting a "
                  f"second instance — that would double the voice.\n"
                  f"   Stop it first, or remove {LOCK_PATH} if it's stale.")
            return False
    try:
        with open(LOCK_PATH, "w") as f:
            f.write(str(os.getpid()))
    except OSError as e:
        print(f"⚠️  couldn't write lock file {LOCK_PATH}: {e} (continuing)")
        return True
    atexit.register(lambda: os.path.exists(LOCK_PATH) and os.remove(LOCK_PATH))
    return True


def _with_screen_context(user_text: str, screen_text: str) -> str:
    """Fold OCR'd screen text into the Claude prompt, used only if relevant."""
    return (
        "You are a voice assistant answering a spoken question. Below is text "
        "captured from the user's screen via OCR (it may be noisy or partial). "
        "Use it only if it's relevant to the request; otherwise ignore it.\n\n"
        f"[SCREEN TEXT START]\n{screen_text}\n[SCREEN TEXT END]\n\n"
        f"Spoken request: {user_text}"
    )


def print_permission_notes(keys: list[str]) -> None:
    combo = " + ".join(keys)
    print("macOS permissions this needs (System Settings → Privacy & Security):")
    print("  • Microphone .... macOS will prompt on first recording. Allow it.")
    print("  • Accessibility . REQUIRED for the global hotkey. Grant it to your")
    print("      terminal app (Terminal / iTerm). Without it, the hotkey is")
    print("      silently ignored — no prompt, it just won't fire.")
    print("  • Screen Recording  needed so escalated questions can see your")
    print("      screen. Grant it to your terminal app; without it, capture")
    print("      returns only the wallpaper.")
    print()
    print(f"Push-to-talk: HOLD [{combo}], speak, RELEASE to send.  Ctrl+C to quit.")
    print("Say \"new chat\" to start a fresh conversation.\n")


def main() -> int:
    if not acquire_singleton_lock():
        return 1

    cfg = load_config()

    # ── Build the pipeline components ────────────────────────────────────
    try:
        device = resolve_input_device(cfg["audio"].get("input_device") or None)
    except ValueError as e:
        print(f"❌ {e}")
        return 1

    recorder = Recorder(
        target_samplerate=cfg["audio"]["samplerate"],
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

    router = Router(threshold=cfg.get("router", {}).get("threshold", 0.8))

    pcfg = cfg.get("perception", {})
    perception = None
    if pcfg.get("enabled", True):
        perception = Perception(
            frame_path=pcfg.get("frame_path", "/tmp/jarvis_frame.png"),
            max_chars=pcfg.get("max_chars", 6000),
        )

    reset_phrases = [p.lower() for p in cfg["claude"].get("reset_phrases", [])]
    keys = cfg["hotkey"]["keys"]

    print(BANNER)
    print_permission_notes(keys)

    # ── The pipeline ─────────────────────────────────────────────────────
    state = {"busy": False, "recording": False}

    def handle(text: str) -> None:
        normalized = text.lower().strip().rstrip(".!?")
        if any(phrase in normalized for phrase in reset_phrases):
            session.reset()
            print("🔄 new conversation (memory cleared)")
            speaker.speak("Okay, starting a new conversation.")
            return

        # ── Local skill tier (no AI): run instantly on a high-confidence match ──
        decision = router.route(text)
        if decision.kind == LOCAL:
            print(f"⚡ {decision.skill.name} (local skill — no Claude call)")
            try:
                result = decision.skill.run(decision.params)
            except Exception as e:  # noqa: BLE001
                print(f"❌ skill '{decision.skill.name}' failed: {e}")
                result = "Sorry, that command didn't work."
            print(f"💬 {result}\n")
            speaker.speak(result)
            return

        # ── Otherwise escalate to the Claude reasoning tier ──
        # Phase 3: fold in on-screen text (capture + OCR) so Claude can answer
        # about what's on the display. Only happens here, on escalation.
        prompt = text
        if perception is not None:
            screen_text, meta = perception.screen_context()
            if meta.get("error") == "capture_failed":
                print("👁️  screen capture failed — is Screen Recording granted? "
                      "(continuing without screen context)")
            else:
                tag = f"{meta['engine']} OCR{', cached' if meta.get('cached') else ''}"
                print(f"👁️  screen: {meta['chars']} chars ({tag})")
            if screen_text:
                prompt = _with_screen_context(text, screen_text)

        mode = "resume" if session.session_id else "new"
        print(f"🧠 asking Claude ({mode} session)… this can take a bit")
        try:
            answer = session.ask(prompt)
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
                if recorder.last_peak < SILENCE_PEAK:
                    print("… captured near-silence — is Microphone permission "
                          "granted for your terminal? (Privacy & Security → Microphone)\n")
                else:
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

    # NOTE: on_start/on_stop run inside the pynput listener callback. An
    # exception here would propagate and KILL the listener, so both are fully
    # guarded — a mic failure must never take the app down.
    def on_start() -> None:
        if state["busy"]:
            print("⏳ still working on the last request — ignoring.")
            return
        try:
            recorder.start()
        except Exception as e:  # noqa: BLE001
            state["recording"] = False
            print(f"❌ couldn't start recording: {e}")
            speaker.speak("Sorry, I couldn't open the microphone.")
            return
        state["recording"] = True
        print("🎙️  recording… (release to send)")

    def on_stop() -> None:
        if state["busy"] or not state.get("recording"):
            return
        state["recording"] = False
        try:
            wav_path = recorder.stop()
        except Exception as e:  # noqa: BLE001
            print(f"❌ recording failed: {e}")
            return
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
