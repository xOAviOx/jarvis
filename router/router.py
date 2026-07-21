"""The router: transcript in, decision out.

    decision = Router().route(text)
    decision.kind == "local"    -> run decision.skill instantly, no Claude
    decision.kind == "escalate" -> hand off to the Claude reasoning tier

Phase 2 uses normalized keyword/regex matching. The interface is deliberately
small so Phase 5 can insert an Ollama classifier as another matcher (tried
before escalating) without changing callers. Core rule: only go local on a
high-confidence match; when unsure, escalate.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from skills.base import Skill, normalize_text
from skills.registry import SKILLS

LOCAL = "local"
ESCALATE = "escalate"


@dataclass
class Decision:
    kind: str
    skill: Optional[Skill] = None
    params: Optional[dict] = None
    normalized: str = ""


class Router:
    def __init__(self, skills: list[Skill] = SKILLS, threshold: float = 0.8):
        self.skills = skills
        self.threshold = threshold

    def route(self, text: str) -> Decision:
        norm = normalize_text(text)
        best = None
        for skill in self.skills:
            m = skill.match(norm)
            if m and (best is None or m.confidence > best.confidence):
                best = m
        if best and best.confidence >= self.threshold:
            return Decision(LOCAL, best.skill, best.params, norm)
        return Decision(ESCALATE, normalized=norm)


_default = Router()


def route(text: str) -> Decision:
    return _default.route(text)
