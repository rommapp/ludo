"""Xbox 360 on Xenia Canary: finding it, what it starts, and its saves.

Run with `python3 engine/tests/test_xbox360_saves.py`.
"""
import os
import shutil
import struct
import sys
import tempfile
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from romm_sync_engine import proc_watch, sync_core, xenia  # noqa: E402
import test_wii_saves as wii  # noqa: E402

check, write, FAILURES = wii.check, wii.write, wii.FAILURES
GAME = '555307E5'
XUID = 'E03000009D1F836C'
OTHER = 'E030000011111111'


def package(kind, title=GAME, magic=b'LIVE', display=''):
    """A console package's header, as long as Xenia reads it."""
    raw = bytearray(0xA000)
    raw[:4] = magic
    raw[0x344:0x348] = struct.pack('>I', kind)
    raw[0x360:0x364] = bytes.fromhex(title)
    text = display.encode('utf-16-be')
    raw[0x411:0x411 + len(text)] = text
    return bytes(raw)


def account(base, who, when=None):
    f = base / 'content' / who / 'FFFE07D1/00010000' / who / 'Account'
    write(f, b'account')
    if when:
        os.utime(f, (when, when))


def names(z):
    return sorted(i.filename for i in zipfile.ZipFile(z).infolist() if not i.is_dir())


def shown(header):
    return header[8:0x108].decode('utf-16-be').rstrip('\0')


def games(tmp):
    def starts(name, files):
        root = tmp / 'roms' / name
        for rel, data in files.items():
            write(root / rel, data)
        got = xenia.resolve_rom(root)
        return got.relative_to(root).as_posix() if got else None
    check('a disc image in a folder', starts('iso', {'read.txt': b'x', 'G.iso': b'x'}), 'G.iso')
    check('an unpacked game, not a tool in it',
          starts('xex', {'a.xex': b'x', 'default.xex': b'x', 'sub/default.xex': b'x'}),
          'default.xex')
    god = {f'{GAME}/00007000/ABCD': package(0x7000),
           f'{GAME}/00007000/ABCD.data/Data0000': b'x',
           f'{GAME}/000B0000/update': package(0xB0000),
           f'{GAME}/00000002/dlc': package(2)}
    check('a Games on Demand package', starts('god', god), f'{GAME}/00007000/ABCD')
    check('an update alone starts nothing',
          starts('update', {'update': package(0xB0000), 'x.txt': b'x'}), None)
    check('its title id', xenia.title_id(tmp / 'roms/god'), GAME)
    check('a file starts itself', xenia.resolve_rom(tmp / 'g.iso'), tmp / 'g.iso')


def finding(tmp):
    spec = sync_core.STANDALONE_EMULATORS['xenia']
    home = tmp / 'home'
    find = lambda: sync_core.find_standalone_executable('xenia', spec)  # noqa: E731
    with mock.patch.object(Path, 'home', lambda: home), \
            mock.patch.object(sync_core, 'flatpak_app_installed', lambda i: False), \
            mock.patch.object(sync_core.shutil, 'which', lambda n: None):
        check('not here', find(), '')
        deep = home / 'Downloads/xenia_canary_linux/build/bin/Linux/Release/xenia_canary'
        write(deep, b'\x7fELF')
        write(home / 'Downloads/other/xenia_canary', b'\x7fELF')
        check('found where the archive was unpacked', find(), str(deep))
        check('and made executable', os.access(deep, os.X_OK), True)
        flat = home / 'Applications/build/bin/Linux/Release/xenia_canary'
        write(flat, b'\x7fELF')
        check('and without a folder of its own', find(), str(flat))
        builds = sync_core.find_standalone_builds('xenia', spec)
        check('both are offered', [(b['path'], b['label'], b['current']) for b in builds],
              [(str(flat), 'Xenia Canary', True), (str(deep), 'Xenia Canary', False)])
    match = sync_core.standalone_emulator_for_platform
    check('it owns the platform', match('Xbox 360', 'xbox360')[0], 'xenia')
    check('not the first Xbox', match('Xbox', 'xbox'), None)
    check('its process is known', proc_watch.classify_comm('xenia_canary'), 'xenia')
    check('its archives are unpacked', sync_core.always_unpacked('xbox360'), True)


