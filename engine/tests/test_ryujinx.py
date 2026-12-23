#!/usr/bin/env python3
"""Ryujinx: saves, users, keys, firmware, updates, DLC, mods and the change of
Switch emulator, against a data folder laid out as Ryujinx 1.4.0 leaves it.

Run with `python3 engine/tests/test_ryujinx.py`. No emulator required.
"""
import ctypes
import io
import json
import os
import struct
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
_HOME = tempfile.TemporaryDirectory()
os.environ['HOME'] = _HOME.name
for var in ('XDG_CONFIG_HOME', 'XDG_DATA_HOME', 'XDG_CACHE_HOME'):
    os.environ.pop(var, None)

from romm_sync_engine import emulator_saves as E  # noqa: E402
from romm_sync_engine import (  # noqa: E402
    paths, ryujinx, switch_carry, switch_content, switch_emulators, switch_nsz,
    switch_options, sync_core, title_ids)

paths.set_app_id('ludo')
FAILURES = []

GAME, OTHER = '0100152000022000', '0100000000010000'
USER, SECOND = ryujinx.DEFAULT_USER, 'ab' * 16


def check(name, got, want):
    ok = got == want
    print(f"{'ok  ' if ok else 'FAIL'} {name}: got={got!r} want={want!r}")
    if not ok:
        FAILURES.append(name)


def raises(fn, kind):
    try:
        fn()
    except kind:
        return True
    return False


def use(key):
    switch_emulators.active = lambda settings=None: key


def reset():
    """A fresh home with both emulators set up. Returns (ryujinx, eden)."""
    home = Path(tempfile.mkdtemp(dir=_HOME.name))
    os.environ['HOME'] = str(home)
    # Worked out from the home folder when the module loads.
    E.EDEN_DATA_DIRS = (str(home / '.local/share/eden'),)
    base, eden = home / '.config/Ryujinx', home / '.local/share/eden'
    (base / 'system').mkdir(parents=True)
    (eden / 'nand/user/save').mkdir(parents=True)
    (base / 'system/Profiles.json').write_text(json.dumps({
        'profiles': [{'user_id': USER, 'name': 'RyuPlayer', 'image': 'x'}],
        'last_opened': USER}))
    use('ryujinx')
    return base, eden


def add_save(base, number, title, files, user=USER, kind=1, folder='0'):
    root = base / 'bis/user/save' / f'{number:016x}'
    (root / folder).mkdir(parents=True)
    extra = bytearray(0x200)
    struct.pack_into('<QQQ', extra, 0, int(title, 16), int(user[:16], 16), int(user[16:], 16))
    extra[0x20] = kind
    (root / 'ExtraData0').write_bytes(extra)
    for name, body in files.items():
        (root / folder / name).write_bytes(body)
    return root


def eden_save(eden, title, body, when):
    folder = eden / 'nand/user/save/0000000000000000' / ('A' * 32) / title
    folder.mkdir(parents=True, exist_ok=True)
    (folder / 'save.dat').write_bytes(body)
    os.utime(folder / 'save.dat', (when, when))
    return folder


def test_saves():
    base, _ = reset()
    root = add_save(base, 1, GAME, {'save.dat': b'OLD'})
    (root / '1').mkdir()
    (root / '1/save.dat').write_bytes(b'HALF WRITTEN')
    add_save(base, 2, GAME, {'save.dat': b'THEIRS'}, user=SECOND)
    add_save(base, 3, OTHER, {'dev.dat': b'D'}, user='0' * 32, kind=3)
    found = {s['title_id']: s['path'] for s in E.find_switch_saves()}
    check('own and console-wide saves, another user left out', found,
          {GAME: root / '0', OTHER: base / 'bis/user/save' / f'{3:016x}' / '0'})

    pack = base / 'pack.zip'
    with zipfile.ZipFile(pack, 'w') as z:
        z.writestr(f'{GAME}/save.dat', b'SERVER')
        z.writestr(f'{GAME}/../../evil', b'x')
    result = E.unpack_save(pack, GAME, backup_dir=base / 'backups')
    check('restored into the committed copy', (root / '0/save.dat').read_bytes(), b'SERVER')
    check('the working copy is gone, or it would hide the restore',
          (root / '1').exists(), False)
    check('the replaced save was kept, under its title',
          zipfile.ZipFile(result['backup']).namelist(), [f'{GAME}/save.dat'])
    check('nothing escaped the save', list(base.rglob('evil')), [])
    check('never started here: nowhere to restore to',
          E.switch_restore_dir('0100000000020000'), None)

    half = add_save(base, 4, '0100000000030000', {'s': b'W'}, folder='1')
    check('only a working copy left: that is the save',
          {s['title_id']: s['path'] for s in E.find_switch_saves()}.get('0100000000030000'),
          half / '1')

    real = E.ryujinx_is_running
    E.ryujinx_is_running = lambda: True
    try:
        check('no restore while it runs',
              raises(lambda: E.unpack_save(pack, GAME), RuntimeError), True)
    finally:
        E.ryujinx_is_running = real


