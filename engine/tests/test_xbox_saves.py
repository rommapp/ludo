"""Xbox saves sync as Argosy's unit: the game's folders off xemu's drive.

Run with `python3 engine/tests/test_xbox_saves.py`.

xemu keeps every game's saves on one hard-disk image, so nothing in RetroArch's
save folder belongs to a game. Asserted here, on a real FATX drive:

  * a game's save uploads as <id>/, the only root Argosy takes, without other
    games', and a zip rooted at <id>/ or at UDATA/<id>/ restores;
  * TDATA never leaves the device, and a restore leaves it alone;
  * the icons a game files on its first start are not a save, so they never
    replace the player's real one on the server;
  * nothing is read while an emulator has the drive open;
  * through the real background sync, a server zip lands on every drive here,
    other games' saves stay, and the replaced save is backed up;
  * a device that has never run the core gets the core's own empty drive first.
"""
import io
import struct
import sys
import tempfile
import zipfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from romm_sync_engine import sigil_saves  # noqa: E402
from romm_sync_engine import sync_core  # noqa: E402
from romm_sync_engine import xbox_saves  # noqa: E402
import test_wii_saves as wii  # noqa: E402

check, write, FAILURES = wii.check, wii.write, wii.FAILURES
GAME, OTHER = '45410083', '4d530064'
ICONS = {'TitleMeta.xbx': b'm', 'TitleImage.xbx': b'i', 'SaveImage.xbx': b's'}


def xbe(path, title_id):
    """An XBE Sigil reads a title id from: header, certificate."""
    h = bytearray(0x1000)
    h[0:4] = b'XBEH'
    struct.pack_into('<I', h, 0x104, 0x10000)           # base address
    struct.pack_into('<I', h, 0x118, 0x10000 + 0x200)   # certificate
    struct.pack_into('<I', h, 0x200, 0x1d0)
    struct.pack_into('<I', h, 0x208, int(title_id, 16))
    write(path, bytes(h))
    return path


