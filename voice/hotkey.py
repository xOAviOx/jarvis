"""Global push-to-talk hotkey via pynput.

Fires on_start when the configured key combo becomes fully held, and on_stop
when it's released. Requires macOS Accessibility permission for the process
that runs it (usually your terminal app).
"""
from __future__ import annotations

from typing import Callable

from pynput import keyboard

Key = keyboard.Key
KeyCode = keyboard.KeyCode

# Each token maps to the SET of concrete pynput keys that satisfy it, so a
# generic "cmd" matches either the left or right Command key.
_MOD_ALIASES: dict[str, set] = {
    "cmd": {Key.cmd, Key.cmd_l, Key.cmd_r},
    "ctrl": {Key.ctrl, Key.ctrl_l, Key.ctrl_r},
    "alt": {Key.alt, Key.alt_l, Key.alt_r},
    "shift": {Key.shift, Key.shift_l, Key.shift_r},
    # right-side only (handy for single-key PTT like right Option)
    "cmd_r": {Key.cmd_r},
    "ctrl_r": {Key.ctrl_r},
    "alt_r": {Key.alt_r},
    "shift_r": {Key.shift_r},
}


def _resolve(token: str) -> set:
    t = token.lower().strip()
    if t in _MOD_ALIASES:
        return set(_MOD_ALIASES[t])
    if len(t) == 1:
        return {KeyCode.from_char(t)}
    named = getattr(Key, t, None)  # "space", "f8", "enter", ...
    if named is not None:
        return {named}
    raise ValueError(f"unknown hotkey token: {token!r}")


class PushToTalk:
    def __init__(self, keys: list[str], on_start: Callable[[], None],
                 on_stop: Callable[[], None]):
        if not keys:
            raise ValueError("hotkey.keys must not be empty")
        self._key_sets = [_resolve(k) for k in keys]
        self._on_start = on_start
        self._on_stop = on_stop
        self._pressed: set = set()
        self._active = False
        self._listener: keyboard.Listener | None = None

    def _combo_down(self) -> bool:
        # Every configured token must have at least one of its variants pressed.
        return all(any(k in self._pressed for k in ks) for ks in self._key_sets)

    def _press(self, key):
        self._pressed.add(key)
        if not self._active and self._combo_down():
            self._active = True
            self._on_start()

    def _release(self, key):
        self._pressed.discard(key)
        if self._active and not self._combo_down():
            self._active = False
            self._on_stop()

    def start(self) -> None:
        self._listener = keyboard.Listener(on_press=self._press, on_release=self._release)
        self._listener.start()

    def join(self) -> None:
        if self._listener is not None:
            self._listener.join()

    def stop(self) -> None:
        if self._listener is not None:
            self._listener.stop()
