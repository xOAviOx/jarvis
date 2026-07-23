"""Load and normalize Jarvis configuration from config.toml.

Python 3.11+ ships tomllib in the stdlib, so there is no third-party TOML dep.
"""
from __future__ import annotations

import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def load_config(path: str = "config.toml") -> dict:
    p = Path(path)
    cfg_path = p if p.is_absolute() else (ROOT / p)
    if not cfg_path.exists():
        raise FileNotFoundError(f"config file not found: {cfg_path}")

    with open(cfg_path, "rb") as f:
        cfg = tomllib.load(f)

    # Resolve the whisper model path relative to the project root.
    model = cfg.get("stt", {}).get("model", "")
    if model and not Path(model).is_absolute():
        cfg["stt"]["model"] = str((ROOT / model).resolve())

    # Make the Kokoro venv Python absolute — but do NOT resolve() it: that would
    # follow the venv's bin/python symlink to the base interpreter, and the venv
    # only activates when invoked through its own bin/python path.
    kpy = cfg.get("tts", {}).get("kokoro_python", "")
    if kpy and not Path(kpy).is_absolute():
        cfg["tts"]["kokoro_python"] = str(ROOT / kpy)

    # Phase 5: the MCP server's interpreter (if the user pinned one). Empty means
    # "use the Python running Jarvis", resolved in main.py via sys.executable.
    mpy = cfg.get("mcp", {}).get("python", "")
    if mpy and not Path(mpy).is_absolute():
        cfg["mcp"]["python"] = str(ROOT / mpy)

    cfg["_root"] = str(ROOT)
    return cfg
