"""PS3 saves sync as Argosy's unit: the game's savedata folders, in one zip.

Run with `python3 engine/tests/test_ps3_saves.py`.
"""
import shutil
import struct
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from romm_sync_engine import ps3_games, sigil_saves, sync_core, unit_channels  # noqa: E402
import test_wii_saves as wii  # noqa: E402

check, write, FAILURES = wii.check, wii.write, wii.FAILURES
GAME = 'BLUS31426'


def param_sfo(**values):
    keys = data = index = b''
    for key, value in sorted(values.items()):
        raw = value.encode() + b'\0'
        room = (len(raw) + 3) & ~3
        index += struct.pack('<HHIII', len(keys), 0x0204, len(raw), room, len(data))
        keys += key.encode() + b'\0'
        data += raw.ljust(room, b'\0')
    keys = keys.ljust((len(keys) + 3) & ~3, b'\0')
    start = 20 + len(index)
    return (struct.pack('<4sIIII', b'\0PSF', 0x101, start, start + len(keys), len(values))
            + index + keys + data)


def manager(tmp, game, system, cores=('rpcs3',), drive=(None, False)):
    m = wii.manager(tmp / 'saves', game)
    m.get_games = lambda: [{'rom_id': 7, 'platform_slug': 'ps3', 'is_downloaded': True,
                            'local_path': str(game)}]
    m.retroarch.bios_manager = type('B', (), {'system_dir': system})()
    m.retroarch.get_available_cores = lambda: {c: c for c in cores}
    m.retroarch.rpcs3_drive = lambda: drive
    return m


def savedata(base):
    return Path(base) / 'dev_hdd0/home/00000001/savedata'


def resolve(tmp):
    def made(name, *files):
        root = tmp / 'roms' / name
        for i, f in enumerate(files):
            write(root / f, b'x' * (i + 1))
        got, whole = ps3_games.resolve_rom(root), ps3_games.game_root(root)
        rel = [str(p.relative_to(root)) if p else None for p in (got, whole)]
        return tuple(rel)
    check('an unpacked image', made('iso', "Vimm's Lair.txt", 'G.dec.iso'),
          ('G.dec.iso', 'G.dec.iso'))
    check('a disc dump', made('dump', 'PS3_DISC.SFB', 'PS3_GAME/PARAM.SFO',
                              'PS3_GAME/USRDIR/EBOOT.BIN', 'PS3_GAME/USRDIR/big.iso'),
          ('PS3_DISC.SFB', '.'))
    check('a dump one folder down, without the marker',
          made('nested', 'BLUS/PS3_GAME/PARAM.SFO', 'BLUS/PS3_GAME/USRDIR/EBOOT.BIN'),
          ('BLUS/PS3_GAME/PARAM.SFO', 'BLUS'))
    check('an installed title', made('hdd', 'PARAM.SFO', 'USRDIR/EBOOT.BIN'),
          ('PARAM.SFO', '.'))
    check('only its program', made('eboot', 'PS3_GAME/USRDIR/EBOOT.BIN'),
          ('PS3_GAME/USRDIR/EBOOT.BIN', '.'))
    check('a package is found, to be refused', made('pkg', 'G.pkg'), ('G.pkg', 'G.pkg'))
    check('nothing to start', made('none', 'readme.txt'), (None, None))


def standalone(tmp, game, server):
    """Standalone RPCS3 beside the core, sharing its drive, or without it."""
    core, own = tmp / 'both/rpcs3', tmp / 'own'
    old, new = core / 'dev_hdd0', own / 'dev_hdd0'

    def m(in_use, cores=('rpcs3',), drive=new, system=tmp / 'both'):
        return manager(tmp, game, system, cores, (drive, in_use))
    check('not played yet, and not picked: not a place for saves', m(False)._ps3_bases(), [core])
    check('picked: one, even before its first start', m(True)._ps3_bases(), [own, core])
    wii.run_download(m(True), 7, server)
    check('restored to both', [(savedata(b) / f'{GAME}-SAVE1/DATA').read_bytes()
                               for b in (core, own)], [b'newer'] * 2)
    check('played, then the core picked again: still read', m(False)._ps3_bases(), [core, own])

    def held_by(man):
        man._folder_inventory_entries()
        return man._ps3_held_by[7]
    shutil.rmtree(old)
    old.symlink_to(new)
    check('one shared drive is one place, held by the emulator in use',
          [(m(u)._ps3_bases(), held_by(m(u))) for u in (True, False)],
          [([own], own), ([core], core)])
    wii.run_download(m(True), 7, server)
    check('a restore goes through the link and keeps it',
          (old.is_symlink(), (savedata(core) / f'{GAME}-SAVE1/DATA').read_bytes()), (True, b'newer'))

    # Another name than dev_hdd0, no RetroArch, no BIOS folder.
    odd = tmp / 'sd/ps3 disk'
    alone = m(True, (), odd, None)
    alone.retroarch.save_dirs = {}
    check('its disk is away: nothing to read, and no folder made in its place',
          (alone._folder_inventory_entries(), odd.parent.exists()), ([], False))
    odd.parent.mkdir()
    check('restored without RetroArch', wii.run_download(alone, 7, server).get('downloaded'), 1)
    check('...where vfs.yml says', (odd / f'home/00000001/savedata/{GAME}-SAVE1/DATA').read_bytes(),
          b'newer')
    check('...and read back', [r['emulator'] for r in alone._folder_inventory_entries()], ['rpcs3'])