def test_users():
    base, _ = reset()
    check('plays as the last opened user', ryujinx.current_user(base), USER)
    new = ryujinx.add_user(base, 'RyuPlayer')
    listed = ryujinx.users(base)
    check('a taken name gets a number, as -p goes by name',
          [u['name'] for u in listed], ['RyuPlayer', 'RyuPlayer 2'])
    check('launched by name', ryujinx.launch_user_args(base, new), ['-p', 'RyuPlayer 2'])
    long = ryujinx.add_user(base, 'é' * 40)
    name = next(u['name'] for u in ryujinx.users(base) if u['user_id'] == long)
    check('32 bytes at most, no half letter', name, 'é' * 16)
    (base / 'system/Profiles.json').unlink()
    check('never started: no user list to add to',
          raises(lambda: ryujinx.add_user(base, 'x'), ryujinx.RyujinxError), True)


def firmware_zip(names):
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w') as z:
        for name, body in names.items():
            z.writestr(name, body)
    return zipfile.ZipFile(out)


def test_keys_and_firmware():
    base, _ = reset()
    check('no keys yet', E.switch_keys_present(), False)
    shared = Path(os.environ['HOME']) / '.switch'
    shared.mkdir()
    (shared / 'prod.keys').write_text('header_key = 00\n')
    check('~/.switch counts, Ryujinx reads it', E.switch_keys_present(), True)
    (base / 'system/prod.keys').write_text('header_key = 01\n')
    check('its own folder first', E.find_prod_keys(), base / 'system/prod.keys')

    registered = base.joinpath(*ryujinx.FIRMWARE_DIR)
    (registered / 'old.nca').mkdir(parents=True)
    (registered / 'old.nca/00').write_bytes(b'old')
    ryujinx.install_firmware(firmware_zip({'fw/a.nca': b'aa', 'b.cnmt.nca': b'b',
                                           'readme.txt': b'-'}), registered)
    check('the whole set is swapped, one folder per NCA',
          sorted(ryujinx.firmware_entries(registered)), [('a.nca', 2), ('b.cnmt.nca', 1)])
    check('nothing left beside it', [p.name for p in registered.parent.iterdir()],
          ['registered'])
    again = ryujinx.install_firmware(
        firmware_zip({'a.nca/00': b'aa', 'b.cnmt.nca/00': b'b'}), registered)
    check("the same set in Ryujinx's own layout is already there", again,
          {'installed': 0, 'skipped': 2})

    os.utime(registered, (1000, 1000))
    (base / 'Logs').mkdir()
    (base / 'Logs/r.log').write_text('x Loader: Using Firmware Version: 22.5.0\n')
    check('version from the log', ryujinx.detected_firmware_version(base), '22.5.0')
    os.utime(base / 'Logs/r.log', (500, 500))
    check('a log older than the firmware says nothing',
          ryujinx.detected_firmware_version(base), None)


KEY = bytes(range(32))


