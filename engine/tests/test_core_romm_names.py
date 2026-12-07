"""Platforms RomM names its own way still get their libretro core.

Run with `python3 engine/tests/test_core_romm_names.py`.

RomM calls Dreamcast "Dreamcast" (slug dc, folder dreamcast) and the map only
knew "Sega Dreamcast", so the game page offered no core at all although the
buildbot ships flycast. Same for 3DS, Wii and Wii U. Since beta.29 the
keyword map covers Dreamcast and Wii (rommapp/ludo#63), and its bare 'wii'
must not drag Dolphin onto the Wii U.
"""

import os
import sys
import tempfile
from pathlib import Path

os.environ['HOME'] = tempfile.mkdtemp()
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from romm_sync_engine.sync_core import RetroArchInterface  # noqa: E402

FAILURES = []


def check(name, got, want):
    ok = got == want
    print(f"{'ok  ' if ok else 'FAIL'} {name}: got={got!r} want={want!r}")
    if not ok:
        FAILURES.append(name)


def main():
    ra = RetroArchInterface()
    cands = ra._candidate_cores_for_platform
    check('Dreamcast', cands('Dreamcast', 'dreamcast'), ['flycast', 'redream'])
    check('Dreamcast by slug', cands('Dreamcast', 'dc'), ['flycast', 'redream'])
    check('3DS', cands('Nintendo 3DS', 'n3ds'), ['citra'])
    check('Wii', cands('Nintendo Wii', 'wii'), ['dolphin'])
    check('Wii U', cands('Wii U', 'wiiu'), ['cemu'])
    check('Nintendo Wii U', cands('Nintendo Wii U', 'wiiu'), ['cemu'])
    # Not offered until BIOS and saves are handled (launch-only otherwise).
    check('Xbox not offered yet', cands('Xbox', 'xbox'), [])
    check('Xbox 360 not offered', cands('Xbox 360', 'xbox360'), [])
    check('GameCube unchanged', cands('Nintendo GameCube', 'ngc'), ['dolphin'])
    check('DS unchanged', cands('Nintendo DS', 'nds'), ['desmume', 'melonds', 'melondsds'])

    print()
    print(f"{len(FAILURES)} failure(s)" if FAILURES else "all checks passed")
    return 1 if FAILURES else 0


if __name__ == '__main__':
    sys.exit(main())