def launching(tmp):
    base = tmp / 'launch'
    exe = base / 'xenia_canary'
    write(base / 'portable.txt', b'')
    spec = sync_core.STANDALONE_EMULATORS['xenia']
    ra = sync_core.RetroArchInterface.__new__(sync_core.RetroArchInterface)
    game = tmp / 'roms/god'
    target = str(game / GAME / '00007000/ABCD')
    argv = lambda: ra.build_standalone_launch_command(  # noqa: E731
        str(game), 'xenia', spec, str(exe))
    check('starts the package, fullscreen', argv(), [str(exe), '--fullscreen=true', target])
    account(base, OTHER, 1e9)
    account(base, XUID)
    check('the last profile used is signed in', argv(),
          [str(exe), f'--logged_profile_slot_0_xuid={XUID}', '--fullscreen=true', target])
    write(base / xenia.CONFIG, f'logged_profile_slot_0_xuid = "{OTHER}"\t# x\n'.encode())
    check("Xenia's own choice stands", argv(), [str(exe), '--fullscreen=true', target])
    check('and is the profile saves go to', xenia.profile(base), OTHER)
    write(base / xenia.CONFIG, f'content_root = "{tmp}/elsewhere"\n'.encode())
    check('its content folder can move', xenia.content_dir(base), tmp / 'elsewhere')
    with mock.patch.dict(os.environ, {'XDG_DATA_HOME': '/data'}):
        check('without portable.txt', xenia.data_dir('/opt/xenia_canary'), Path('/data/Xenia'))


def manager(tmp, game):
    m = wii.manager(tmp / 'saves', game)
    m.get_games = lambda: [{'rom_id': 7, 'platform_slug': 'xbox360', 'is_downloaded': True,
                            'local_path': str(game)}]
    return m


