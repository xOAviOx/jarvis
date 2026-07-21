"""Screen capture via the built-in `screencapture` CLI (zero dependencies)."""
from __future__ import annotations

import subprocess


def capture_screen(path: str) -> str | None:
    """Capture the main display to `path`. Returns the path, or None on failure.

    `-x` silences the capture sound. Note: if the controlling app lacks Screen
    Recording permission, macOS may capture only the wallpaper (no windows).
    """
    p = subprocess.run(["screencapture", "-x", path], capture_output=True, text=True)
    if p.returncode != 0:
        return None
    return path