def encrypt_sector(sector, data):
    """The inverse of ryujinx._decrypt_sector, to build an NCA header."""
    lib = switch_nsz._crypto()
    lib.EVP_aes_128_xts.restype = ctypes.c_void_p
    out, n = ctypes.create_string_buffer(len(data) + 16), ctypes.c_int(0)
    ctx = lib.EVP_CIPHER_CTX_new()
    lib.EVP_EncryptInit_ex(ctx, lib.EVP_aes_128_xts(), None, KEY, sector.to_bytes(16, 'big'))
    lib.EVP_EncryptUpdate(ctx, out, ctypes.byref(n), data, len(data))
    lib.EVP_CIPHER_CTX_free(ctx)
    return out.raw[:n.value]


def nca(title, content_type):
    header = bytearray(0x200)
    header[:4] = b'NCA3'
    header[5] = content_type
    struct.pack_into('<Q', header, 0x10, title)
    return bytes(0x200) + encrypt_sector(1, bytes(header)) + bytes(0x100)


def nsp(path, members):
    names = b''.join(n.encode() + b'\0' for n in members)
    head = b'PFS0' + struct.pack('<III', len(members), len(names), 0)
    entries, offset, at = b'', 0, 0
    for name, body in members.items():
        entries += struct.pack('<QQII', offset, len(body), at, 0)
        offset += len(body)
        at += len(name) + 1
    path.write_bytes(head + entries + names + b''.join(members.values()))


def test_add_ons():
    base, _ = reset()
    keys = base / 'system/prod.keys'
    keys.write_text(f'header_key = {KEY.hex()}\n')
    folder = Path(os.environ['HOME']) / 'roms/switch' / switch_content.EXTCONTENT_DIRNAME
    folder.mkdir(parents=True)
    dlc_id = int(GAME, 16) + 0x1001
    dlc = folder / 'dlc.nsp'
    nsp(dlc, {'meta.cnmt.nca': nca(dlc_id, 1), 'data.nca': nca(dlc_id, 5), 't.tik': b'x' * 0x400})
    check('the DLC data is found inside the container', ryujinx.dlc_ncas(dlc, keys),
          [('/data.nca', dlc_id)])
    wrong = base / 'wrong.keys'
    wrong.write_text(f'header_key = {KEY[::-1].hex()}\n')
    check('keys that cannot read it are refused',
          raises(lambda: ryujinx.dlc_ncas(dlc, wrong), ryujinx.RyujinxError), True)

    one, two = folder / 'u1.nsp', folder / 'u2.nsp'
    one.write_bytes(b'1')
    info = {'dlc.nsp': ('dlc', 0), 'u1.nsp': ('update', 65536), 'u2.nsp': ('update', 131072)}
    title_ids.switch_content = lambda path, prod_keys=None: {
        'kind': info[Path(path).name][0], 'version': info[Path(path).name][1], 'base_id': GAME}

    def refresh():
        ryujinx.refresh_add_ons(base, folder, keys)

    def installed():
        updates = [{'version': info[p.name][1], 'path': str(p), 'mode': 'extcontent',
                    'file_name': p.name} for p in (two, one) if p.is_file()]
        dlcs = [{'title_id': f'{dlc_id:016X}', 'base_id': GAME, 'path': str(dlc),
                 'file_name': 'dlc.nsp', 'mode': 'extcontent', 'enabled': True,
                 'toggleable': True}]
        nand = {'version': 1, 'path': '/nand', 'mode': 'nand'}
        return switch_options.visible({'updates': updates + [nand], 'dlc': dlcs, 'update': None})

    check('before the first launch lists them, the newest is what will apply',
          switch_options.update_choice(GAME, installed()), 65536)
    refresh()
    written = json.loads((base / 'games' / GAME.lower() / 'dlc.json').read_text())
    check('dlc.json as Ryujinx reads it', written, [{'path': str(dlc), 'dlc_nca_list': [
        {'path': '/data.nca', 'title_id': dlc_id, 'is_enabled': True}]}])
    check('the update applies', switch_options.update_choice(GAME, installed()), 65536)
    check("Eden's NAND copies are not shown", len(installed()['updates']), 1)

    two.write_bytes(b'2')
    refresh()
    check('a newer one takes over', switch_options.update_choice(GAME, installed()), 131072)
    check('choosing the older one', switch_options.set_update(GAME, installed(), 65536, refresh), 'ok')
    refresh()
    check('and it stays chosen', switch_options.update_choice(GAME, installed()), 65536)
    switch_options.set_update(GAME, installed(), None, refresh)
    refresh()
    check('playing without updates stays too', switch_options.update_choice(GAME, installed()), None)
    check('a version that is not here is refused', raises(
        lambda: switch_options.set_update(GAME, installed(), 7, refresh), ValueError), True)

    check('DLC off', switch_options.set_dlc(GAME, installed(), set(), refresh), {'status': 'ok'})
    refresh()
    check('off for Ryujinx, the file untouched',
          (installed()['dlc'][0]['enabled'], dlc.is_file()), (False, True))
    check('DLC on', (switch_options.set_all_dlc(GAME, installed(), True, refresh),
                     switch_options.dlc_on(GAME, installed())), ({'status': 'ok'}, True))

    # Turned off by renaming while Eden was in use.
    record = installed()['dlc'][0]
    switch_content.set_file_enabled(record, False)
    refresh()
    off = dict(installed(), dlc=[dict(record, enabled=False)])
    check('a file renamed for Eden gets its name back',
          (switch_options.set_dlc(GAME, off, {record['title_id']}, refresh), dlc.is_file(),
           ryujinx.dlc_containers(base, GAME)), ({'status': 'ok'}, True, {str(dlc): True}))
    one.unlink()
    refresh()
    check('a deleted update leaves the list', ryujinx.update_paths(base, GAME), [str(two)])