def syncing(tmp):
    sync_core.cache_dir = lambda: tmp / 'cache'
    xenia.is_running = lambda: False
    base = tmp / 'xenia'
    sync_core.AutoSyncManager._xenia_data_dir = lambda self: base
    game = tmp / 'roms/god'
    saves = base / 'content' / XUID / GAME / '00000001'
    heads = saves.parent / 'Headers/00000001'
    entries = lambda: manager(tmp, game)._folder_inventory_entries()  # noqa: E731
    down = lambda z: wii.run_download(manager(tmp, game), 7, z).get('downloaded')  # noqa: E731

    # As Argosy uploads it: the folder alone, no headers.
    argosy = tmp / 'argosy.zip'
    with zipfile.ZipFile(argosy, 'w') as z:
        z.writestr('00000001/', b'')
        z.writestr('00000001/Auto/Save.dat', b'from the phone')
    check('no profile, nothing to restore into', down(argosy), 0)
    account(base, XUID)
    check('no save, nothing to upload', entries(), [])
    xenia.is_running = lambda: True
    check('waits while Xenia runs', down(argosy), 0)
    xenia.is_running = lambda: False
    check("Argosy's save comes down", down(argosy), 1)
    check('into the profile', (saves / 'Auto/Save.dat').read_bytes(), b'from the phone')
    head = (heads / 'Auto.header').read_bytes()
    check('with a header Xenia lists it by', (len(head), shown(head), head[0x108:0x10C],
                                              head[0x140:0x144].hex().upper()),
          (0x148, 'Auto', b'Auto', GAME))
    rows = entries()
    check('it reads back as the same save', [r['content_hash'] for r in rows],
          [sync_core.RomMClient.compute_content_hash(argosy)])

    # Lost here, then Play on a machine with no RetroArch: this device sent
    # that version, so negotiate offers nothing and Play has to fetch it.
    shutil.rmtree(saves)
    m = manager(tmp, game)
    m.retroarch.save_dirs = {}
    m.retroarch.convert_to_retroarch_filename = lambda name, *a: name
    m.parent_window = None
    row = {'id': 5, 'file_name': 'autosave [2026-12-22_21-17-54].zip', 'slot': 'autosave',
           'emulator': 'xenia', 'content_hash': 'h', 'updated_at': '2026-12-22T21:17:54Z'}
    m.romm_client = mock.Mock(base_url='http://romm')
    m.romm_client.session.get.return_value = mock.Mock(
        status_code=200, json=lambda: {'user_saves': [row], 'user_states': []})
    m.romm_client.download_save_by_id = lambda i, kind, target, **k: bool(
        Path(target).write_bytes(argosy.read_bytes()))
    m.download_saves_for_specific_game({**m.get_games()[0], 'name': 'G'})
    check('Play brings it back without RetroArch',
          (saves / 'Auto/Save.dat').is_file() and (saves / 'Auto/Save.dat').read_bytes(),
          b'from the phone')
    row['file_name'] = 'G.srm'
    logged = []
    m.log = logged.append
    m.download_saves_for_specific_game({**m.get_games()[0], 'name': 'G'})
    check('a file only RetroArch could use is left alone',
          [t for t in logged if 'Error' in t], [])

    # Played here, under a newer Xenia that writes the console's long header.
    write(saves / 'Slot 1/Save.dat', b'played here')
    write(heads / 'Slot 1.header', package(1, magic=b'CON ', display='Chapter 3'))
    rows = entries()
    check('one autosave.zip for the game',
          [(r['rom_id'], r['slot'], r['_upload_name'], r['emulator']) for r in rows],
          [(7, 'autosave', 'autosave.zip', 'xenia')])
    check("in Argosy's shape", names(rows[0]['_path']),
          ['00000001/Auto/Save.dat', '00000001/Slot 1/Save.dat'])
    again = Path(rows[0]['_path']).read_bytes()
    check('the same bytes each time', Path(entries()[0]['_path']).read_bytes(), again)

    # Ludo's own zip on another device.
    ours = tmp / 'ours.zip'
    ours.write_bytes(again)
    write(saves / 'Gone/Save.dat', b'x')
    write(heads / 'Gone.header', package(1, magic=b'CON '))
    write(base / 'content' / XUID / '4D5307E6/00000001/S/x', b'other game')
    check('our save comes down', down(ours), 1)
    check('what the game calls it is kept',
          shown((heads / 'Slot 1.header').read_bytes()), 'Chapter 3')
    check('a short header again', (heads / 'Slot 1.header').stat().st_size, 0x148)
    check('saves the server lacks are replaced',
          sorted(p.name for p in saves.iterdir()) + sorted(p.name for p in heads.iterdir()),
          ['Auto', 'Slot 1', 'Auto.header', 'Slot 1.header'])
    check('but kept aside', len(list((tmp / 'cache/save_backups/xbox360').rglob('Gone/Save.dat'))), 1)
    check('another game is untouched',
          (base / 'content' / XUID / '4D5307E6/00000001/S/x').read_bytes(), b'other game')

    down(argosy)
    write(heads / 'Auto.header', xenia.make_header('Auto', GAME, 'Kept'))
    down(argosy)
    check('a zip without headers keeps the one here',
          shown((heads / 'Auto.header').read_bytes()), 'Kept')

    def refused(what, files):
        bad = tmp / 'bad.zip'
        with zipfile.ZipFile(bad, 'w') as z:
            for name, data in files.items():
                z.writestr(name, data)
        check(what, (down(bad), (saves / 'Auto/Save.dat').read_bytes()), (0, b'from the phone'))
    refused("another game's save", {'4D5307E6/00000001/S/x': b'x'})
    refused('a path out of the save', {'00000001/../../x': b'x'})
    refused('a zip with no save', {'readme.txt': b'x'})

    whole = tmp / 'whole.zip'
    with zipfile.ZipFile(whole, 'w') as z:
        z.writestr(f'content/{OTHER}/{GAME}/00000001/S/x', b'whole')
        z.writestr(f'content/{OTHER}/{GAME}/Headers/00000001/S.header',
                   xenia.make_header('S', GAME, 'Shown'))
        z.writestr(f'content/{"0" * 16}/{GAME}/00000002/dlc/x', b'x')
    down(whole)
    check("Xenia's own folder zipped", ((saves / 'S/x').read_bytes(),
                                       shown((heads / 'S.header').read_bytes())),
          (b'whole', 'Shown'))


def main():
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        games(tmp)
        finding(tmp)
        launching(tmp)
        syncing(tmp)
    print(f"\nFAILED: {', '.join(FAILURES)}" if FAILURES else '\nall passed')
    return 1 if FAILURES else 0


if __name__ == '__main__':
    sys.exit(main())
