#!/usr/bin/env python3
"""Jarvis skills exposed as an MCP server (stdio, zero dependencies) — Phase 5.

This wraps the deterministic handlers in ``skills/actions.py`` — the single
source of truth — as MCP tools, so headless Claude Code (``claude -p
--mcp-config``) can CALL them during an escalated request. That turns an
ambiguous or multi-step command the keyword router can't match ("it's too bright
and too loud", "open my mail and my calendar") into real actions, instead of
Claude only describing what to do.

Why hand-rolled instead of the ``mcp`` SDK: the whole project is deliberately
minimal-dependency and runs on the main app's Python (3.14), where the SDK's
native deps (pydantic-core) can lack wheels — the same wall we hit with Kokoro.
The stdio JSON-RPC surface we need is tiny, so we implement it with the standard
library alone. It runs in the very interpreter that launches Jarvis, nothing to
install.

Protocol: newline-delimited JSON-RPC 2.0 over stdin/stdout (the MCP stdio
transport). Exactly one JSON object per line, no embedded newlines. Everything
that is NOT a protocol message — logs, tracebacks — goes to stderr, so it can
never corrupt the stream (the lesson from the Kokoro stdout bug).

Run standalone:
    python skills/mcp_server.py --list-tools     # names + descriptions to stderr
    python skills/mcp_server.py --help
"""
from __future__ import annotations

import json
import os
import sys
from typing import Any, Callable

# When Claude spawns us by absolute path, the project root isn't on sys.path.
# Add it so `from skills import actions` resolves regardless of cwd.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from skills import actions  # noqa: E402

SERVER_NAME = "jarvis_skills"
SERVER_VERSION = "0.1.0"
# Echoed back to the client on initialize; used only if it doesn't send one.
DEFAULT_PROTOCOL_VERSION = "2025-06-18"

_NO_ARGS: dict[str, Any] = {"type": "object", "properties": {}, "additionalProperties": False}


class MethodNotFound(Exception):
    """Raised for an unknown JSON-RPC method (-> error -32601)."""


# ── Argument adapters ──────────────────────────────────────────────────────
# Each maps a clean, agent-facing argument dict onto the internal params shape
# that the corresponding actions.py handler expects. No behavior is
# reimplemented here — actions.py stays the single source of truth.

def _open_app(args: dict) -> str:
    return actions.open_app({"app": (args.get("name") or "")})


def _set_volume(args: dict) -> str:
    if args.get("mute"):
        return actions.set_volume({"vol_mute": args["mute"]})
    if args.get("level") is not None:
        return actions.set_volume({"vol_level": args["level"]})
    if args.get("direction"):
        return actions.set_volume({"vol_dir": args["direction"]})
    return "Tell me a level (0-100), a direction (up/down), or mute/unmute."


def _set_brightness(args: dict) -> str:
    return actions.set_brightness({"br_dir": args.get("direction")})


def _tool(name: str, title: str, description: str, schema: dict,
          handler: Callable[[dict], str], read_only: bool) -> dict:
    return {
        "name": name,
        "description": description,
        "inputSchema": schema,
        "annotations": {
            "title": title,
            "readOnlyHint": read_only,
            # None of these destroy data; locking/opening/adjusting are reversible.
            "destructiveHint": False,
            "idempotentHint": read_only,
            # Everything is local macOS state — no external/networked entities.
            "openWorldHint": False,
        },
        "_handler": handler,
    }


