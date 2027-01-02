"""Run with the staged python.exe, outside the checkout's import path."""
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from urllib.request import Request, urlopen
import zipfile

ROOT = Path(__file__).resolve().parents[2]
PYTHON = Path(sys.executable).resolve()
RESOURCES = PYTHON.parent.parent
SERVER = RESOURCES / "app-src/desktop/backend/server.py"
NATIVE = PYTHON.parent / "Lib/site-packages/romm_sync_engine/bin/windows-x86_64"


def check_backend(root):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = dict(os.environ, ROMM_HOST="127.0.0.1", ROMM_PORT=str(port), LUDO_OWNER_PIPE="1",
               PYTHONHOME="invalid", PYTHONPATH=str(ROOT / "engine"),
               ROMM_7ZIP=str(PYTHON), LUDO_SIGIL_LIB=str(PYTHON))
    cmd = [PYTHON, "-B", SERVER]
    for name in ("sigil.dll", "7za.exe"):
        file = NATIVE / name
        hidden = file.rename(file.with_suffix(".missing"))
        try:
            bad = subprocess.run(cmd, env=env, cwd=root, input=b"", capture_output=True, timeout=20)
            assert bad.returncode and name.encode() in bad.stderr, bad.stderr
        finally:
            hidden.rename(file)
    print("Missing native dependencies fail before readiness", flush=True)

    with subprocess.Popen(cmd, cwd=root, env=env, stdin=subprocess.PIPE) as child:
        try:
            rpc = Request(f"http://127.0.0.1:{port}/api/get_profiles", data=b'{"args":[]}')
            deadline = time.monotonic() + 45
            while True:
                try:
                    with urlopen(rpc, timeout=5) as response:
                        assert json.load(response)["result"]["current"] == "default"
                    break
                except OSError:
                    if child.poll() is not None or time.monotonic() > deadline:
                        raise
                    time.sleep(.2)
        finally:
            child.stdin.close()
            try:
                child.wait(timeout=15)
            except subprocess.TimeoutExpired:
                child.kill()
                raise
        assert child.returncode == 0
    print("Embedded backend served an RPC and shut down cleanly", flush=True)


def check_archives(root):
    import py7zr
    from romm_sync_engine import sync_core

    assert Path(sync_core._find_7z()) == NATIVE / "7za.exe"
    payload = root / "Örnek 東京.bin"
    payload.write_bytes(os.urandom(32768))
    for suffix, archive in (("zip", zipfile.ZipFile), ("7z", py7zr.SevenZipFile)):
        path = root / f"İki disk.{suffix}"
        with archive(path, "w") as out:
            out.write(payload, payload.name)
        assert payload.name in sync_core._archive_member_names(path)
        progress = []
        dest = root / f"Çıktı {suffix}"
        assert sync_core._extract_archive(path, dest, progress.append)
        assert progress[0] == 0 and progress[-1] == 100
        assert (dest / payload.name).read_bytes() == payload.read_bytes()
        path.write_bytes(b"invalid")
        assert not sync_core._extract_archive(path, root / "corrupt")
    print("Unicode ZIP and 7z extraction and corrupt input passed", flush=True)


def check_saves(root):
    from romm_sync_engine import sigil_saves as saves, title_ids

    assert saves.available() and saves.layouts("n64")
    assert Path(title_ids._Sigil.get()._lib._name) == NATIVE / "sigil.dll"
    assert title_ids.bundled_commit() == (ROOT / "engine/romm_sync_engine/bin/SIGIL_COMMIT").read_text().strip()
    # Copy only tests. Their development sys.path setup must not import
    # anything from the checkout in place of the staged packages.
    tests = root / "tests"
    tests.mkdir()
    for name in ("test_xbox_saves", "test_wii_saves", "test_save_convert",
                 "test_sigil_saves", "test_switch_nsz"):
        shutil.copy2(ROOT / f"engine/tests/{name}.py", tests)
    for name in ("test_save_convert", "test_sigil_saves", "test_switch_nsz"):
        subprocess.run([PYTHON, "-B", tests / f"{name}.py"], cwd=root, check=True, timeout=60)

    sys.path.append(str(tests))
    import test_xbox_saves as xbox

    xbox.write_at_roundtrip(root)


def main():
    if sys.platform != "win32" or not sys.flags.isolated or sys.flags.optimize or not SERVER.is_file():
        raise SystemExit("Run with the staged Windows python.exe and assertions enabled")
    assert all(Path(p).resolve().is_relative_to(PYTHON.parent) for p in sys.path), sys.path
    with tempfile.TemporaryDirectory(prefix="Ludo İzmir 東京 ") as tmp:
        root = Path(tmp)
        os.environ["PATH"] = str(Path(os.environ["SystemRoot"]) / "System32")
        for key in ("HOME", "USERPROFILE", "LOCALAPPDATA", "APPDATA", "TEMP", "TMP",
                    "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME"):
            os.environ[key] = str(root)
        for key in ("LUDO_PROFILE", "ROMM_7ZIP", "LUDO_SIGIL_LIB"):
            os.environ.pop(key, None)
        assert shutil.which("python") is None and shutil.which("7z") is None
        check_backend(root)
        check_archives(root)
        check_saves(root)


if __name__ == "__main__":
    main()