def test_mods():
    base, _ = reset()
    folder = ryujinx.mods_root(base) / GAME.lower()
    (folder / 'Sixty/romfs').mkdir(parents=True)
    check('on by default', switch_options.mods_for(GAME), [{'name': 'Sixty', 'enabled': True}])
    check('off', (switch_options.set_mod(GAME, 'Sixty', False), switch_options.mods_for(GAME)),
          ('ok', [{'name': 'Sixty', 'enabled': False}]))
    check('no way out of the folder', switch_options.set_mod(GAME, '../x', False), 'failed')

    from romm_sync_engine import switch_mods
    target = switch_mods.Installer(
        base / 'state', ryujinx.mods_root(base), ryujinx.sdmc_root(base), lambda: False,
        'Ryujinx', lambda title_id: ryujinx.mods_folder(base, title_id))
    package = base / 'mod.zip'
    with zipfile.ZipFile(package, 'w') as z:
        z.writestr(f'load/{GAME}/New/exefs/main.pchtxt', b'x')
    target.install(package, GAME, 'p', 'mod.zip')
    check('a package joins the folder already there: Ryujinx uses only one',
          ([p.name for p in ryujinx.mods_root(base).iterdir()],
           (folder / 'New/exefs/main.pchtxt').is_file()), ([GAME.lower()], True))
    target.remove('p', GAME)
    check('and leaves the rest when removed',
          [p.name for p in folder.iterdir()], ['Sixty'])


def test_carry():
    base, eden = reset()
    source = eden_save(eden, GAME, b'PROGRESS', 2000)
    eden_save(eden, OTHER, b'NOT BOOTED', 2000)
    result = switch_carry.carry()
    check('nowhere to copy to before the first start', result, {'copied': [], 'held': set()})

    # Its first start writes an empty save, newer than the real one.
    root = add_save(base, 1, GAME, {'save.dat': b'EMPTY'})
    real = E.ryujinx_is_running
    E.ryujinx_is_running = lambda: True
    check('held back from the server while it runs', switch_carry.carry()['held'], {GAME})
    E.ryujinx_is_running = real
    result = switch_carry.carry()
    check('then the real save replaces it', (result['copied'], (root / '0/save.dat').read_bytes()),
          ([GAME], b'PROGRESS'))
    check('with its own time', (root / '0/save.dat').stat().st_mtime, 2000.0)
    check('once', switch_carry.carry(), {'copied': [], 'held': set()})

    (root / '0/save.dat').write_bytes(b'FURTHER')
    use('eden')
    result = switch_carry.carry()
    check('and back again to Eden', (result['copied'], (source / 'save.dat').read_bytes()),
          ([GAME], b'FURTHER'))


