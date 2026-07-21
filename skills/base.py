"""Skill primitives: text normalization + the Skill/Match types.

A Skill is trigger pattern(s) + a handler. The router matches normalized text
against every skill's patterns; a match carries a confidence the router uses to
decide local-vs-escalate. Keeping match/run on the Skill means a smarter
classifier (Ollama, Phase 5) can be added behind the same interface.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable, Optional

# Conversational filler stripped before matching so "hey jarvis, could you open
# spotify please" normalizes to "open spotify".
_FILLERS = [
    r"\bhey jarvis\b", r"\bok jarvis\b", r"\bjarvis\b",
    r"\bplease\b", r"\bcan you\b", r"\bcould you\b",
    r"\bwould you\b", r"\bwill you\b", r"\bfor me\b", r"\bgo ahead and\b",
]
_FILLER_RE = re.compile("|".join(_FILLERS))


def normalize_text(text: str) -> str:
    """Lowercase, drop filler + punctuation, collapse whitespace."""
    t = text.lower().strip()
    t = t.replace("'", "").replace("’", "")  # contractions: "how's" -> "hows"
    t = _FILLER_RE.sub(" ", t)
    t = re.sub(r"[^\w%\s]", " ", t)   # keep letters, digits, %, spaces
    t = re.sub(r"\s+", " ", t).strip()
    return t


@dataclass
class Match:
    skill: "Skill"
    params: dict
    confidence: float


@dataclass
class Skill:
    name: str
    patterns: list                        # list[re.Pattern]
    handler: Callable[[dict], str]
    description: str = ""
    confidence: float = 0.95              # anchored patterns => a match is high-confidence

    def match(self, normalized: str) -> Optional[Match]:
        for pat in self.patterns:
            m = pat.search(normalized)
            if m:
                return Match(self, m.groupdict(), self.confidence)
        return None

    def run(self, params: dict) -> str:
        return self.handler(params or {})


def compile_patterns(*patterns: str) -> list:
    return [re.compile(p) for p in patterns]