def image(path, sfo):
    """A disc image holding PS3_GAME/PARAM.SFO and nothing else."""
    def entry(name, at, size):
        n = 33 + len(name) + (len(name) + 1) % 2
        return (struct.pack('<BBI4xI4x14xB', n, 0, at, size, len(name)) + name).ljust(n, b'\0')
    root, folder = entry(b'PS3_GAME', 18, 2048), entry(b'PARAM.SFO;1', 19, len(sfo))
    volume = (b'\1CD001\1'.ljust(156, b'\0') + entry(b'\0', 17, 2048))
    write(path, bytes(16 * 2048) + b''.join(
        x.ljust(2048, b'\0') for x in (volume, root, folder, sfo)))
    return path


def another_serial(tmp):
    """NFS Carbon, disc BLES00020, saves under the serial of its PS2 edition."""
    disc = param_sfo(TITLE_ID='BLES00020', TITLE='Need for Speed™ Carbon',
                     TITLE_03='Need for Speed™ Carbono')
    game = tmp / 'carbon/roms/Carbon'
    write(game / 'PS3_GAME/PARAM.SFO', disc)
    write(game / 'PS3_GAME/USRDIR/EBOOT.BIN', b'x' * 999)
    here, away = tmp / 'carbon/here', tmp / 'carbon/away'
    saves = savedata(here / 'rpcs3')
    write(saves / 'SLES54322-AREG/PARAM.SFO', param_sfo(TITLE='Need for Speed (TM) Carbono'))
    write(saves / 'SLES54322-AREG/USR-DATA', b'career')
    write(saves / 'BLES00999-A/PARAM.SFO', param_sfo(TITLE='Need for Speed ProStreet'))
    m = manager(tmp, game, here)
    rows = m._folder_inventory_entries()
    check('a save under another serial is found by its title',
          [sorted(zipfile.ZipFile(r['_path']).namelist()) for r in rows],
          [['SLES54322-AREG/PARAM.SFO', 'SLES54322-AREG/USR-DATA']])
    unit = shutil.copy(rows[0]['_path'], tmp / 'carbon.zip')
    check('...and restored where there is none yet',
          (wii.run_download(manager(tmp, game, away), 7, unit).get('downloaded'),
           (savedata(away / 'rpcs3') / 'SLES54322-AREG/USR-DATA').read_bytes()), (1, b'career'))
    kept = lambda: len(list((tmp / 'cache/save_backups/ps3').rglob('bles00020-*.zip')))
    before = kept()
    write(saves / 'SLES54322-AREG/USR-DATA', b'older')
    wii.run_download(manager(tmp, game, here), 7, unit)
    check('...or over one, which is kept',
          ((saves / 'SLES54322-AREG/USR-DATA').read_bytes(), kept() - before), (b'career', 1))

    def refused(**sfo):
        with zipfile.ZipFile(tmp / 'other.zip', 'w') as z:
            z.writestr('SLES54322-AREG/PARAM.SFO', param_sfo(**sfo))
        data = (tmp / 'other.zip').read_bytes()
        channel = unit_channels.Ps3Unit(m, m.get_games()[0])
        return channel.refuses(data, channel.contents(data))
    check("a server save of that name is taken, another game's is not",
          (refused(TITLE='Need for Speed Carbon'), refused(TITLE='Another game')),
          ('', 'no save of BLES00020 in it'))
    check('an image tells its titles too',
          ps3_games.titles(image(tmp / 'carbon/C.iso', disc)), ps3_games.titles(game))
    write(tmp / 'n.iso', b'x')
    check('...and one that is no disc has none', ps3_games.titles(tmp / 'n.iso'), set())

    theirs = tmp / 'carbon/theirs'
    write(savedata(theirs / 'rpcs3') / 'BLUS30016-A/PARAM.SFO', param_sfo(TITLE='Need for Speed Carbon'))
    write(savedata(theirs / 'rpcs3') / 'BLUS30016-A/DATA', b'US')
    check("a save of another PS3 edition is not this game's, even alone",
          manager(tmp, game, theirs)._folder_inventory_entries(), [])
    american = tmp / 'american.zip'
    with zipfile.ZipFile(american, 'w') as z:
        z.writestr('BLUS30016-A/PARAM.SFO', param_sfo(TITLE='Need for Speed Carbon'))
        z.writestr('BLUS30016-A/DATA', b'old')
    wii.run_download(manager(tmp, game, theirs), 7, american)
    check('...nor is it written over by one from the server',
          (savedata(theirs / 'rpcs3') / 'BLUS30016-A/DATA').read_bytes(), b'US')

    twin = tmp / 'carbon/roms/Carbon (USA)'
    write(twin / 'PS3_GAME/PARAM.SFO', param_sfo(TITLE_ID='BLUS30016', TITLE='Need for Speed™ Carbon'))
    write(twin / 'PS3_GAME/USRDIR/EBOOT.BIN', b'x' * 999)
    games = m.get_games() + [{'rom_id': 8, 'platform_slug': 'ps3', 'is_downloaded': True,
                              'local_path': str(twin)}]
    m.get_games = lambda: games
    check('two games of that title: neither gets it', m._folder_inventory_entries(), [])
    check('...nor one from the server', refused(TITLE='Need for Speed Carbon'),
          'no save of BLES00020 in it')
    write(saves / 'BLES00020-A/DATA', b'own')
    check("the disc's own serial comes first",
          [(r['rom_id'], zipfile.ZipFile(r['_path']).namelist())
           for r in m._folder_inventory_entries()], [(7, ['BLES00020-A/DATA'])])


