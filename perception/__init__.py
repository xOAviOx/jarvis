"""Perception (Phase 3) — screen context on escalation.

When the router escalates, capture the screen and OCR it so the Claude prompt
includes what's actually on the display. A cheap change-detection guard (exact
frame hash) skips re-OCRing identical back-to-back frames and reuses the cached
text — OCR is the expensive step, capture is cheap.
"""
from __future__ import annotations

import hashlib
import re

from perception.screen import capture_screen
from perception.ocr import ocr_image


def _file_sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def _clean(text: str) -> str:
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


class Perception:
    def __init__(self, frame_path: str = "/tmp/jarvis_frame.png", max_chars: int = 6000):
        self.frame_path = frame_path
        self.max_chars = max_chars
        self._last_hash: str | None = None
        self._last_text: str = ""
        self._last_engine: str = ""

    def screen_context(self) -> tuple[str, dict]:
        """Capture + OCR the screen (or reuse cache if unchanged).

        Returns (text, meta) where meta = {engine, cached, chars, truncated}.
        """
        path = capture_screen(self.frame_path)
        if not path:
            return "", {"engine": "none", "cached": False, "chars": 0,
                        "error": "capture_failed"}

        digest = _file_sha256(path)
        if digest == self._last_hash:
            return self._last_text, {"engine": self._last_engine, "cached": True,
                                     "chars": len(self._last_text), "truncated": False}

        raw, engine = ocr_image(path)
        text = _clean(raw)
        truncated = len(text) > self.max_chars
        text = text[: self.max_chars]

        self._last_hash = digest
        self._last_text = text
        self._last_engine = engine
        return text, {"engine": engine, "cached": False, "chars": len(text),
                      "truncated": truncated}
