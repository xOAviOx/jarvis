"""Skill registry (Phase 2) — the deterministic, no-AI tier.

Each skill = trigger pattern(s) + a handler function. Handlers here will be the
single source of truth: the local router calls them directly, and Phase 5 wraps
the same functions as an MCP server / CLI scripts so Claude Code can call them
as tools during multi-step tasks. Empty for now.
"""
