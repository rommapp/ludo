"""Stage the Windows x64 backend under an empty Electron resources directory."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import struct
import subprocess
import sys
import tempfile
import urllib.request
import zipfile

DESKTOP = Path(__file__).resolve().parents[1]
ROOT = DESKTOP.parent
LOCK = DESKTOP / "tools/windows-requirements.txt"
PIN = ROOT / "engine/romm_sync_engine/bin/SIGIL_COMMIT"
PYTHON = "3.14.11"
PYTHON_URL = f"https://www.python.org/ftp/python/{PYTHON}/python-{PYTHON}-embed-amd64.zip"
PYTHON_SHA256 = "52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964"
SEVEN_URL = "https://github.com/ip7z/7zip/releases/download/26.06/7z2606-extra.7z"
SEVEN_SHA256 = "396c180f12d2247c24b0b1fcd482c6fc2a2700f61211ffede1061dd971f5e104"


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def download(url, digest, scratch):
    path = scratch / url.rsplit("/", 1)[1]
    with urllib.request.urlopen(url, timeout=120) as response, path.open("xb") as out:
        shutil.copyfileobj(response, out)
    if sha256(path) != digest:
        raise ValueError(f"SHA-256 mismatch for {path.name}")
    return path


def check_machine(path):
    with path.open("rb") as f:
        if f.read(2) == b"MZ":
            f.seek(0x3c)
            f.seek(struct.unpack("<I", f.read(4))[0])
            if f.read(6) == b"PE\0\0\x64\x86":
                return
    raise ValueError(f"Expected a Windows x64 binary: {path}")


def git(directory, *args):
    return subprocess.check_output(["git", "-C", directory, *args], encoding="utf-8").strip()


def build_sigil(source, build, native, notices):
    revision = PIN.read_text().strip()
    if git(source, "rev-parse", "HEAD") != revision:
        raise ValueError(f"Check out argosy-sigil at {revision}")
    # A leading space means a submodule matches the recorded gitlink.
    if (git(source, "status", "--porcelain") or
            any(line.startswith(("-", "+", "U")) for line in
                git(source, "submodule", "status", "--recursive").splitlines())):
        raise ValueError("Use a clean Sigil checkout with all pinned submodules")
    if (source / "include/sigil.h").read_text("utf-8") != (ROOT / "engine/tests/sigil.h").read_text("utf-8"):
        raise ValueError("Sigil header differs from the engine ABI fixture")

    subprocess.run(["cmake", "-S", source, "-B", build, "-A", "x64",
                    "-DCMAKE_MSVC_RUNTIME_LIBRARY=MultiThreaded", "-DSIGIL_BUILD_SHARED=ON",
                    "-DSIGIL_BUILD_CLI=OFF", "-DSIGIL_BUILD_TESTS=OFF"], check=True)
    subprocess.run(["cmake", "--build", build, "--config", "Release",
                    "--target", "sigil", "--parallel"], check=True)
    shutil.copy2(build / "Release/sigil.dll", native)
    shutil.copy2(PIN, native.parent)
    licenses = [source / "LICENSE", *(source / "licenses").glob("*")]
    licenses.extend(p for p in (source / "third_party").rglob("*")
                    if p.is_file() and p.name.lower().startswith(("license", "copying", "unlicense")))
    for path in licenses:
        shutil.copy2(path, notices / ("sigil-" + "-".join(path.relative_to(source).parts)))
    return revision


def stage_sources(resources, site):
    # Only tracked modules and assets. Never copy a developer's _token.py,
    # build products or the Linux binaries included in the engine wheel.
    for project, package in (("engine", "romm_sync_engine"), ("app", "ludo_app")):
        root = ROOT / project
        files = git(root, "ls-files", "-z", package).split("\0")
        for name in files:
            if not name or not (name.endswith(".py") or name.startswith("ludo_app/assets/")):
                continue
            target = site / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(root / name, target)
    app = resources / "app-src/desktop"
    (app / "backend").mkdir(parents=True)
    for name in ("server.py", "windows_lifetime.py", "windows_runtime.py"):
        shutil.copy2(DESKTOP / "backend" / name, app / "backend")
    shutil.copy2(DESKTOP / "package.json", app)


def stage(resources, scratch, source, seven):
    python = resources / "python"
    archive = download(PYTHON_URL, PYTHON_SHA256, scratch)
    with zipfile.ZipFile(archive) as z:
        z.extractall(python)
    # No import site: ignore registry, user site, cwd and PYTHONPATH.
    (python / "python314._pth").write_text("python314.zip\n.\nLib/site-packages\n", encoding="ascii")
    site = python / "Lib/site-packages"
    subprocess.run([sys.executable, "-m", "pip", "--isolated", "install",
                    "--disable-pip-version-check", "--only-binary=:all:", "--require-hashes",
                    "--no-compile", "--target", site, "-r", LOCK], check=True)
    # pip's command launchers point back at the build interpreter.
    for scripts in ("Scripts", "bin"):
        if (site / scripts).is_dir():
            (site / scripts).rename(scratch / scripts)
    stage_sources(resources, site)
    notices = resources / "notices"
    notices.mkdir()
    shutil.copy2(ROOT / "LICENSE", notices / "Ludo-LICENSE")
    shutil.copy2(LOCK, notices)
    native = site / "romm_sync_engine/bin/windows-x86_64"
    native.mkdir(parents=True)
    revision = build_sigil(source, scratch / "build", native, notices)
    extra = download(SEVEN_URL, SEVEN_SHA256, scratch)
    subprocess.run([seven, "x", str(extra), "x64/7za.exe", "License.txt",
                    f"-o{scratch / 'extra'}"], check=True)
    shutil.copy2(scratch / "extra/x64/7za.exe", native)
    shutil.copy2(scratch / "extra/License.txt", notices / "7-Zip-LICENSE.txt")
    for file in python.rglob("*"):
        if file.is_file() and file.suffix.lower() in (".exe", ".dll", ".pyd"):
            check_machine(file)
    manifest = {
        "python": PYTHON, "python_sha256": PYTHON_SHA256,
        "seven_zip": SEVEN_URL, "seven_zip_sha256": SEVEN_SHA256,
        "sigil_commit": revision, "requirements_sha256": sha256(LOCK),
        "files": {name: sha256(native / name) for name in ("sigil.dll", "7za.exe")},
    }
    (native / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sigil", type=Path, required=True, help="pinned argosy-sigil checkout")
    parser.add_argument("--output", type=Path, default=DESKTOP / "runtime/windows-x64")
    args = parser.parse_args()
    if sys.platform != "win32" or platform.machine().lower() not in ("amd64", "x86_64") or (
            sys.version_info[:2] != (3, 14) or struct.calcsize("P") != 8):
        parser.error("Build with Windows x64 CPython 3.14")
    seven = shutil.which("7z") or str(Path(os.environ["ProgramFiles"]) / "7-Zip/7z.exe")
    if not Path(seven).is_file():
        parser.error("Install 7-Zip on the build machine")
    output = args.output.resolve()
    if output.exists():
        parser.error(f"Choose a new output directory: {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        scratch = Path(tmp)
        stage(scratch / "resources", scratch, args.sigil.resolve(), seven)
        (scratch / "resources").rename(output)
    print("Staged Windows x64 backend")


if __name__ == "__main__":
    main()
