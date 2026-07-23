#!/usr/bin/env python3
"""Persistent Kokoro-82M synthesis server.

Runs in the dedicated Python 3.11 venv (`.venv-kokoro`) because Kokoro's G2P
stack (misaki → spacy) has no wheels for the main app's Python 3.14. The model
is loaded ONCE; the main app talks to this over stdin/stdout.

Line protocol (one JSON object per line):
  startup ->  {"ready": true}  |  {"ready": false, "error": "..."}
  request <-  {"text": "...", "out": "/path/to.wav"}
  reply   ->  {"ok": true}     |  {"ok": false, "error": "..."}

Audio is written as 24 kHz mono WAV to the requested path; the caller plays it.
"""
import json
import os
import sys

# Reroute fd 1 (stdout) to stderr BEFORE importing heavy libs, so any chatter
# they emit — Python prints or C-level writes — can't corrupt the JSON protocol.
# The protocol is written through a saved copy of the original stdout.
_proto = os.fdopen(os.dup(1), "w")
os.dup2(2, 1)
sys.stdout = sys.stderr


def main() -> int:
    voice = sys.argv[1] if len(sys.argv) > 1 else "af_heart"
    lang = sys.argv[2] if len(sys.argv) > 2 else "a"

    def emit(obj):
        _proto.write(json.dumps(obj) + "\n")
        _proto.flush()

    try:
        import numpy as np
        import soundfile as sf
        from kokoro import KPipeline

        pipeline = KPipeline(lang_code=lang)
        # Warm up: forces the one-time voice download and JITs the graph so the
        # first real request is fast.
        for _ in pipeline("Ready.", voice=voice):
            pass
    except Exception as e:  # noqa: BLE001
        emit({"ready": False, "error": repr(e)})
        return 1

    emit({"ready": True})

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
            text, out = req["text"], req["out"]
            chunks = []
            for _gs, _ps, audio in pipeline(text, voice=voice):
                a = audio.detach().cpu().numpy() if hasattr(audio, "detach") else audio
                chunks.append(np.asarray(a, dtype=np.float32).reshape(-1))
            wav = np.concatenate(chunks) if chunks else np.zeros(1, dtype=np.float32)
            sf.write(out, wav, 24000)
            emit({"ok": True})
        except Exception as e:  # noqa: BLE001
            emit({"ok": False, "error": repr(e)})

    return 0


if __name__ == "__main__":
    sys.exit(main())