def drive(path):
    """A retail-sized raw drive (sparse) with an empty FATX partition E:."""
    start, length, cluster = 0xABE80000, 0x1312D6000, 0x4000
    fat = ((length // cluster + 1) * 4 + 0xfff) & ~0xfff
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, 'wb') as f:
        if sys.platform == 'win32':
            # Mark the file sparse before extending it to the retail size.
            import ctypes
            import msvcrt
            returned = ctypes.c_ulong()
            handle = msvcrt.get_osfhandle(f.fileno())
            control = ctypes.WinDLL('kernel32', use_last_error=True).DeviceIoControl
            ptr, dword = ctypes.c_void_p, ctypes.c_ulong
            control.argtypes = [ptr, dword, ptr, dword, ptr, dword, ctypes.POINTER(dword), ptr]
            control.restype = ctypes.c_int
            if not control(
                    handle, 0x900C4, None, 0, None, 0, ctypes.byref(returned), None):  # FSCTL_SET_SPARSE
                raise ctypes.WinError(ctypes.get_last_error())
        f.truncate(0x1DD156000)
        f.seek(start)
        f.write(struct.pack('<4sIIIH', b'FATX', 1, 32, 1, 0).ljust(0x1000, b'\xff'))
        f.write(struct.pack('<II', 0xFFFFFFF8, 0xFFFFFFFF))
        f.seek(start + 0x1000 + fat)
        f.write(b'\xff' * cluster)
    return path


def unit(title_id, saves, icons=True):
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w') as z:
        members = {f'UDATA/{title_id}/{n}': d for n, d in (ICONS if icons else {}).items()}
        members.update({f'UDATA/{title_id}/{n}': d for n, d in saves.items()})
        for name, data in members.items():
            z.writestr(zipfile.ZipInfo(name, (2026, 1, 2, 3, 4, 6)), data)
    return out.getvalue()


def put(image, title_id, data):
    sigil_saves.restore(data, game(title_id), 'xemu', 'x.iso', str(image.parent),
                        options={'hdd_path': str(image)}, overwrite_local=True)


def files(image, title_id):
    got = sigil_saves.collect(game(title_id), 'xemu', 'x.iso', str(image.parent),
                              options={'hdd_path': str(image)})
    if not got.data:
        return {}
    with zipfile.ZipFile(io.BytesIO(got.data)) as z:
        return {n.split('/', 2)[2]: z.read(n) for n in z.namelist()}


def game(title_id):
    return sigil_saves.Game(platform='xbox', save_id=title_id.upper())


def write_at_roundtrip(root):
    """Exercise the V2 callback across the real ABI on a disposable disk."""
    image = drive(root / 'Kayıtlar' / 'hdd.img')
    original = image.stat().st_size
    put(image, OTHER, unit(OTHER, {'slot/data': b'keep'}))
    writes = []
    callback = sigil_saves._WRITE_AT_FN

    def record(fn):
        def write_at(ctx, path, offset, data, size):
            writes.append((offset, size))
            return fn(ctx, path, offset, data, size)
        return callback(write_at)

    with patch.object(sigil_saves, '_WRITE_AT_FN', record):
        put(image, GAME, unit(GAME, {'slot/data': b'progress'}))
    assert any(offset > 0 and size > 0 for offset, size in writes)
    assert image.stat().st_size == original

    # A failed write must reach Python as SIGIL_ERR_IO. Reject the first
    # callback so even the target game's previous data must be unchanged.
    with patch.object(sigil_saves, '_WRITE_AT_FN', lambda fn: callback(lambda *_: -1)):
        try:
            put(image, GAME, unit(GAME, {'slot/data': b'replacement'}))
        except sigil_saves.SigilError as exc:
            assert exc.code == -2
        else:
            raise AssertionError('a rejected write_at was reported as a success')
    assert files(image, GAME)['slot/data'] == b'progress'
    assert files(image, OTHER)['slot/data'] == b'keep'
    print(f'PASS: Sigil V2 issued {len(writes)} write_at calls and propagated an I/O error')


def manager(tmp, system, disc, cores=None):
    m = wii.manager(tmp / 'saves', disc)
    m.get_games = lambda: [{'rom_id': 7, 'platform_slug': 'xbox', 'is_downloaded': True,
                            'local_path': str(disc)}]
    m.retroarch.bios_manager = type('B', (), {'system_dir': system})()
    m.retroarch.get_available_cores = lambda: cores or {}
    return m


def empty_qcow2():
    """The header, refcount table and one refcount block of a v3 image."""
    c = 0x10000
    h = bytearray(4 * c)
    h[0:8] = b'QFI\xfb\0\0\0\x03'
    struct.pack_into('>I', h, 20, 16)
    struct.pack_into('>QI', h, 48, c, 1)
    struct.pack_into('>I', h, 96, 4)
    struct.pack_into('>Q', h, c, 2 * c)
    struct.pack_into('>4H', h, 2 * c, 1, 1, 1, 1)
    return bytes(h)


def main():
    if not sigil_saves.available():
        print("SKIP: sigil library not loaded")
        return 0
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        write_at_roundtrip(tmp)
        sync_core.cache_dir = lambda: tmp / 'cache'
        hdd = write(tmp / 'home' / 'hdd.img', b'x') or tmp / 'home' / 'hdd.img'
        toml = tmp / 'home' / '.var/app/net.retrodeck.retrodeck/config/xemu/xemu.toml'
        write(toml, f"[sys.files]\nbootrom_path = 'a'\nhdd_path = '{hdd}'\n".encode())
        check("standalone xemu's drive comes from its settings",
              xbox_saves.standalone_hdds(tmp / 'home'), [hdd])

        standalone = []
        xbox_saves.standalone_hdds = lambda home=None: list(standalone)
        xbox_saves.is_running = lambda: False
        disc = xbe(tmp / 'roms' / 'xbox' / 'default.xbe', GAME)
        system = tmp / 'system'
        image = drive(xbox_saves.core_hdd(system))
        put(image, OTHER, unit(OTHER, {'0001/save.bin': b'other game'}))

        # ── which drive the core opens ────────────────────────────────
        check('the core makes its drive in its own folder',
              xbox_saves.core_hdd(tmp / 'a'), tmp / 'a' / 'xemu' / 'xbox_hdd.qcow2')
        write(tmp / 'a' / 'xbox_hdd.qcow2', b'x')
        check('a drive beside the BIOS files is used when it is the only one',
              xbox_saves.core_hdd(tmp / 'a'), tmp / 'a' / 'xbox_hdd.qcow2')
        write(tmp / 'a' / 'xemu' / 'xbox_hdd.qcow2', b'x')
        check('the core prefers the one in its own folder',
              xbox_saves.core_hdd(tmp / 'a'), tmp / 'a' / 'xemu' / 'xbox_hdd.qcow2')

        # ── what counts as a save ─────────────────────────────────────
        put(image, GAME, unit(GAME, {}))
        check('icons from a first start are not a save',
              manager(tmp, system, disc)._folder_inventory_entries(), [])
        put(image, GAME, unit(GAME, {'ABCDEF012345/save.dat': b'progress'}))
        m = manager(tmp, system, disc)
        rows = m._folder_inventory_entries()
        check('one autosave.zip for the game',
              [(r['rom_id'], r['slot'], r['_upload_name'], r['emulator']) for r in rows],
              [(7, 'autosave', 'autosave.zip', 'xemu')])
        check('dated by the save, not by the drive',
              [r['updated_at'][:16] for r in rows], ['2026-01-02T03:04'])
        names = sorted(zipfile.ZipFile(rows[0]['_path']).namelist()) if rows else []
        check('the unit is this game only', names,
              sorted([f'{GAME}/{n}' for n in ICONS]
                     + [f'{GAME}/ABCDEF012345/save.dat']))
        check('an Xbox zip is a packed save',
              m.is_packed_save_op({'rom_id': 7, 'file_name': 'autosave.zip'}), True)
        m = manager(tmp, system, disc)
        m.is_retroarch_running = lambda: True
        check('nothing is read while the drive is open', m._folder_inventory_entries(), [])

        # ── restore through the real background sync ──────────────────
        standalone.append(drive(tmp / 'bios' / 'xbox_hdd.qcow2'))
        newer = tmp / 'newer.zip'
        newer.write_bytes(unit(GAME, {'ABCDEF012345/save.dat': b'newer' * 9000}))
        summary = wii.run_download(manager(tmp, system, disc), 7, newer)
        check('restored', summary.get('downloaded'), 1)
        for where, hdd in (('core', image), ('standalone', standalone[0])):
            check(f'the {where} drive holds the server\'s save',
                  files(hdd, GAME).get('ABCDEF012345/save.dat'), b'newer' * 9000)
        check('another game is untouched', files(image, OTHER).get('0001/save.bin'),
              b'other game')
        check('the replaced save is kept as a backup',
              len(list((tmp / 'cache' / 'save_backups' / 'xbox').rglob(f'{GAME}-*.zip'))), 1)
        standalone.clear()

        # ── a zip from Argosy, on a drive that also holds title data ──
        both = io.BytesIO(unit(GAME, {'ABCDEF012345/save.dat': b'old'}))
        with zipfile.ZipFile(both, 'a') as z:
            z.writestr(f'TDATA/{GAME}/dlc.bin', b'title data')
        put(image, GAME, both.getvalue())
        rows = manager(tmp, system, disc)._folder_inventory_entries()
        check('title data is not uploaded', sorted(
            {n.split('/')[0] for n in zipfile.ZipFile(rows[0]['_path']).namelist()}), [GAME])
        argosy = tmp / 'argosy.zip'
        argosy.write_bytes(xbox_saves.to_server(
            unit(GAME, {'ABCDEF012345/save.dat': b'from Argosy'})))
        m = manager(tmp, system, disc)
        check('restored from Argosy', wii.run_download(m, 7, argosy).get('downloaded'), 1)
        on_drive = files(image, GAME)
        check('its save is on the drive', on_drive.get('ABCDEF012345/save.dat'), b'from Argosy')
        check('title data is still there', on_drive.get('dlc.bin'), b'title data')
        check('what came down reads back as the same save',
              [r['content_hash'] for r in manager(tmp, system, disc)._folder_inventory_entries()],
              [sync_core.RomMClient.compute_content_hash(argosy)])
        other = tmp / 'other.zip'
        other.write_bytes(xbox_saves.to_server(unit(OTHER, {'0001/save.bin': b'wrong'})))
        check('another game\'s zip is refused',
              wii.run_download(manager(tmp, system, disc), 7, other).get('downloaded'), 0)
        check('and changes nothing', files(image, OTHER).get('0001/save.bin'), b'other game')

        # ── a device that has never run the core ──────────────────────
        core = tmp / 'cores' / 'xemu_libretro.so'
        write(core, b'\x7fELF' + b'QFI\xfb junk' + b'\0' * 100 + empty_qcow2() + b'tail' * 99)
        check('the core\'s own drive is found in it', xbox_saves.bundled_hdd(core),
              empty_qcow2())
        check('no drive in a core without one', xbox_saves.bundled_hdd(disc), None)
        fresh = tmp / 'fresh'
        xbox_saves.create_core_hdd = lambda hdd, path: bool(
            path == str(core) and drive(Path(hdd)))
        wii.run_download(manager(tmp, fresh, disc, {'xemu': str(core)}), 7, newer)
        check('a first save lands on a new drive',
              files(xbox_saves.core_hdd(fresh), GAME).get('ABCDEF012345/save.dat'),
              b'newer' * 9000)
        summary = wii.run_download(manager(tmp, tmp / 'nothing', disc), 7, newer)
        check('no core and no drive: nothing is claimed', summary.get('downloaded'), 0)

    print()
    if FAILURES:
        print(f"{len(FAILURES)} FAILED: {', '.join(FAILURES)}")
        return 1
    print("all Xbox save checks passed")
    return 0


if __name__ == '__main__':
    sys.exit(main())