def test_save_parts():
    """A game with an account save and one the whole console shares."""
    base, eden = reset()
    zero = '0' * 32
    mine = add_save(base, 1, GAME, {'save.dat': b'ACCOUNT'})
    shared = add_save(base, 2, GAME, {'dev.dat': b'DEVICE'}, user=zero, kind=3)
    row = E.find_switch_saves()[0]
    check('both are found', row['parts'], {'account': mine / '0', 'device': shared / '0'})
    pack = E.pack_parts(row['parts'], GAME, base / 'both.zip')
    check('and packed as Argosy does', sorted(zipfile.ZipFile(pack).namelist()),
          [f'{GAME}/save.dat', f'device/{GAME}/dev.dat'])
    (mine / '0/save.dat').write_bytes(b'x')
    (shared / '0/dev.dat').write_bytes(b'y')
    result = E.unpack_save(pack, GAME, backup_dir=base / 'backups')
    check('each goes back to its own folder',
          ((mine / '0/save.dat').read_bytes(), (shared / '0/dev.dat').read_bytes()),
          (b'ACCOUNT', b'DEVICE'))
    check('both replaced saves were kept', sorted(zipfile.ZipFile(result['backup']).namelist()),
          [f'{GAME}/save.dat', f'device/{GAME}/dev.dat'])

    base, eden = reset()
    eden_save(eden, GAME, b'PROGRESS', 2000)
    device = eden / 'nand/user/save/0000000000000000' / zero / GAME
    device.mkdir(parents=True)
    (device / 'dev.dat').write_bytes(b'SHARED')
    mine = add_save(base, 1, GAME, {})
    result = switch_carry.carry()
    check("a leftover device folder doesn't keep the save from Ryujinx",
          (result['copied'], (mine / '0/save.dat').read_bytes()), ([GAME], b'PROGRESS'))
    result = E.unpack_save(pack_of(base, {f'{GAME}/save.dat': b'NEW', f'device/{GAME}/d': b'?'}), GAME)
    check('nor a restore', ((mine / '0/save.dat').read_bytes(), result['files']), (b'NEW', 1))

    base, eden = reset()
    eden_save(eden, GAME, b'PROGRESS', 2000)
    device = eden / 'nand/user/save/0000000000000000' / zero / GAME
    device.mkdir(parents=True)
    (device / 'dev.dat').write_bytes(b'SHARED')
    switch_carry.carry()
    shared = add_save(base, 2, GAME, {'dev.dat': b'EMPTY'}, user=zero, kind=3)
    check('its account save with nowhere to go yet: neither is copied nor uploaded',
          (switch_carry.carry(), (shared / '0/dev.dat').read_bytes()),
          ({'copied': [], 'held': {GAME}}, b'EMPTY'))
    mine = add_save(base, 1, GAME, {})
    check('then both are', (switch_carry.carry()['copied'], (mine / '0/save.dat').read_bytes(),
                            (shared / '0/dev.dat').read_bytes()), ([GAME], b'PROGRESS', b'SHARED'))


def test_eden_size_file():
    base, eden = reset()
    use('eden')
    folder = eden_save(eden, GAME, b'OLD', 2000)
    (folder / '.yuzu_save_size').write_bytes(b'SIZE')
    os.utime(folder, (2000, 2000))
    row = E.find_switch_saves()[0]
    check("the size file's date doesn't count", row['modified'], 2000.0)
    check('the size file is not packed',
          zipfile.ZipFile(E.pack_parts(row['parts'], GAME, base / 'e.zip')).namelist(),
          [f'{GAME}/save.dat'])
    E.unpack_save(pack_of(base, {f'{GAME}/save.dat': b'NEW', f'{GAME}/.yuzu_save_size': b'THEIRS'}),
                  GAME)
    check('and a restore keeps the one here',
          ((folder / 'save.dat').read_bytes(), (folder / '.yuzu_save_size').read_bytes()),
          (b'NEW', b'SIZE'))

    real = E.device_saves_synced
    E.device_saves_synced = lambda *a: False
    E.unpack_save(pack_of(base, {f'{GAME}/save.dat': b'MINE', f'device/{GAME}/d': b'ALL'}), GAME)
    check("with profiles, a pack's device save is left out",
          ((folder / 'save.dat').read_bytes(),
           (folder.parent.parent / ('0' * 32) / GAME).exists()), (b'MINE', False))
    E.device_saves_synced = real


