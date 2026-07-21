"""Speech-to-text via whisper.cpp (the `whisper-cli` binary).

We shell out to whisper.cpp rather than a Python wrapper so the STT engine is
exactly the tool named in the design and easy to swap models on. Fully local.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

# whisper emits bracketed non-speech markers like "[BLANK_AUDIO]" or "(silence)"
# when there's nothing to transcribe. Treat those as empty.
_NONSPEECH = re.compile(r"^[\[\(].*[\]\)]$")


def _clean(text: str) -> str:
    lines = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or _NONSPEECH.match(line):
            continue
        lines.append(line)
    return re.sub(r"\s+", " ", " ".join(lines)).strip()


class WhisperSTT:
    def __init__(self, binary: str, model: str, language: str = "en"):
        self.binary = binary
        self.model = model
        self.language = language
        if not Path(model).exists():
            raise FileNotFoundError(
                f"whisper model not found: {model}\n"
                "Download it, e.g.:\n"
                "  curl -L -o models/ggml-base.en.bin \\\n"
                "    https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-base.en.bin"
            )

    def transcribe(self, wav_path: str) -> str:
        cmd = [
            self.binary,
            "-m", self.model,
            "-f", wav_path,
            "-l", self.language,
            "-nt",   # no timestamps
            "-np",   # no prints (system info goes to stderr; stdout = text only)
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            raise RuntimeError(f"whisper-cli failed: {proc.stderr.strip()[:400]}")
        return _clean(proc.stdout)
