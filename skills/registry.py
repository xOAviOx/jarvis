"""The skill registry: trigger patterns wired to action handlers.

Order matters only for ties — more specific skills are listed first. Patterns
are anchored/specific so that a match implies high confidence; anything that
doesn't clearly match falls through to escalation (bias toward Claude).
"""
from __future__ import annotations

from skills import actions
from skills.base import Skill, compile_patterns

SKILLS: list[Skill] = [
    # ── App launching ────────────────────────────────────────────────
    Skill(
        name="open_app",
        description="Open/launch a macOS application",
        patterns=compile_patterns(
            r"^(?:open|launch|open up|fire up|boot up|bring up)\s+(?P<app>.+)$",
        ),
        handler=actions.open_app,
    ),

    # ── Time / date (before generic device info) ─────────────────────
    Skill(
        name="time",
        description="Current time",
        patterns=compile_patterns(
            r"\bwhat(?:'?s| is)? the time\b",
            r"\bwhat time is it\b",
            r"\b(?:current|the) time\b",
            r"\btell me the time\b",
        ),
        handler=actions.current_time,
    ),
    Skill(
        name="date",
        description="Current date / day",
        patterns=compile_patterns(
            r"\bwhat(?:'?s| is)? (?:the |today'?s )?date\b",
            r"\bwhat day is it\b",
            r"\btoday'?s date\b",
            r"\bwhat'?s today\b",
        ),
        handler=actions.current_date,
    ),

    # ── Combined status (before the individual metrics) ──────────────
    Skill(
        name="system_status",
        description="Overall system status",
        patterns=compile_patterns(
            r"\bsystem (?:status|info|information)\b",
            r"\bhow'?s my (?:mac|computer|system|laptop)\b",
            r"\bdevice info\b",
            r"\b(?:mac|computer) status\b",
        ),
        handler=actions.system_status,
    ),

    # ── Device info ──────────────────────────────────────────────────
    Skill(
        name="battery",
        description="Battery level / charging state",
        patterns=compile_patterns(
            r"\bbattery\b",
            r"\bhow much (?:battery|charge)\b",
            r"\bam i charging\b",
            r"\bpower (?:level|status)\b",
        ),
        handler=actions.battery_status,
    ),
    Skill(
        name="disk",
        description="Disk / storage usage",
        patterns=compile_patterns(
            r"\bdisk\b",
            r"\bstorage\b",
            r"\bfree space\b",
            r"\bhow much (?:space|storage)\b",
        ),
        handler=actions.disk_status,
    ),
    Skill(
        name="memory",
        description="Memory / RAM usage",
        patterns=compile_patterns(
            r"\bmemory\b",
            r"\bram\b",
            r"\bhow much (?:memory|ram)\b",
        ),
        handler=actions.memory_status,
    ),
    Skill(
        name="cpu",
        description="CPU load",
        patterns=compile_patterns(
            r"\bcpu\b",
            r"\bprocessor\b",
            r"\bload average\b",
            r"\bhow busy\b",
        ),
        handler=actions.cpu_status,
    ),
    Skill(
        name="macos_version",
        description="macOS version",
        patterns=compile_patterns(
            r"\bmac ?os version\b",
            r"\bwhat version of mac ?os\b",
            r"\bwhich mac ?os\b",
            r"\bos version\b",
            r"\bsoftware version\b",
        ),
        handler=actions.macos_version,
    ),

    # ── Controls ─────────────────────────────────────────────────────
    Skill(
        name="volume",
        description="Volume up/down/mute/set",
        patterns=compile_patterns(
            r"set (?:the )?volume to (?P<vol_level>\d+)",
            r"(?:turn (?:the )?(?:volume )?|volume )(?P<vol_dir>up|down)",
            r"\b(?P<vol_word>louder|quieter|softer)\b",
            r"\b(?P<vol_mute>unmute|mute)\b",
        ),
        handler=actions.set_volume,
    ),
    Skill(
        name="brightness",
        description="Screen brightness up/down",
        patterns=compile_patterns(
            r"(?:set (?:the )?)?(?:screen |display )?brightness (?P<br_dir>up|down)",
            r"\b(?P<br_word>brighter|dimmer)\b",
        ),
        handler=actions.set_brightness,
    ),
    Skill(
        name="lock_screen",
        description="Lock the screen",
        patterns=compile_patterns(
            r"\block (?:the )?(?:screen|mac|computer|display|laptop)\b",
            r"\block it\b",
        ),
        handler=actions.lock_screen,
    ),
]
