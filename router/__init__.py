"""Router (Phase 2).

Decides whether a transcript is a high-confidence local skill match (run it
instantly, no AI) or should escalate to the Claude reasoning tier. Empty for
now — Phase 1 sends every transcript straight to Claude.

Design note for Phase 2: expose a single function

    route(text) -> ("skill", handler, args) | ("escalate", None, None)

so a smarter classifier (Ollama, Phase 5) can be dropped in behind the same
interface. Bias toward escalation whenever confidence is low.
"""
