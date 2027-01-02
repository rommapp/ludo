"""A folder save is where the core reads it on the very first Play.

Run with `python3 engine/tests/test_first_launch_save_folder.py`.

Launching makes RetroArch sort saves by content, which hands each core another
directory. That used to happen after the save was restored: a Wii save went to
saves/dolphin-emu/User, Dolphin then read saves/wii/User, and the game started
without its save. The PSP and 3DS cores had a second way to miss: with a save
folder already there for some other game, a new game's save was restored into
that one, which the core never opens for it.
"""
import os
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from romm_sync_engine import folder_saves, sigil_saves, sync_core  # noqa: E402
import test_wii_saves as wii  # noqa: E402

FAILURES = []
ID = folder_saves.N3DS_ID
WII = f'User/Wii/title/00010000/{wii.TITLE}/data/save.bin'
GCI = b'GALE01' + b'\xff\0' + b'SuperSmash'.ljust(32, b'\0') + b'\xff' * 24
PSP = 'PSP/SAVEDATA/ULES00995DATA/DATA.BIN'
CARD = f'sdmc/Nintendo 3DS/{ID}/{ID}'
N3DS = f'{CARD}/title/00040000/00033500/data/00000001/save.bin'
CASES = {
    # platform: (save id, folder under core sorting, path below it, bytes)
    'wii': (None, 'dolphin-emu', WII, b'progress'),
    'ngc': ('GALE', 'dolphin-emu', 'User/GC/USA/Card A/01-GALE-SuperSmash.gci', GCI),
    'psp': ('ULES00995', 'PPSSPP', PSP, b'progress'),
    '3ds': ('0004000000033500', 'Citra', f'Citra/{N3DS}', b'progress'),
}


def check(label, got, want):
    ok = got == want
    print(f"{'ok  ' if ok else 'FAIL'} {label}" + ('' if ok else f": got={got!r} want={want!r}"))
    if not ok:
        FAILURES.append(label)


def device(tmp, slug, save_id, folder=None, roms_dir=None):
    """A manager with one downloaded game, RetroArch still sorting by core."""
    roms = tmp / 'roms' / (roms_dir or sync_core.platform_folder_name(slug))
    disc = wii.wii_disc((roms / folder if folder else roms) / 'Game (USA).iso')
    m = wii.manager(tmp / 'saves', disc)
    (tmp / 'saves').mkdir(parents=True, exist_ok=True)
    game = {'rom_id': 7, 'platform_slug': slug, 'is_downloaded': True, 'name': 'Game',
            'local_path': str(disc), 'file_name': disc.name,
            'romm_data': {'save_target': save_id}}
    m.get_games = lambda: [game]
    m.settings = type('S', (), {'get': lambda self, *a: str(tmp / 'roms')})()
    m._core_for_game = lambda g: 'citra' if slug == '3ds' else None
    m._psp_standalone_savedata_dirs = lambda: []
    return m, game


def files(saves):
    return {str(p.relative_to(saves)): p.read_bytes()
            for p in Path(saves).rglob('*') if p.is_file()}


