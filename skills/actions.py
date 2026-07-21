"""Skill actions — the deterministic, no-AI handlers (single source of truth).

Each function takes a params dict (from the matched regex groups) and returns a
short string to speak. These stay plain functions on purpose: the router calls
them today, and Phase 5 will wrap the same functions as an MCP server / CLI so
Claude Code can call them as tools. No AI, no network — just macOS built-ins.
"""
from __future__ import annotations

import os
import re
import subprocess
from datetime import datetime

# Tunables (kept as constants; see config.toml notes).
VOLUME_STEP = 10          # percent per "volume up/down"
BRIGHTNESS_PRESSES = 3    # key taps per "brightness up/down"


def _run(cmd: list[str]) -> tuple[int, str, str]:
    p = subprocess.run(cmd, capture_output=True, text=True)
    return p.returncode, p.stdout, p.stderr


def _osascript(script: str) -> tuple[int, str, str]:
    return _run(["osascript", "-e", script])


def _humanize_size(token: str) -> str:
    """Turn df's '210Gi' / '1.2Ti' into speakable '210 gigabytes'."""
    m = re.match(r"([\d.]+)\s*([KMGTP])i?", token)
    if not m:
        return token
    num, unit = m.group(1), m.group(2)
    words = {"K": "kilobytes", "M": "megabytes", "G": "gigabytes",
             "T": "terabytes", "P": "petabytes"}
    return f"{num} {words.get(unit, 'bytes')}"


# ── App launching ────────────────────────────────────────────────────────
def open_app(params: dict) -> str:
    name = (params.get("app") or "").strip()
    name = re.sub(r"^the\s+", "", name)
    name = re.sub(r"\s+app$", "", name).strip()
    if not name:
        return "Which app would you like me to open?"
    rc, _out, _err = _run(["open", "-a", name])
    if rc != 0:
        return f"I couldn't find an app called {name}."
    return f"Opening {name}."


# ── Device info ──────────────────────────────────────────────────────────
def battery_status(params: dict) -> str:
    rc, out, _ = _run(["pmset", "-g", "batt"])
    if rc != 0:
        return "I couldn't read the battery status."
    low = out.lower()
    pct = (re.search(r"(\d+)%", out) or [None, "unknown"])[1]

    if "'ac power'" in low and "charged" in low:
        state = ", plugged in and fully charged"
    elif "charging" in low and "discharging" not in low:
        state = " and charging"
    elif "discharging" in low:
        tm = re.search(r"(\d+):(\d{2}) remaining", out)
        if tm and (int(tm.group(1)) or int(tm.group(2))):
            h, m = int(tm.group(1)), int(tm.group(2))
            parts = ([f"{h} hour{'s' if h != 1 else ''}"] if h else []) + \
                    ([f"{m} minutes"] if m else [])
            state = f", with about {' and '.join(parts)} remaining"
        else:
            state = " and discharging"
    else:
        state = ""
    return f"Battery is at {pct} percent{state}."


def disk_status(params: dict) -> str:
    rc, out, _ = _run(["df", "-h", "/"])
    if rc != 0:
        return "I couldn't read the disk usage."
    lines = out.strip().splitlines()
    if len(lines) < 2:
        return "I couldn't read the disk usage."
    f = lines[-1].split()
    # macOS df -h: Filesystem Size Used Avail Capacity iused ifree %iused Mounted
    size, avail, capacity = f[1], f[3], f[4]
    return (f"Your disk is {capacity} full, with {_humanize_size(avail)} free "
            f"out of {_humanize_size(size)}.")


def memory_status(params: dict) -> str:
    rc, total_out, _ = _run(["sysctl", "-n", "hw.memsize"])
    rc2, vm_out, _ = _run(["vm_stat"])
    if rc != 0 or rc2 != 0:
        return "I couldn't read the memory usage."
    total = int(total_out.strip())

    page = int((re.search(r"page size of (\d+)", vm_out) or [0, 4096])[1])
    def pages(label):
        m = re.search(rf"{label}:\s+(\d+)", vm_out)
        return int(m.group(1)) if m else 0
    available = (pages("Pages free") + pages("Pages inactive")
                 + pages("Pages speculative") + pages("Pages purgeable")) * page
    used = max(0, total - available)
    gb = 1024 ** 3
    return (f"Using about {used / gb:.1f} of {total / gb:.0f} "
            f"gigabytes of memory.")


def cpu_status(params: dict) -> str:
    load1, _load5, _load15 = os.getloadavg()
    cores = os.cpu_count() or 0
    return (f"CPU load average is {load1:.1f} over the last minute, "
            f"across {cores} cores.")


def macos_version(params: dict) -> str:
    rc, out, _ = _run(["sw_vers"])
    if rc != 0:
        return "I couldn't read the macOS version."
    name = (re.search(r"ProductName:\s*(.+)", out) or [None, "macOS"])[1].strip()
    ver = (re.search(r"ProductVersion:\s*(.+)", out) or [None, ""])[1].strip()
    return f"You're running {name} {ver}.".strip()


def system_status(params: dict) -> str:
    return " ".join([
        battery_status({}),
        memory_status({}),
        disk_status({}),
        cpu_status({}),
    ])


# ── Controls ─────────────────────────────────────────────────────────────
def _current_volume() -> int:
    rc, out, _ = _osascript("output volume of (get volume settings)")
    try:
        return int(out.strip())
    except ValueError:
        return 50


def set_volume(params: dict) -> str:
    if params.get("vol_mute"):
        if params["vol_mute"] == "unmute":
            _osascript("set volume output muted false")
            return "Unmuted."
        _osascript("set volume output muted true")
        return "Muted."

    if params.get("vol_level") is not None:
        level = max(0, min(100, int(params["vol_level"])))
        _osascript(f"set volume output volume {level}")
        return f"Volume set to {level} percent."

    word = params.get("vol_word")
    direction = params.get("vol_dir") or ("up" if word == "louder" else "down")
    cur = _current_volume()
    new = max(0, min(100, cur + (VOLUME_STEP if direction == "up" else -VOLUME_STEP)))
    _osascript(f"set volume output muted false")
    _osascript(f"set volume output volume {new}")
    return f"Volume {direction}."


def set_brightness(params: dict) -> str:
    word = params.get("br_word")
    direction = params.get("br_dir") or ("up" if word == "brighter" else "down")
    # 144 = brightness up, 145 = brightness down (System Events key codes).
    # Best-effort; depends on the active display supporting these keys.
    code = 144 if direction == "up" else 145
    for _ in range(BRIGHTNESS_PRESSES):
        _osascript(f'tell application "System Events" to key code {code}')
    return f"Brightness {direction}."


def lock_screen(params: dict) -> str:
    # Cmd+Ctrl+Q is the built-in lock shortcut on modern macOS. Uses the
    # Accessibility permission the app already needs for the hotkey.
    _osascript('tell application "System Events" to keystroke "q" '
               'using {command down, control down}')
    return "Locking the screen."


# ── Time / date ──────────────────────────────────────────────────────────
def current_time(params: dict) -> str:
    now = datetime.now()
    hour12 = now.hour % 12 or 12
    ampm = "AM" if now.hour < 12 else "PM"
    return f"It's {hour12}:{now.minute:02d} {ampm}."


def current_date(params: dict) -> str:
    now = datetime.now()
    return f"Today is {now:%A}, {now:%B} {now.day}, {now.year}."
