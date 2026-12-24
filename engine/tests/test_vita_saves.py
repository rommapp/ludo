"""PS Vita games: what starts them, and their saves as Argosy's unit.

Run with `python3 engine/tests/test_vita_saves.py`.
"""
import os
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from romm_sync_engine import bios_manager, sigil_saves, sync_core, vita_games  # noqa: E402
import test_ps3_saves as ps3  # noqa: E402
import test_wii_saves as wii  # noqa: E402

check, write, FAILURES = wii.check, wii.write, wii.FAILURES
GAME = 'PCSG00163'


def package(path, title=GAME):
    """An installed title in a .zip, as the core and Sigil read it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr(f'{title}/eboot.bin', b'x' * 999)
        z.writestr(f'{title}/sce_sys/param.sfo',
                   ps3.param_sfo(TITLE_ID=title, TITLE='x', CATEGORY='gd'))


def dump(root, title=GAME):
    write(root / 'eboot.bin', b'x' * 999)
    write(root / 'sce_sys' / 'param.sfo',
          ps3.param_sfo(TITLE_ID=title, TITLE='x', CATEGORY='gd'))


def manager(tmp, game, slug='psvita', mode='core', saves='saves'):
    m = wii.manager(tmp / saves, game)
    entry = {'rom_id': 7, 'platform_slug': slug, 'is_downloaded': True,
             'local_path': str(game)}
    m.get_games = lambda: [entry]
    m._game_for_rom = lambda rom_id: entry
    m.retroarch.emulator_directory_map = {'vita3k': 'Vita3K'}
    m.retroarch.get_save_subdir_mode = lambda kind: mode
    m.retroarch.ensure_content_save_sorting = lambda: None
    return m


def savedata(parent):
    return Path(parent) / 'vita3k/ux0/user/00/savedata'


def resolve(tmp):
    def made(name, **files):
        root = tmp / 'roms' / name
        for f, size in files.items():
            write(root / f, b'x' * size)
        got = vita_games.resolve_rom(root)
        return got.relative_to(root).as_posix() if got else None
    check('an unpacked game', made('a', **{
        'PCSG00163/eboot.bin': 1, 'PCSG00163/sce_sys/param.sfo': 1,
        'PCSG00163/data/big.zip': 99}), 'PCSG00163/eboot.bin')
    check('a package beside its update', made('b', **{
        'G.vpk': 5, 'update/U.pkg': 50, 'dlc/D.pkg': 60}), 'G.vpk')
    check('an unpacked update is not the game', made('c', **{
        'G.zip': 5, 'patch/PCSG00163/eboot.bin': 50}), 'G.zip')
    check('nothing to start', made('d', **{'readme.txt': 1}), None)

    zipped = vita_games.stays_zipped
    check('a .zip of the game stays', zipped('G.zip', ['A/eboot.bin', 'A/x.pkg']), True)
    check('a .zip around a package does not', zipped('G.zip', ['G.vpk']), False)
    check('nor does any .7z', zipped('G.7z', ['A/eboot.bin']), False)
    stays = sync_core.archive_launches_as_is
    check('the engine asks the same', [stays('vita', ['A/eboot.bin'], 'G.zip'),
                                       stays('psvita', ['A/eboot.bin'], 'G.7z')], [True, False])


def firmware(tmp):
    """Firmware over the BIOS size limit is still seen, or it downloads forever."""
    system = tmp / 'bios'
    b = bios_manager.BiosManager(None, None, log_callback=lambda *a: None)
    b.system_dir = system
    write(system / 'vita3k' / 'PSVUPDAT.PUP', b'')
    os.truncate(system / 'vita3k' / 'PSVUPDAT.PUP', 133 << 20)
    write(system / 'game.iso', b'')
    os.truncate(system / 'game.iso', 133 << 20)
    b.scan_installed_bios()
    check('the firmware is seen, other big files are not',
          sorted(k for k in b.installed_bios if '/' not in k), ['PSVUPDAT.PUP'])
    check('it belongs in vita3k', bios_manager.BIOS_SUBDIR_BY_PLATFORM[
        b.normalize_platform_name('PlayStation Vita')], 'vita3k')


def main():
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        resolve(tmp)
        firmware(tmp)
        if not sigil_saves.available():
            print("SKIP: sigil library not loaded")
            return 1 if FAILURES else 0
        sync_core.cache_dir = lambda: tmp / 'cache'
        game = tmp / 'roms' / 'psvita' / 'G.zip'
        package(game)
        core = savedata(tmp / 'saves' / 'Vita3K')

        check('no save, nothing to upload', manager(tmp, game)._folder_inventory_entries(), [])
        write(core / GAME / 'SYS.bin', b'one')
        write(core / 'PCSB00001' / 'SYS.bin', b'other game')
        for slug in ('psvita', 'vita'):
            rows = manager(tmp, game, slug)._folder_inventory_entries()
            check(f'one autosave.zip for the game ({slug})',
                  [(r['rom_id'], r['slot'], r['_upload_name'], r['emulator']) for r in rows],
                  [(7, 'autosave', 'autosave.zip', 'vita3k')])
        check('its folder at the root, no other game',
              zipfile.ZipFile(rows[0]['_path']).namelist(), [f'{GAME}/SYS.bin'])
        m = manager(tmp, game)
        m.is_retroarch_running = lambda: True
        check('nothing is read while it plays', m._folder_inventory_entries(), [])

        server = tmp / 'server.zip'
        with zipfile.ZipFile(server, 'w') as z:
            z.writestr(f'{GAME}/SYS.bin', b'newer')
        check('restored', wii.run_download(manager(tmp, game), 7, server).get('downloaded'), 1)
        check("the core has the server's save", (core / GAME / 'SYS.bin').read_bytes(), b'newer')
        check('another game is untouched', (core / 'PCSB00001/SYS.bin').read_bytes(), b'other game')
        check('the replaced save is kept',
              len(list((tmp / 'cache/save_backups/psvita').rglob('*.zip'))), 1)
        check('what came down reads back as the same save',
              [r['content_hash'] for r in manager(tmp, game)._folder_inventory_entries()],
              [sync_core.RomMClient.compute_content_hash(server)])

        # ── sorted by content, as Ludo's launch sets it ──
        m = manager(tmp, game, mode='content')
        m.settle_folder_save({'rom_id': 7, 'platform_slug': 'psvita'})
        flat = savedata(tmp / 'saves' / 'psvita') / GAME
        check('a launch moves the save where the core will look',
              ((flat / 'SYS.bin').is_file(), (core / GAME).exists()), (True, False))
        folder = tmp / 'roms' / 'psvita' / 'My Game'
        dump(folder / GAME)
        m = manager(tmp, folder, mode='content', saves='saves2')
        check('restored for an unpacked game',
              wii.run_download(m, 7, server).get('downloaded'), 1)
        check("below its program's own folder",
              (savedata(tmp / 'saves2' / GAME) / GAME / 'SYS.bin').read_bytes(), b'newer')
    print(f"\nFAILED: {', '.join(FAILURES)}" if FAILURES else '\nall passed')
    return 1 if FAILURES else 0


if __name__ == '__main__':
    sys.exit(main())
