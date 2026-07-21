"""Microphone capture for push-to-talk.

Records 16 kHz / mono / int16 audio (exactly what whisper.cpp wants) for as
long as the hotkey is held, then writes a temporary WAV file.
"""
from __future__ import annotations

import tempfile
import threading
import wave

import numpy as np
import sounddevice as sd

# Discard anything shorter than this — it's almost certainly an accidental tap
# on the hotkey, not real speech. This keeps junk out of the Claude pipe.
MIN_SECONDS = 0.3


def resolve_input_device(name: str | None):
    """Map a device name substring to a sounddevice index. None = default mic."""
    if not name:
        return None
    for idx, dev in enumerate(sd.query_devices()):
        if dev["max_input_channels"] > 0 and name.lower() in dev["name"].lower():
            return idx
    raise ValueError(f"no input device matching {name!r}; run: python -m voice.recorder")


class Recorder:
    def __init__(self, samplerate: int = 16000, channels: int = 1, device=None):
        self.samplerate = samplerate
        self.channels = channels
        self.device = device
        self._stream: sd.InputStream | None = None
        self._frames: list[np.ndarray] = []
        self._lock = threading.Lock()

    def _callback(self, indata, frames, time_info, status):  # runs on PortAudio thread
        with self._lock:
            self._frames.append(indata.copy())

    def start(self) -> None:
        with self._lock:
            self._frames = []
        self._stream = sd.InputStream(
            samplerate=self.samplerate,
            channels=self.channels,
            dtype="int16",
            device=self.device,
            callback=self._callback,
        )
        self._stream.start()

    def stop(self) -> str | None:
        """Stop recording and return a WAV path, or None if nothing usable."""
        if self._stream is not None:
            self._stream.stop()
            self._stream.close()
            self._stream = None

        with self._lock:
            frames = self._frames
            self._frames = []

        if not frames:
            return None

        audio = np.concatenate(frames, axis=0)
        if len(audio) / self.samplerate < MIN_SECONDS:
            return None

        path = tempfile.mktemp(prefix="jarvis_", suffix=".wav")
        with wave.open(path, "wb") as wf:
            wf.setnchannels(self.channels)
            wf.setsampwidth(2)  # int16 => 2 bytes
            wf.setframerate(self.samplerate)
            wf.writeframes(audio.tobytes())
        return path


if __name__ == "__main__":
    # Utility: list available input devices so you can set audio.input_device.
    print("Input devices (index: name):")
    for idx, dev in enumerate(sd.query_devices()):
        if dev["max_input_channels"] > 0:
            print(f"  {idx}: {dev['name']}")