def pack_of(base, files):
    path = base / 'in.zip'
    with zipfile.ZipFile(path, 'w') as z:
        for name, body in files.items():
            z.writestr(name, body)
    return path


def test_launch():
    base, _ = reset()
    rom = Path(os.environ['HOME']) / 'roms/switch/g.nsp'
    rom.parent.mkdir(parents=True)
    rom.write_bytes(b'x')
    m = sync_core.AutoSyncManager.__new__(sync_core.AutoSyncManager)
    ra = next(c for c in vars(sync_core).values()
              if isinstance(c, type) and 'build_standalone_launch_command' in vars(c))
    m = ra.__new__(ra)
    m.settings = None
    m.switch_extcontent_dir = lambda: None
    m._ryujinx_args = lambda: ['-p', 'RyuPlayer']
    spec = sync_core.STANDALONE_EMULATORS['ryujinx']
    check('native', m.build_standalone_launch_command(str(rom), 'ryujinx', spec, '/x/Ryujinx'),
          ['/x/Ryujinx', '-p', 'RyuPlayer', '-f', str(rom)])
    m.switch_extcontent_dir = lambda: rom.parent / 'extcontent'
    m.refresh_ryujinx_add_ons = lambda: True
    check('flatpak sees the game and its add-ons', m.build_standalone_launch_command(
        str(rom), 'ryujinx', spec, 'flatpak:app.ryujinx.Ryujinx'),
        ['flatpak', 'run', f'--filesystem={rom.parent}:ro',
         f'--filesystem={rom.parent}/extcontent:ro', 'app.ryujinx.Ryujinx',
         '-p', 'RyuPlayer', '-f', str(rom)])


def test_active():
    _, _ = reset()
    installed = {'eden': '/e', 'ryujinx': '/r'}
    picked = {}
    switch_emulators.active = REAL_ACTIVE
    switch_emulators.executable = lambda key, settings=None: installed.get(key, '')
    switch_emulators.setting = lambda key, settings=None: picked.get(key, '')
    check('both: Eden unless told otherwise', switch_emulators.active(), 'eden')
    picked['switch_emulator'] = 'ryujinx'
    check('the pick', switch_emulators.active(), 'ryujinx')
    del installed['ryujinx']
    check('a pick that is gone', switch_emulators.active(), 'eden')
    picked.clear()
    installed.clear()
    installed['ryujinx'] = '/r'
    check('only Ryujinx', switch_emulators.active(), 'ryujinx')


def test_keyboard_only():
    with tempfile.TemporaryDirectory() as tmp:
        base, config = Path(tmp), Path(tmp) / 'Config.json'
        check('no settings yet', ryujinx.keyboard_only(base), False)
        for name, inputs, want in (
                ('as installed', [{'backend': 'WindowKeyboard'}], True),
                ('no input at all', [], True),
                ('a pad beside it', [{'backend': 'WindowKeyboard'}, {'backend': 'GamepadSDL2'}], False)):
            config.write_text(json.dumps({'input_config': inputs}))
            check(name, ryujinx.keyboard_only(base), want)


REAL_ACTIVE = switch_emulators.active


def main():
    switch_emulators.executable = lambda key, settings=None: '/opt/Ryujinx.AppImage'
    switch_emulators.setting = lambda key, settings=None: ''
    E.eden_is_running = lambda: False
    E.ryujinx_is_running = lambda: False
    for test in (test_saves, test_users, test_keys_and_firmware, test_mods, test_carry,
                 test_save_parts, test_eden_size_file,
                 test_launch, test_add_ons, test_active, test_keyboard_only):
        print(f'-- {test.__name__}')
        test()
    if FAILURES:
        print(f"\n{len(FAILURES)} FAILED: {', '.join(FAILURES)}")
        return 1
    print('\nall Ryujinx checks passed')
    return 0


if __name__ == '__main__':
    sys.exit(main())