def main():
    if not sigil_saves.available():
        print("SKIP: sigil library not loaded")
        return 0
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        sync_core.cache_dir = lambda: tmp / 'cache'
        for slug, (save_id, core_dir, rel, data) in CASES.items():
            own = sync_core.platform_folder_name(slug)
            for old, where in ((core_dir, 'per core'), ('', 'flat')):
                m, game = device(tmp / f'{slug}-{old or "flat"}', slug, save_id)
                saves = Path(m.retroarch.save_dirs['saves'])
                wii.write(saves / old / rel, data)
                m.settle_folder_save(game)
                check(f'{slug}: a save kept {where} is where the launch will read it',
                      files(saves), {f'{own}/{rel}': data})
                m.settle_folder_save(game)
                check(f'{slug}: and stays there on the next one',
                      files(saves), {f'{own}/{rel}': data})

            # Nothing is ever replaced, however new the other one looks.
            m, game = device(tmp / f'{slug}-both', slug, save_id)
            saves = Path(m.retroarch.save_dirs['saves'])
            here = data[:-1] + b'!'
            wii.write(saves / own / rel, here)
            os.utime(saves / own / rel, (1, 1))
            wii.write(saves / core_dir / rel, data)
            m.settle_folder_save(game)
            check(f'{slug}: a save the core has already is left alone',
                  files(saves), {f'{own}/{rel}': here, f'{core_dir}/{rel}': data})

            # An older download, in the folder named after RomM's slug: that is
            # the name RetroArch goes by. A save already put elsewhere follows.
            m, game = device(tmp / f'{slug}-older', slug, save_id, roms_dir='older')
            saves = Path(m.retroarch.save_dirs['saves'])
            wii.write(saves / own / rel, data)
            m.settle_folder_save(game)
            check(f'{slug}: the folder the game lies in decides',
                  files(saves), {f'older/{rel}': data})
            check(f'{slug}: for a plain save or a state too', m._flat_content_dir(game), 'older')

            m, game = device(tmp / f'{slug}-running', slug, save_id)
            saves = Path(m.retroarch.save_dirs['saves'])
            wii.write(saves / core_dir / rel, data)
            m.is_retroarch_running = lambda: True
            m.settle_folder_save(game)
            check(f'{slug}: nothing moves while RetroArch runs',
                  files(saves), {f'{core_dir}/{rel}': data})

        # The two orders a first Play can meet: nothing here, the save on RomM.
        m, game = device(tmp / 'restore', 'wii', None)
        saves = Path(m.retroarch.save_dirs['saves'])
        m.settle_folder_save(game)
        wii.run_download(m, 7, wii.unit_zip(tmp / 'wii.zip', {'save.bin': b'server'}))
        check('wii: a first Play restores where Dolphin will read',
              files(saves), {f'wii/{WII}': b'server'})

        # An extracted game has a folder of its own; another game's is not it.
        for slug, other, path in (
                ('psp', 'PSP/SAVEDATA/ULUS10000DATA/DATA.BIN', PSP),
                ('3ds', f'Citra/{CARD}/title/00040000/00099900/data/00000001/x', f'Citra/{N3DS}')):
            save_id = CASES[slug][0]
            m, game = device(tmp / f'{slug}-folder', slug, save_id, folder='Game (USA)')
            saves = Path(m.retroarch.save_dirs['saves'])
            m.retroarch.mode = 'content'
            wii.write(saves / 'Another Game' / other, b'x')
            zipped = tmp / f'{slug}.zip'
            with zipfile.ZipFile(zipped, 'w') as z:
                if slug == 'psp':
                    z.writestr('ULES00995DATA/DATA.BIN', b'server')
                else:
                    z.writestr('data/00000001/save.bin', b'server')
            wii.run_download(m, 7, zipped)
            check(f'{slug}: a save is not restored into another game\'s folder',
                  files(saves), {f'Another Game/{other}': b'x', f'Game (USA)/{path}': b'server'})

        # RetroDECK's own settings for PPSSPP turn the sorting by content off.
        m, game = device(tmp / 'psp-own', 'psp', CASES['psp'][0], folder='Game (USA)')
        saves = Path(m.retroarch.save_dirs['saves'])
        m.retroarch.mode = 'content'
        cfg = tmp / 'psp-own' / 'var/app/x/config/retroarch'
        wii.write(cfg / 'config/PPSSPP/PPSSPP.cfg', b'sort_savefiles_by_content_enable = "false"')

        class Ra:
            find_retroarch_config_dir = staticmethod(lambda: cfg)
            _retroarch_cfg_value = staticmethod(lambda key: '/var/config/retroarch/config')
            _host_path = staticmethod(lambda p: p)
            _seen_from_here = sync_core.RetroArchInterface._seen_from_here
            _core_config_dir = sync_core.RetroArchInterface._core_config_dir
            core_save_sorting = sync_core.RetroArchInterface.core_save_sorting
        check("a core without settings of its own sorts as the others",
              [Ra().core_save_sorting('Citra', k) for k in ('core', 'content', 'flat')],
              ['core', 'content', 'flat'])
        check("PPSSPP's own settings count", Ra().core_save_sorting('PPSSPP', 'content'), 'flat')
        m.retroarch.core_save_sorting = Ra().core_save_sorting
        wii.write(saves / 'Game (USA)' / PSP, b'progress')
        m.settle_folder_save(game)
        check("psp: a save put in the game's folder comes back to where PPSSPP reads",
              files(saves), {PSP: b'progress'})

        # A card outside the cores' folders is a standalone emulator's.
        m, game = device(tmp / 'standalone', '3ds', CASES['3ds'][0])
        saves = Path(m.retroarch.save_dirs['saves'])
        wii.write(saves / 'n3ds/azahar' / N3DS, b'standalone')
        m.settle_folder_save(game)
        check('3ds: a standalone emulator\'s save is not moved',
              files(saves), {f'n3ds/azahar/{N3DS}': b'standalone'})

    print()
    if FAILURES:
        print(f"{len(FAILURES)} failed: " + ', '.join(FAILURES))
        return 1
    print("all good")
    return 0


if __name__ == '__main__':
    sys.exit(main())