# ── Tool registry ──────────────────────────────────────────────────────────
TOOLS: list[dict] = [
    _tool(
        "open_app", "Open a macOS app",
        "Launch a macOS application by name (e.g. 'Spotify', 'Safari', 'Mail'). "
        "Returns a short confirmation, or a not-found message if no such app.",
        {"type": "object",
         "properties": {"name": {"type": "string",
                                 "description": "App name as shown in /Applications, e.g. 'Spotify'"}},
         "required": ["name"], "additionalProperties": False},
        _open_app, read_only=False),

    _tool("get_battery", "Battery status",
          "Report the battery percentage and charging state.",
          _NO_ARGS, lambda a: actions.battery_status({}), read_only=True),
    _tool("get_disk", "Disk usage",
          "Report free and used disk space on the startup volume.",
          _NO_ARGS, lambda a: actions.disk_status({}), read_only=True),
    _tool("get_memory", "Memory usage",
          "Report how much RAM is currently in use.",
          _NO_ARGS, lambda a: actions.memory_status({}), read_only=True),
    _tool("get_cpu", "CPU load",
          "Report the 1-minute CPU load average and the number of cores.",
          _NO_ARGS, lambda a: actions.cpu_status({}), read_only=True),
    _tool("get_macos_version", "macOS version",
          "Report the macOS product name and version.",
          _NO_ARGS, lambda a: actions.macos_version({}), read_only=True),
    _tool("get_system_status", "System status",
          "Report battery, memory, disk, and CPU together in one summary.",
          _NO_ARGS, lambda a: actions.system_status({}), read_only=True),
    _tool("get_time", "Current time",
          "Report the current local time.",
          _NO_ARGS, lambda a: actions.current_time({}), read_only=True),
    _tool("get_date", "Current date",
          "Report today's date (day of week, month, day, year).",
          _NO_ARGS, lambda a: actions.current_date({}), read_only=True),

    _tool(
        "set_volume", "Set output volume",
        "Adjust the system output volume. Provide exactly one of: 'level' "
        "(0-100 absolute), 'direction' ('up'/'down' by one step), or 'mute' "
        "('mute'/'unmute').",
        {"type": "object",
         "properties": {
             "level": {"type": "integer", "minimum": 0, "maximum": 100,
                       "description": "Absolute volume, 0-100"},
             "direction": {"type": "string", "enum": ["up", "down"],
                           "description": "Nudge volume up or down by one step"},
             "mute": {"type": "string", "enum": ["mute", "unmute"],
                      "description": "Mute or unmute output"}},
         "additionalProperties": False},
        _set_volume, read_only=False),

    _tool(
        "set_brightness", "Set screen brightness",
        "Nudge the screen brightness up or down (best-effort; depends on the "
        "active display supporting brightness keys).",
        {"type": "object",
         "properties": {"direction": {"type": "string", "enum": ["up", "down"]}},
         "required": ["direction"], "additionalProperties": False},
        _set_brightness, read_only=False),

    _tool("lock_screen", "Lock the screen",
          "Lock the Mac screen immediately (Cmd+Ctrl+Q).",
          _NO_ARGS, lambda a: actions.lock_screen({}), read_only=False),
]

_TOOLS_BY_NAME = {t["name"]: t for t in TOOLS}


def _public(tool: dict) -> dict:
    """The client-facing view of a tool (drop our private '_handler')."""
    return {k: tool[k] for k in ("name", "description", "inputSchema", "annotations")}


def _tool_error(message: str) -> dict:
    """A tools/call result flagged as an error (per MCP, tool failures are
    reported in the result via isError, not as JSON-RPC protocol errors)."""
    return {"content": [{"type": "text", "text": f"Error: {message}"}], "isError": True}


# ── Dispatch ────────────────────────────────────────────────────────────────
def handle(method: str, params: dict | None) -> dict:
    params = params or {}
    if method == "initialize":
        return {
            "protocolVersion": params.get("protocolVersion") or DEFAULT_PROTOCOL_VERSION,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
        }
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": [_public(t) for t in TOOLS]}
    # We advertise only tools, but some clients still probe these; answer empty.
    if method == "resources/list":
        return {"resources": []}
    if method == "prompts/list":
        return {"prompts": []}
    if method == "tools/call":
        name = params.get("name")
        tool = _TOOLS_BY_NAME.get(name)
        if tool is None:
            return _tool_error(f"unknown tool {name!r}")
        try:
            text = tool["_handler"](params.get("arguments") or {})
        except Exception as e:  # noqa: BLE001 — surface as a tool error, keep serving
            return _tool_error(f"{type(e).__name__}: {e}")
        return {"content": [{"type": "text", "text": str(text)}], "isError": False}
    raise MethodNotFound(method)


def _send(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


def serve() -> int:
    # readline() (not `for line in stdin`) so each request is answered as soon as
    # it arrives, without Python's iterator read-ahead stalling the exchange.
    while True:
        line = sys.stdin.readline()
        if not line:  # EOF: client closed the pipe
            return 0
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            _send({"jsonrpc": "2.0", "id": None,
                   "error": {"code": -32700, "message": "Parse error"}})
            continue

        is_request = "id" in msg  # notifications omit "id" and get no reply
        msg_id = msg.get("id")
        try:
            result = handle(msg.get("method"), msg.get("params"))
        except MethodNotFound as e:
            if is_request:
                _send({"jsonrpc": "2.0", "id": msg_id,
                       "error": {"code": -32601, "message": f"Method not found: {e}"}})
            continue
        except Exception as e:  # noqa: BLE001
            if is_request:
                _send({"jsonrpc": "2.0", "id": msg_id,
                       "error": {"code": -32603,
                                 "message": f"Internal error: {type(e).__name__}: {e}"}})
            continue
        if is_request:
            _send({"jsonrpc": "2.0", "id": msg_id, "result": result})


def main(argv: list[str]) -> int:
    if "--help" in argv or "-h" in argv:
        sys.stderr.write(
            "Jarvis skills MCP server (stdio JSON-RPC 2.0).\n"
            "Run with no arguments; an MCP client (Claude Code via --mcp-config) "
            "speaks to it over stdin/stdout.\n"
            "  --list-tools   print tool names + descriptions to stderr and exit\n")
        return 0
    if "--list-tools" in argv:
        for t in TOOLS:
            sys.stderr.write(f"{t['name']}: {t['description']}\n")
        return 0
    return serve()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
