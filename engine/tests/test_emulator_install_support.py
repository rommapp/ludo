"""What Ludo says it can install, and the two facts the UI words its advice from.

`python3 engine/tests/test_emulator_install_support.py`.

On an ARM handheld with no flatpak the wizard told the user that playing needs
"RetroArch or RetroDECK" and then, after a dash, "flatpak is not available on
this system". RetroDECK does not exist for ARM, and the reason said nothing a
person could act on. The UI now builds its sentence from `flatpak` and
`retrodeck`, so both have to be right on every path out of the function — an
early return that drops them reads in the UI as "RetroDECK exists here".
"""
import sys
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from romm_sync_engine import sync_core  # noqa: E402
from romm_sync_engine.sync_core import RetroArchInterface  # noqa: E402

FAILURES = []


def check(name, got, want):
    ok = got == want
    if not ok:
        FAILURES.append(name)
    print(f"{'ok  ' if ok else 'FAIL'} {name}: got={got!r} want={want!r}")


def support(machine, flatpak, exe='', euid=1000, platform='linux'):
    ra = RetroArchInterface.__new__(RetroArchInterface)
    ra.retroarch_executable = exe
    which = lambda name: '/usr/bin/flatpak' if (flatpak and name == 'flatpak') else None
    with mock.patch('platform.machine', return_value=machine), \
         mock.patch.object(sync_core.shutil, 'which', which), \
         mock.patch.object(sync_core.sys, 'platform', platform), \
         mock.patch.object(sync_core.os, 'geteuid', lambda: euid, create=True):
        return ra.emulator_install_support()


def main():
    s = support('aarch64', flatpak=False)
    check('arm, no flatpak: cannot install', s['available'], False)
    check('arm, no flatpak: flatpak fact', s['flatpak'], False)
    check('arm, no flatpak: no RetroDECK here', s['retrodeck'], False)
    check('arm, no flatpak: reason names Flatpak', 'Flatpak' in s['reason'], True)
    # Ludo supports the flatpak builds only; a distro package is not advice.
    low = s['reason'].lower()
    check('arm, no flatpak: no distro package hint',
          any(w in low for w in ('pacman', 'apt', 'dnf', 'package manager')), False)

    s = support('aarch64', flatpak=True)
    check('arm, flatpak: can install', s['available'], True)
    check('arm, flatpak: still no RetroDECK', s['retrodeck'], False)
    check('arm, flatpak: flatpak fact', s['flatpak'], True)
    check('arm: installs RetroArch', (s['app_id'], s['name']), ('org.libretro.RetroArch', 'RetroArch'))

    s = support('x86_64', flatpak=True)
    check('x86, flatpak: can install', s['available'], True)
    check('x86, flatpak: RetroDECK exists', s['retrodeck'], True)
    check('x86: installs RetroDECK', (s['app_id'], s['name']), ('net.retrodeck.retrodeck', 'RetroDECK'))

    s = support('x86_64', flatpak=False)
    check('x86, no flatpak: cannot install', s['available'], False)
    check('x86, no flatpak: RetroDECK exists', s['retrodeck'], True)

    # Every refusal carries the facts, not just the no-flatpak one.
    for name, s in (
        ('already installed', support('aarch64', True, exe='/usr/bin/retroarch')),
        ('root', support('aarch64', True, euid=0)),
        ('not linux', support('AMD64', True, platform='win32')),
    ):
        check(f'{name}: refused', s['available'], False)
        check(f'{name}: carries flatpak', 'flatpak' in s, True)
        check(f'{name}: no RetroDECK', s['retrodeck'], False)
        check(f'{name}: names RetroArch', s['name'], 'RetroArch')

    print(f"\n{'FAILED: ' + ', '.join(FAILURES) if FAILURES else 'all passed'}")
    return 1 if FAILURES else 0


if __name__ == '__main__':
    sys.exit(main())
