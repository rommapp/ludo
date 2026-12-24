"""EmuDeck keeps Wii U games in wiiu/roms, and looks only there (#161).

Run with `python3 engine/tests/test_wiiu_roms_folder.py`.
"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from romm_sync_engine.sync_core import (  # noqa: E402
    existing_rom_path, platform_download_dir, platform_folder_candidates)

FAILURES = []


def check(label, got, want):
    ok = got == want
    print(f"{'ok  ' if ok else 'FAIL'} {label}" + ('' if ok else f": got={got!r} want={want!r}"))
    if not ok:
        FAILURES.append(label)


with tempfile.TemporaryDirectory() as tmp:
    roms = Path(tmp)
    (roms / 'wiiu').mkdir()
    check('no inner folder: as before', platform_download_dir(roms, 'wiiu'), roms / 'wiiu')
    old = roms / 'wiiu' / 'Old.wua'
    old.write_bytes(b'x' * 4096)

    inner = roms / 'wiiu' / 'roms'
    inner.mkdir()
    check('EmuDeck: new games go in the inner folder',
          platform_download_dir(roms, 'wiiu'), inner)
    check('a game from before is found where it is',
          existing_rom_path(roms, 'wiiu', 'Old.wua'), old)
    new = inner / 'New.wua'
    new.write_bytes(b'x' * 4096)
    check('and a new one in there', existing_rom_path(roms, 'wiiu', 'New.wua'), new)
    check('one that is in neither', existing_rom_path(roms, 'wiiu', 'None.wua'), None)

    (roms / 'gba' / 'roms').mkdir(parents=True)
    check('only for Wii U', platform_download_dir(roms, 'gba'), roms / 'gba')
    check('without a ROM folder, just the names', platform_folder_candidates('wiiu'), ['wiiu'])

if FAILURES:
    print(f"\n{len(FAILURES)} failure(s): {FAILURES}")
    sys.exit(1)
print("\nall passed")
