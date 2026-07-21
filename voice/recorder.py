"""Microphone capture for push-to-talk.

Robustness notes (learned the hard way on macOS/CoreAudio):
  • We capture float32 at the device's NATIVE sample rate, then resample to
    16 kHz for whisper.cpp. Forcing int16 @ 16 kHz straight onto the hardware
    makes AUHAL raise "Invalid Property Value" (PaErrorCode -9986) because
    CoreAudio negotiates in float32 at 44.1/48 kHz. Native-format capture +
    resample sidesteps that entire class of errors.
  • start()/stop() try several sample rates and never assume success.
"""
from __future__ import annotations

import tempfile
import threading
import wave

import numpy as np
import sounddevice as sd

# Discard anything shorter than this — almost certainly an accidental hotkey tap.
MIN_SECONDS = 0.3
# Below this peak amplitude the capture is effectively silent — usually a sign
# the Microphone permission hasn't been granted.
SILENCE_PEAK = 1e-4


def resolve_input_device(name: str | None):
    """Map a device name substring to a sounddevice index. None = default mic."""
    if not name:
        return None
    for idx, dev in enumerate(sd.query_devices()):
        if dev["max_input_channels"] > 0 and name.lower() in dev["name"].lower():
            return idx
    raise ValueError(f"no input device matching {name!r}; run: python -m voice.recorder")


def _resample(x: np.ndarray, sr_in: int, sr_out: int) -> np.ndarray:
    if sr_in == sr_out or len(x) == 0:
        return x
    n_out = int(round(len(x) * sr_out / sr_in))
    if n_out <= 0:
        return x[:0]
    idx = np.linspace(0.0, len(x) - 1, n_out)
    return np.interp(idx, np.arange(len(x)), x).astype(np.float32)


class Recorder:
    def __init__(self, target_samplerate: int = 16000, channels: int = 1, device=None):
        self.target_samplerate = target_samplerate
        self.channels = channels
        self.device = device
        self._stream: sd.InputStream | None = None
        self._frames: list[np.ndarray] = []
        self._lock = threading.Lock()
        self._capture_sr = target_samplerate
        self.last_peak = 0.0

    def _callback(self, indata, frames, time_info, status):  # PortAudio thread
        with self._lock:
            self._frames.append(indata.copy())

    def _candidate_rates(self) -> list[int]:
        rates: list[int] = []
        try:
            info = (sd.query_devices(self.device, "input") if self.device is not None
                    else sd.query_devices(kind="input"))
            rates.append(int(info["default_samplerate"]))
        except Exception:
            pass
        for r in (48000, 44100, 16000):
            if r not in rates:
                rates.append(r)
        return rates

    def start(self) -> None:
        """Open the mic. Raises RuntimeError if no sample rate works."""
        with self._lock:
            self._frames = []
        last_err = None
        for sr in self._candidate_rates():
            try:
                stream = sd.InputStream(
                    samplerate=sr,
                    channels=self.channels,
                    dtype="float32",
                    device=self.device,
                    callback=self._callback,
                )
                stream.start()
                self._stream = stream
                self._capture_sr = sr
                return
            except Exception as e:  # try the next rate
                last_err = e
        raise RuntimeError(f"could not open microphone: {last_err}")

    def stop(self) -> str | None:
        """Stop recording, resample to 16 kHz, and return a WAV path (or None)."""
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            finally:
                self._stream = None

        with self._lock:
            frames = self._frames
            self._frames = []

        if not frames:
            return None

        audio = np.concatenate(frames, axis=0).reshape(-1).astype(np.float32)
        self.last_peak = float(np.abs(audio).max()) if len(audio) else 0.0
        if len(audio) / self._capture_sr < MIN_SECONDS:
            return None

        audio16 = _resample(audio, self._capture_sr, self.target_samplerate)
        pcm = np.clip(audio16 * 32767.0, -32768, 32767).astype(np.int16)

        path = tempfile.mktemp(prefix="jarvis_", suffix=".wav")
        with wave.open(path, "wb") as wf:
            wf.setnchannels(self.channels)
            wf.setsampwidth(2)  # int16
            wf.setframerate(self.target_samplerate)
            wf.writeframes(pcm.tobytes())
        return path


if __name__ == "__main__":
    print("Input devices (index: name):")
    for idx, dev in enumerate(sd.query_devices()):
        if dev["max_input_channels"] > 0:
            print(f"  {idx}: {dev['name']}  (default {int(dev['default_samplerate'])} Hz)")