def main():
    if not sigil_saves.available():
        print("SKIP: sigil library not loaded")
        return 0
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        resolve(tmp)
        sync_core.cache_dir = lambda: tmp / 'cache'
        ps3_games.is_running = lambda: False
        rd = tmp / 'retrodeck'
        ps3_games.retrodeck_rpcs3.installed = lambda home=None: rd.is_dir()
        ps3_games.retrodeck_rpcs3.data_dir = lambda home=None: rd
        game = tmp / 'roms' / 'ps3' / 'Game'
        write(game / 'PS3_GAME' / 'PARAM.SFO', param_sfo(TITLE_ID=GAME, TITLE='x'))
        write(game / 'PS3_GAME' / 'USRDIR' / 'EBOOT.BIN', b'x' * 999)
        system = tmp / 'system'
        core = savedata(system / 'rpcs3')

        check('no save, nothing to upload',
              manager(tmp, game, system)._folder_inventory_entries(), [])
        write(core / f'{GAME}-SAVE1' / 'DATA', b'one')
        write(core / f'{GAME}GD' / 'DATA', b'two')
        write(core / 'BCES00001X' / 'DATA', b'other game')
        rows = manager(tmp, game, system)._folder_inventory_entries()
        check('one autosave.zip for the game',
              [(r['rom_id'], r['slot'], r['_upload_name'], r['emulator']) for r in rows],
              [(7, 'autosave', 'autosave.zip', 'rpcs3')])
        check('its folders at the root, no other game',
              sorted(zipfile.ZipFile(rows[0]['_path']).namelist()) if rows else None,
              [f'{GAME}-SAVE1/DATA', f'{GAME}GD/DATA'])
        m = manager(tmp, game, system)
        m.is_retroarch_running = lambda: True
        check('nothing is read while it plays', m._folder_inventory_entries(), [])

        # ── restore through the real background sync, to both emulators ──
        rd.mkdir()
        server = tmp / 'server.zip'
        with zipfile.ZipFile(server, 'w') as z:
            z.writestr(f'{GAME}-SAVE1/DATA', b'newer')
        ps3_games.is_running = lambda: True
        check('waits while RPCS3 runs',
              wii.run_download(manager(tmp, game, system), 7, server).get('downloaded'), 0)
        ps3_games.is_running = lambda: False
        check('restored',
              wii.run_download(manager(tmp, game, system), 7, server).get('downloaded'), 1)
        for where, base in (('core', core), ('RetroDECK', savedata(rd))):
            check(f"the {where} has the server's save",
                  (base / f'{GAME}-SAVE1' / 'DATA').read_bytes(), b'newer')
        check('another game is untouched', (core / 'BCES00001X/DATA').read_bytes(), b'other game')
        check('the replaced save is kept',
              len(list((tmp / 'cache/save_backups/ps3').rglob('*.zip'))), 1)
        check('what came down reads back as the same save',
              [r['content_hash'] for r in manager(tmp, game, system)._folder_inventory_entries()],
              [sync_core.RomMClient.compute_content_hash(server)])
        write(savedata(rd) / f'{GAME}-SAVE1' / 'DATA', b'played on RetroDECK')
        import os
        os.utime(savedata(rd) / f'{GAME}-SAVE1' / 'DATA', (4e9, 4e9))
        rows = manager(tmp, game, system)._folder_inventory_entries()
        check('the newest of the two is the save',
              zipfile.ZipFile(rows[0]['_path']).read(f'{GAME}-SAVE1/DATA'),
              b'played on RetroDECK')
        bare = tmp / 'bare'
        rd.rename(tmp / 'gone')
        check('no emulator: nothing is claimed',
              wii.run_download(manager(tmp, game, bare, ()), 7, server).get('downloaded'), 0)
        wii.run_download(manager(tmp, game, bare), 7, server)
        check('a save before the core has ever run',
              (savedata(bare / 'rpcs3') / f'{GAME}-SAVE1/DATA').read_bytes(), b'newer')
        standalone(tmp, game, server)
        rd.exists() and shutil.rmtree(rd)
        another_serial(tmp)
    print(f"\nFAILED: {', '.join(FAILURES)}" if FAILURES else '\nall passed')
    return 1 if FAILURES else 0


if __name__ == '__main__':
    sys.exit(main())
