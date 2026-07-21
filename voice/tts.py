"""Text-to-speech behind a single speak() interface.

v1 uses the built-in macOS `say` command (instant, offline, free).
Phase 4 will add a "kokoro" engine behind this same interface; `say` stays as
the always-available fallback.
"""
from __future__ import annotations

import subprocess


class Speaker:
    def __init__(self, engine: str = "say", voice: str = "Samantha", rate: int = 190):
        self.engine = engine
        self.voice = voice
        self.rate = rate

        if engine == "kokoro":
            # Placeholder until Phase 4. Fall back so nothing breaks meanwhile.
            print("⚠️  TTS engine 'kokoro' not implemented yet (Phase 4) — using 'say'.")
            self.engine = "say"

    def speak(self, text: str) -> None:
        text = (text or "").strip()
        if not text:
            return
        if self.engine == "say":
            self._say(text)
        else:
            raise ValueError(f"unknown TTS engine: {self.engine}")

    def _say(self, text: str) -> None:
        cmd = ["say"]
        if self.voice:
            cmd += ["-v", self.voice]
        if self.rate:
            cmd += ["-r", str(self.rate)]
        cmd.append(text)
        subprocess.run(cmd)
