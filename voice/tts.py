"""Text-to-speech behind a single speak() interface.

Two engines, one interface:
  • "say"    — macOS built-in. Instant, always available. The fallback.
  • "kokoro" — Kokoro-82M neural TTS, run as a persistent subprocess in the
               dedicated Python 3.11 venv (model loaded once). If it can't start
               or a synth fails, we transparently fall back to `say`.

All access to the subprocess pipes is serialized by one lock so the readiness
handshake and request/response reads never race on the same stdout.
"""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
import threading

_KOKORO_ERRLOG = "/tmp/jarvis_kokoro.err"


class Speaker:
    def __init__(self, engine: str = "say", voice: str = "Samantha", rate: int = 190,
                 kokoro_python: str | None = None, kokoro_voice: str = "af_heart",
                 kokoro_lang: str = "a", kokoro_script: str | None = None):
        self.engine = engine
        self.voice = voice
        self.rate = rate
        self.kokoro_python = kokoro_python
        self.kokoro_voice = kokoro_voice
        self.kokoro_lang = kokoro_lang
        self.kokoro_script = kokoro_script or os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "kokoro_synth.py")
        self._proc: subprocess.Popen | None = None
        self._lock = threading.Lock()
        self._ready = False
        self._failed = False

    # ── lifecycle ─────────────────────────────────────────────────────
    def preload(self) -> None:
        """Start the Kokoro server (loads the model) ahead of first use."""
        if self.engine == "kokoro":
            self._start_kokoro()

    def close(self) -> None:
        with self._lock:
            if self._proc is not None:
                try:
                    self._proc.terminate()
                except Exception:
                    pass
                self._proc = None

    def _start_kokoro(self) -> None:
        with self._lock:
            if self._proc is not None or self._failed:
                return
            if not (self.kokoro_python and os.path.exists(self.kokoro_python)):
                print(f"⚠️  Kokoro Python not found at {self.kokoro_python!r}; "
                      f"using macOS 'say'.")
                self._failed = True
                return
            if not os.path.exists(self.kokoro_script):
                print(f"⚠️  Kokoro script missing at {self.kokoro_script!r}; using 'say'.")
                self._failed = True
                return
            try:
                errlog = open(_KOKORO_ERRLOG, "a")
                proc = subprocess.Popen(
                    [self.kokoro_python, self.kokoro_script,
                     self.kokoro_voice, self.kokoro_lang],
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errlog,
                    text=True, bufsize=1,
                )
            except Exception as e:  # noqa: BLE001
                print(f"⚠️  couldn't launch Kokoro ({e}); using 'say'.")
                self._failed = True
                return

            # Readiness handshake (model load) — inside the lock so nothing else
            # reads stdout meanwhile. First run can take several seconds.
            try:
                line = proc.stdout.readline()
                info = json.loads(line) if line else {}
            except Exception as e:  # noqa: BLE001
                info = {"ready": False, "error": repr(e)}

            if info.get("ready"):
                self._proc = proc
                self._ready = True
                print("🗣️  Kokoro voice ready.")
            else:
                print(f"⚠️  Kokoro failed to start ({info.get('error', 'unknown')}); "
                      f"using 'say'. See {_KOKORO_ERRLOG}")
                self._failed = True
                try:
                    proc.terminate()
                except Exception:
                    pass

    # ── speaking ──────────────────────────────────────────────────────
    def speak(self, text: str) -> None:
        text = (text or "").strip()
        if not text:
            return
        if self.engine == "kokoro" and not self._failed and self._speak_kokoro(text):
            return
        self._say(text)

    def _speak_kokoro(self, text: str) -> bool:
        if self._proc is None and not self._failed:
            self._start_kokoro()

        out = tempfile.mktemp(prefix="jarvis_tts_", suffix=".wav")
        with self._lock:
            if not self._ready or self._proc is None:
                return False
            try:
                self._proc.stdin.write(json.dumps({"text": text, "out": out}) + "\n")
                self._proc.stdin.flush()
                resp_line = self._proc.stdout.readline()
                resp = json.loads(resp_line) if resp_line else {}
                if not resp.get("ok"):
                    raise RuntimeError(resp.get("error", "no/failed response"))
            except Exception as e:  # noqa: BLE001
                print(f"⚠️  Kokoro TTS failed ({e}); falling back to 'say'.")
                self._failed = True
                _rm(out)
                return False

        # Play outside the lock so audio playback doesn't block a next synth.
        try:
            subprocess.run(["afplay", out])
        finally:
            _rm(out)
        return True

    def _say(self, text: str) -> None:
        cmd = ["say"]
        if self.voice:
            cmd += ["-v", self.voice]
        if self.rate:
            cmd += ["-r", str(self.rate)]
        cmd.append(text)
        subprocess.run(cmd)


def _rm(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass
