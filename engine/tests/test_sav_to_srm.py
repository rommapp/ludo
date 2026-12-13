"""A ".sav" from RomM lands as the ".srm" a RetroArch core reads (#155).

Run with `python3 engine/tests/test_sav_to_srm.py`.

Cartridge dumpers and standalone emulators call a raw battery save ".sav".
Kept under that name mGBA never saw it, started a new game in a ".srm", and the
pre-launch reconcile then deleted whichever of the two was older -- which could
be the player's progress.

Asserted: downloads are renamed on consoles whose cores read only .srm, and
nowhere else; a .sav an older Ludo left behind is taken over; an empty .srm
never beats it; and neither file's contents are ever lost.
"""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from romm_sync_engine import sync_core  # noqa: E402
from romm_sync_engine.sync_core import AutoSyncManager  # noqa: E402

FAILURES = []
REAL, NEW_GAME, BLANK = b'progress' * 1024, b'new game' * 1024, b'\xff' * 8192


def check(label, got, want):
    ok = got == want
    print(f"{'ok  ' if ok else 'FAIL'} {label}: got={got!r} want={want!r}")
    if not ok:
        FAILURES.append(label)


class _Retro:
    emulator_directory_map = {}

    def __init__(self, saves):
        self.save_dirs = {'saves': str(saves)}

    def ensure_content_save_sorting(self):
        pass

    def get_save_subdir_mode(self, kind='saves'):
        return 'flat'

    def convert_to_retroarch_filename(self, name, kind, target_dir, slot=None):
        return sync_core.RetroArchInterface.convert_to_retroarch_filename(
            self, name, kind, target_dir, slot)


def manager(saves, game):
    m = AutoSyncManager.__new__(AutoSyncManager)
    m.get_games = lambda: [game]
    m.retroarch = _Retro(saves)
    m._launch_stems = {}
    m.log = lambda *a, **k: None
    return m


def main():
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)

        def named(slug, rom, server='Dump [2026-12-11_13-23-36].sav', slot=None):
            path = tmp / 'roms' / slug / rom
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b'rom')
            game = {'rom_id': 1, 'platform_slug': slug, 'local_path': str(path)}
            return manager(tmp, game)._local_save_name(1, server, slot)

        for slug, rom in (('gba', 'Game.gba'), ('gb', 'Game.gb'), ('gbc', 'Game.gbc'),
                          ('nes', 'Game.nes'), ('famicom', 'Game.nes'),
                          ('snes', 'Game.sfc'), ('sfam', 'Game.sfc'),
                          ('genesis', 'Game.md'), ('sega32', 'Game.32x'),
                          ('sms', 'Game.sms'), ('gamegear', 'Game.gg'),
                          ('virtualboy', 'Game.vb')):
            check(f'{slug}: .sav downloads as .srm', named(slug, rom), 'Game.srm')
        check('gba: autosave slot too', named('gba', 'Game.gba', 'autosave.sav', 'autosave'),
              'Game.srm')
        check('gba: .srm unchanged', named('gba', 'Game.gba', 'Game.srm'), 'Game.srm')
        check('nds: melonDS reads .sav', named('nds', 'Game.nds'), 'Game.sav')
        check('fds: Nestopia reads .sav', named('fds', 'Game.fds'), 'Game.sav')
        check('an FDS disk filed under NES', named('nes', 'Disk.fds'), 'Disk.sav')

        def reconcile(label, files, slug='gba', rom='Game.gba'):
            """files: {name: (bytes, mtime)} -> what is left: ({name: bytes}, [set aside])."""
            saves = tmp / 'saves' / label
            saves.mkdir(parents=True)
            for name, (data, mtime) in files.items():
                p = saves / name
                p.parent.mkdir(exist_ok=True)
                p.write_bytes(data)
                os.utime(p, (mtime, mtime))
            game = {'rom_id': 1, 'platform_slug': slug, 'local_path': str(tmp / rom)}
            manager(saves, game).reconcile_game_saves(game)
            left = {p.name: p.read_bytes() for p in saves.rglob('*') if p.is_file()}
            return ({k: v for k, v in left.items() if '.local-' not in k},
                    [v for k, v in left.items() if '.local-' in k])

        check('a leftover .sav becomes the .srm',
              reconcile('a', {'Game.sav': (REAL, 100)}) == ({'Game.srm': REAL}, []), True)
        check('a newer .sav replaces the .srm, which is kept aside',
              reconcile('b', {'Game.sav': (REAL, 200), 'Game.srm': (NEW_GAME, 100)})
              == ({'Game.srm': REAL}, [NEW_GAME]), True)
        check('a newer .srm stays, and the .sav is kept aside',
              reconcile('c', {'Game.sav': (REAL, 100), 'Game.srm': (NEW_GAME, 200)})
              == ({'Game.srm': NEW_GAME}, [REAL]), True)
        check('an empty .srm never beats the .sav',
              reconcile('d', {'Game.sav': (REAL, 100), 'Game.srm': (BLANK, 200)})
              == ({'Game.srm': REAL}, []), True)
        check('identical copies leave one file and no clutter',
              reconcile('e', {'Game.sav': (REAL, 100), 'Game.srm': (REAL, 200)})
              == ({'Game.srm': REAL}, []), True)
        check('a .sav in another folder is taken over as well',
              reconcile('f', {'mGBA/Game.sav': (REAL, 100)}) == ({'Game.srm': REAL}, []), True)
        check('a DS .sav is left alone',
              reconcile('g', {'Game.sav': (REAL, 100)}, 'nds', 'Game.nds')
              == ({'Game.sav': REAL}, []), True)

    print()
    if FAILURES:
        print(f"{len(FAILURES)} FAILED: {', '.join(FAILURES)}")
        return 1
    print("all .sav checks passed")
    return 0


if __name__ == '__main__':
    sys.exit(main())
