"""Headless Claude Code client.

Runs `claude -p <prompt> --output-format json` and returns ONLY the `.result`
field — never the agent's tool-use chatter. Keeps a session_id so follow-up
questions have short-term conversational memory (via --resume); reset() starts
a fresh session.
"""
from __future__ import annotations

import json
import subprocess


class ClaudeSession:
    def __init__(self, allowed_tools: list[str] | None = None,
                 append_system_prompt: str | None = None, binary: str = "claude",
                 mcp_config_path: str | None = None, strict_mcp: bool = False):
        self.binary = binary
        self.allowed_tools = allowed_tools or ["Read"]
        self.append_system_prompt = append_system_prompt
        # Phase 5: a JSON file describing the local skills MCP server. When set,
        # Claude can call those tools; strict_mcp keeps it to ONLY this server
        # (ignoring any global MCP config), so the tool surface stays narrow.
        self.mcp_config_path = mcp_config_path
        self.strict_mcp = strict_mcp
        self.session_id: str | None = None

    def reset(self) -> None:
        """Drop conversational memory; the next ask() starts a new session."""
        self.session_id = None

    def ask(self, prompt: str) -> str:
        cmd = [
            self.binary,
            "-p", prompt,
            "--output-format", "json",
            "--allowedTools", ",".join(self.allowed_tools),
        ]
        if self.mcp_config_path:
            cmd += ["--mcp-config", self.mcp_config_path]
            if self.strict_mcp:
                # Use ONLY our server; ignore the user's other global MCP servers.
                cmd += ["--strict-mcp-config"]
        if self.append_system_prompt:
            cmd += ["--append-system-prompt", self.append_system_prompt]
        if self.session_id:
            cmd += ["--resume", self.session_id]

        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            raise RuntimeError(
                f"claude -p failed (exit {proc.returncode}): "
                f"{proc.stderr.strip()[:400] or proc.stdout.strip()[:400]}"
            )

        try:
            data = json.loads(proc.stdout)
        except json.JSONDecodeError:
            raise RuntimeError(f"could not parse claude JSON output: {proc.stdout[:400]!r}")

        if data.get("is_error"):
            raise RuntimeError(f"claude returned an error: {data.get('result')}")

        # Track the session so the next turn can --resume it.
        self.session_id = data.get("session_id") or self.session_id
        return (data.get("result") or "").strip()
