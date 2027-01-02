"""Fail before announcing readiness if an embedded backend is incomplete."""
import hashlib
import json
import os
from pathlib import Path
import sys


def check_runtime():
    # Keep development overrides out of Electron's embedded backend.
    os.environ.pop("LUDO_SIGIL_LIB", None)
    os.environ.pop("ROMM_7ZIP", None)
    from romm_sync_engine import title_ids

    native = Path(title_ids.__file__).resolve().parent / "bin/windows-x86_64"
    try:
        manifest = json.loads((native / "manifest.json").read_text("utf-8"))
        if manifest["python"] != ".".join(map(str, sys.version_info[:3])):
            raise ValueError("unexpected embedded Python version")
        if manifest["sigil_commit"] != title_ids.bundled_commit():
            raise ValueError("Sigil revision differs from SIGIL_COMMIT")
        for name in ("sigil.dll", "7za.exe"):
            with (native / name).open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != manifest["files"][name]:
                    raise ValueError(f"checksum mismatch for {name}")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise RuntimeError(f"Incomplete Windows runtime: {exc}") from exc

    # These imports otherwise degrade to optional features in the shared engine.
    import py7zr  # noqa: F401
    import psutil  # noqa: F401
    import qrcode  # noqa: F401
    import socketio  # noqa: F401
    from PIL import Image  # noqa: F401
    from watchdog.observers import Observer  # noqa: F401
    from romm_sync_engine import sigil_saves, switch_nsz

    if not sigil_saves.available():
        raise RuntimeError(f"Cannot load Sigil save support from {native / 'sigil.dll'}")
    if not switch_nsz.available():
        raise RuntimeError("Missing Windows zstd or cryptography support")
