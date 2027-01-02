"""The bundled 7zz is found for this machine and really unpacks a .7z.

Run with `python3 engine/tests/test_bundled_7zz.py`.

SteamOS and handheld distros ship no 7z and the Decky zip has no py7zr, so a
.7z disc game (PSX .cue + .bin) could not be unpacked and failed to launch.
The engine now carries 7zz per architecture; this checks the files are there,
that _find_7z prefers the one for this machine over PATH, that it restores a
dropped exec bit, and that the binary extracts an archive end to end.
"""

import os
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from romm_sync_engine import sync_core  # noqa: E402

BIN = Path(sync_core.__file__).resolve().parent / 'bin'
FAILS = []


def check(name, ok):
    print(('PASS ' if ok else 'FAIL ') + name)
    if not ok:
        FAILS.append(name)


def _machine():
    m = platform.machine().lower()
    return {'amd64': 'x86_64', 'arm64': 'aarch64'}.get(m, m)


def main():
    for arch in ('x86_64', 'aarch64'):
        f = BIN / arch / '7zz'
        check(f'{arch}/7zz is committed and executable',
              f.is_file() and os.access(f, os.X_OK))

    with mock.patch.object(sys, 'platform', 'win32'), \
            mock.patch.object(platform, 'machine', return_value='AMD64'), \
            mock.patch.dict(os.environ, {'ROMM_7ZIP': ''}), \
            mock.patch.object(shutil, 'which', return_value=None):
        check('Windows never runs the Linux x86_64 binary', sync_core._find_7z() is None)

    if not sys.platform.startswith('linux'):
        exe = sync_core._find_7z()
        if exe:
            exercise_cli(exe)
        return 1 if FAILS else 0
    here = BIN / _machine() / '7zz'
    if not here.is_file():
        print(f'SKIP no 7zz for {_machine()}')
        return 1 if FAILS else 0

    with mock.patch.dict(os.environ, {'ROMM_7ZIP': ''}), \
            mock.patch.object(shutil, 'which', return_value='/usr/bin/7z'):
        check('bundled 7zz wins over PATH', sync_core._find_7z() == str(here))

    # A copy without +x, standing in for a zip-unpacked plugin.
    with tempfile.TemporaryDirectory() as d:
        pkg = Path(d) / 'romm_sync_engine'
        (pkg / 'bin' / _machine()).mkdir(parents=True)
        copy = pkg / 'bin' / _machine() / '7zz'
        shutil.copy(here, copy)
        os.chmod(copy, 0o644)
        with mock.patch.object(sync_core, '__file__', str(pkg / 'sync_core.py')), \
                mock.patch.dict(os.environ, {'ROMM_7ZIP': ''}), \
                mock.patch.object(shutil, 'which', return_value=None):
            found = sync_core._find_7z()
        check('a 7zz without +x is found and made executable',
              found == str(copy) and os.access(copy, os.X_OK))

    exercise_cli(here)
    return 1 if FAILS else 0


def exercise_cli(here):
    # A disc-shaped .7z on a path that needs both spaces and Unicode.
    with tempfile.TemporaryDirectory(prefix='Ludo İzmir 東京 ') as d:
        src = Path(d) / 'src' / 'Game (Europe)'
        src.mkdir(parents=True)
        (src / 'Game (Europe).cue').write_text('FILE "Game (Europe).bin" BINARY\n')
        (src / 'Game (Europe).bin').write_bytes(os.urandom(4096))
        archive = Path(d) / 'Game (Europe).7z'
        subprocess.run([str(here), 'a', '-bd', str(archive), str(src)],
                       check=True, capture_output=True)
        with mock.patch.dict(os.environ, {'ROMM_7ZIP': str(here)}):
            names = sync_core._archive_member_names(archive)
            out = Path(d) / 'out'
            ok = sync_core._extract_archive(archive, out)
        check('lists the members', any(n.endswith('.cue') for n in names))
        check('extracts the .cue and .bin',
              ok and (out / 'Game (Europe)' / 'Game (Europe).bin').stat().st_size == 4096)


if __name__ == '__main__':
    sys.exit(main())
