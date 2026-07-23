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
import json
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
  |  |   |  _  | | __  |   |  ___    Jarvis · Phase 5 (Claude can act)
  |  | | |     | |    -| | |  |_ -|   voice → route → skill | claude + MCP tools → kokoro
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


def setup_mcp(cfg: dict) -> tuple[str | None, list[str], bool]:
    """Phase 5: expose the local skills to Claude as an MCP server.

    Writes a Claude Code MCP config (`.jarvis_mcp.json`) pointing at the
    stdio server, and returns (config_path, allowed_tool_names, strict). The
    allowed names are explicit — `mcp__<server>__<tool>`, one per skill — so the
    tool surface handed to Claude stays as narrow and auditable as the rest of
    the design. Returns (None, [], False) when MCP is disabled or can't be set up.
    """
    mcfg = cfg.get("mcp", {})
    if not mcfg.get("enabled", False):
        return None, [], False

    root = cfg["_root"]
    server_name = mcfg.get("server_name", "jarvis_skills")
    python = mcfg.get("python") or sys.executable   # our pure-stdlib server
    server_script = os.path.join(root, "skills", "mcp_server.py")
    if not os.path.exists(server_script):
        print(f"⚠️  MCP server script missing at {server_script!r}; "
              f"Claude won't get the skill tools.")
        return None, [], False

    mcp_json = {"mcpServers": {server_name: {"command": python,
                                             "args": [server_script]}}}
    path = os.path.join(root, ".jarvis_mcp.json")
    try:
        with open(path, "w") as f:
            json.dump(mcp_json, f, indent=2)
    except OSError as e:
        print(f"⚠️  couldn't write MCP config {path}: {e}; skipping skill tools.")
        return None, [], False

    # Enumerate the tool names from the server itself (single source of truth).
    from skills.mcp_server import TOOLS
    allowed = [f"mcp__{server_name}__{t['name']}" for t in TOOLS]
    return path, allowed, bool(mcfg.get("strict", True))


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
        kokoro_python=cfg["tts"].get("kokoro_python"),
        kokoro_voice=cfg["tts"].get("kokoro_voice", "af_heart"),
        kokoro_lang=cfg["tts"].get("kokoro_lang", "a"),
    )
    # Warm up Kokoro (loads the model) in the background so the first spoken
    # reply isn't delayed. No-op for the 'say' engine.
    threading.Thread(target=speaker.preload, daemon=True).start()

    # Phase 5: wire the local skills to Claude as MCP tools (if enabled).
    mcp_path, mcp_tools, mcp_strict = setup_mcp(cfg)
    allowed_tools = list(cfg["claude"]["allowed_tools"]) + mcp_tools
    system_prompt = cfg["claude"].get("spoken_hint", "")
    if mcp_tools and cfg.get("mcp", {}).get("tool_hint"):
        system_prompt = (system_prompt + " " + cfg["mcp"]["tool_hint"]).strip()

    session = ClaudeSession(
        allowed_tools=allowed_tools,
        append_system_prompt=system_prompt or None,
        binary=cfg["claude"].get("binary", "claude"),
        mcp_config_path=mcp_path,
        strict_mcp=mcp_strict,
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
    if mcp_tools:
        server_name = cfg.get("mcp", {}).get("server_name", "jarvis_skills")
        print(f"🔧 {len(mcp_tools)} local skills exposed to Claude as MCP tools "
              f"(mcp__{server_name}__*)"
              f"{' — strict, only this server' if mcp_strict else ''}.")
        print("   On an escalated request, Claude can act (open apps, volume, "
              "brightness, lock, read status), not just answer.\n")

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
    finally:
        speaker.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
