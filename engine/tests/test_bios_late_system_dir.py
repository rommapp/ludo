"""A RetroArch installed after the plugin started still gets its BIOS.

Run with `python3 engine/tests/test_bios_late_system_dir.py`.

On a fresh machine Decky loads Ludo before Ludo installs RetroArch, so the
system directory does not exist when BiosManager is built. It must be looked
up again when a BIOS scan or download runs, not stay None until Decky restarts.
"""

import os
import sys
import tempfile
from pathlib import Path

home = tempfile.mkdtemp()
os.environ['HOME'] = home
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import romm_sync_engine.bios_manager as bm  # noqa: E402

FAILURES = []


def check(name, got, want):
    ok = got == want
    print(f"{'ok  ' if ok else 'FAIL'} {name}: got={got!r} want={want!r}")
    if not ok:
        FAILURES.append(name)


class _RetroArch:
    pass


def main():
    manager = bm.BiosManager(_RetroArch(), log_callback=lambda *_: None)
    check("no RetroArch yet: no system dir", manager.system_dir, None)

    system = Path(home) / '.var/app/org.libretro.RetroArch/config/retroarch/system'
    (system / 'pcsx2' / 'bios').mkdir(parents=True)
    (system / 'pcsx2' / 'bios' / 'ps2-0230e-20080220.bin').write_bytes(b'bios')

    manager.scan_installed_bios()
    check("RetroArch installed later: system dir found", manager.system_dir, system)
    check("its BIOS is seen", 'ps2-0230e-20080220.bin' in manager.installed_bios, True)

    print()
    print(f"{len(FAILURES)} failure(s)" if FAILURES else "all checks passed")
    return 1 if FAILURES else 0


if __name__ == '__main__':
    sys.exit(main())
