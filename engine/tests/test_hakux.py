"""Xbox on the hakuX-lr core: its folder drive syncs as xemu's image does.

Run with `python3 engine/tests/test_hakux.py`.

hakuX-lr keeps the Xbox drive as folders in RetroArch's save folder
(<saves>/<game's folder>/hdd/Partition1/UDATA/<title id>). Asserted here:

  * a save there uploads as <id>/, the same bytes-for-bytes unit xemu's gives;
  * icons from a first start are not a save, other games stay out;
  * a server zip lands there, also before the core's first start, with other
    games and title data untouched and the replaced save backed up;
  * a failed restore leaves the old save;
  * the drive's files are not taken for loose RetroArch saves;
  * the network option is turned off once, and a player's choice is kept;
  * without KVM the launch says so.
"""
import io
import os
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from romm_sync_engine import sigil_saves  # noqa: E402
from romm_sync_engine import sync_core  # noqa: E402
from romm_sync_engine import xbox_saves  # noqa: E402
import test_wii_saves as wii  # noqa: E402
import test_xbox_saves as xbox  # noqa: E402

check, write, FAILURES = wii.check, wii.write, wii.FAILURES
GAME, OTHER, ICONS = xbox.GAME, xbox.OTHER, xbox.ICONS
CORE = {'hakux-lr': '/cores/hakux-lr_libretro.so'}


def tree(folder):
    return {p.relative_to(folder).as_posix(): p.read_bytes()
            for p in Path(folder).rglob('*') if p.is_file()} if Path(folder).is_dir() else {}


def check_saves(tmp):
    sync_core.cache_dir = lambda: tmp / 'cache'
    xbox_saves.standalone_hdds = lambda home=None: []
    xbox_saves.is_running = lambda: False
    disc = xbox.xbe(tmp / 'roms' / 'xbox' / 'default.xbe', GAME)

    def manager(system=tmp / 'nosystem', cores=CORE):
        m = xbox.manager(tmp, system, disc, cores)
        m.retroarch.mode = 'content'
        return m
    hdd = manager()._xbox_folder_drive(7)
    check('the drive is in the folder RetroArch gives the game',
          hdd, tmp / 'saves' / 'xbox' / 'hdd')
    udata = hdd / 'Partition1' / 'UDATA'

    # ── the first save arrives before the core ever ran ───────────
    first = tmp / 'first.zip'
    first.write_bytes(xbox_saves.to_server(
        xbox.unit(GAME, {'ABCDEF012345/save.dat': b'from Argosy'})))
    check('not restored without the core',
          wii.run_download(manager(cores={}), 7, first).get('downloaded'), 0)
    check('restored with the core installed',
          wii.run_download(manager(), 7, first).get('downloaded'), 1)
    check('where the core reads it',
          tree(udata / GAME).get('ABCDEF012345/save.dat'), b'from Argosy')
    rows = manager()._folder_inventory_entries()
    check('it reads back as the same save', [r['content_hash'] for r in rows],
          [sync_core.RomMClient.compute_content_hash(first)])
    check('dated by the save', [r['updated_at'][:16] for r in rows], ['2026-01-02T03:04'])
    check('one autosave.zip', [(r['rom_id'], r['slot'], r['_upload_name']) for r in rows],
          [(7, 'autosave', 'autosave.zip')])

    # ── RetroArch still sorts another way until the first launch ──
    flat = xbox.manager(tmp / 'flat', tmp / 'nosystem', disc, CORE)
    flat.retroarch.mode = 'flat'
    wii.run_download(flat, 7, first)
    check('restored where the launch will make the core look',
          tree(tmp / 'flat' / 'saves' / 'xbox' / 'hdd/Partition1/UDATA' / GAME).get(
              'ABCDEF012345/save.dat'), b'from Argosy')

    # ── replacing a save ──────────────────────────────────────────
    write(udata / OTHER / '0001' / 'save.sav', b'other game')
    tdata = hdd / 'Partition1' / 'TDATA' / GAME / 'dlc.bin'
    write(tdata, b'title data')
    write(udata / GAME / 'OLDSLOT00000' / 'save.sav', b'old slot')
    names = zipfile.ZipFile(manager()._folder_inventory_entries()[0]['_path']).namelist()
    check('the unit is this game\'s saves only', {n.split('/')[0] for n in names}, {GAME})
    newer = tmp / 'newer.zip'
    newer.write_bytes(xbox_saves.to_server(xbox.unit(GAME, {'ABCDEF012345/save.dat': b'newer'})))
    check('restored', wii.run_download(manager(), 7, newer).get('downloaded'), 1)
    check('exactly the server\'s save', tree(udata / GAME),
          {**ICONS, 'ABCDEF012345/save.dat': b'newer'})
    check('another game is untouched', tree(udata / OTHER), {'0001/save.sav': b'other game'})
    check('title data is untouched', tdata.read_bytes(), b'title data')
    check('nothing left behind', sorted(p.name for p in hdd.iterdir()), ['Partition1'])
    check('the replaced save is backed up',
          len(list((tmp / 'cache' / 'save_backups' / 'xbox').rglob(f'{GAME}-*.zip'))), 1)

    # ── a zip that must not be written ────────────────────────────
    bad = io.BytesIO()
    with zipfile.ZipFile(bad, 'w') as z:
        z.writestr(f'UDATA/{GAME}/ok.dat', b'x')
        z.writestr(f'UDATA/{GAME}/../../../../escape', b'x')
    try:
        xbox_saves.restore_folder(bad.getvalue(), hdd, GAME)
        check('an unsafe name is refused', 'written', 'ValueError')
    except ValueError:
        check('an unsafe name leaves the old save', tree(udata / GAME),
              {**ICONS, 'ABCDEF012345/save.dat': b'newer'})

    # ── not a save, not readable now, not a loose file ────────────
    m = manager()
    m.is_retroarch_running = lambda: True
    check('nothing is read while RetroArch runs', m._folder_inventory_entries(), [])
    dirs = sync_core.RetroArchInterface._save_scan_dirs(tmp / 'saves')
    check('the save scan stays out of the drive', [d for d in dirs if 'hdd' in d.parts], [])
    handler = sync_core.SaveFileHandler(None, 'saves')
    check('nor does the watcher look in it',
          handler.is_save_file(udata / OTHER / '0001' / 'save.sav'), False)
    check('a normal save is still watched',
          handler.is_save_file(tmp / 'saves' / 'gba' / 'a.srm'), True)

    # ── both cores: the newest save goes up, a restore reaches both ─
    system = tmp / 'system'
    image = xbox.drive(xbox_saves.core_hdd(system))
    later = xbox.unit(GAME, {'ABCDEF012345/save.dat': b'played on xemu'})
    xbox.put(image, GAME, later)
    old = 1700000000
    for f in (udata / GAME).rglob('*'):
        os.utime(f, (old, old))
    row = manager(system)._folder_inventory_entries()[0]
    check('the newest of the two drives is the save',
          zipfile.ZipFile(row['_path']).read(f'{GAME}/ABCDEF012345/save.dat'), b'played on xemu')
    check('restored to both', wii.run_download(manager(system), 7, newer).get('downloaded'), 1)
    check('the image has it', xbox.files(image, GAME).get('ABCDEF012345/save.dat'), b'newer')
    check('the folder has it', tree(udata / GAME).get('ABCDEF012345/save.dat'), b'newer')

    for f in list((udata / GAME).rglob('*.dat')):
        f.unlink()
    check('icons alone are not a save', manager()._folder_inventory_entries(), [])


def check_options(tmp):
    ra = sync_core.RetroArchInterface.__new__(sync_core.RetroArchInterface)
    shared = 'false'
    ra.find_retroarch_config_dir = lambda: tmp
    ra.get_retroarch_config_setting = lambda key, default=None: (
        shared if key == 'global_core_options' else default)
    opt = tmp / 'config' / 'hakuX-lr' / 'hakuX-lr.opt'
    ra._ensure_hakux_network_off()
    check('network is off before the first start', opt.read_text(),
          'hakux_network = "disabled"\n')
    opt.write_text('hakux_network = "enabled"\n')
    ra._ensure_hakux_network_off()
    check('turned on by the player, it stays on', opt.read_text(),
          'hakux_network = "enabled"\n')
    shared = 'true'
    ra._ensure_hakux_network_off()
    check('one file for all cores: written there',
          (tmp / 'retroarch-core-options.cfg').read_text(), 'hakux_network = "disabled"\n')


def check_kvm():
    import platform
    ra = sync_core.RetroArchInterface
    machine, exists, access = platform.machine, os.path.exists, os.access
    try:
        platform.machine = lambda: 'x86_64'
        os.path.exists = lambda p: False if p == '/dev/kvm' else exists(p)
        check('no KVM is explained', 'KVM' in ra._hakux_blocker(), True)
        os.path.exists = lambda p: True if p == '/dev/kvm' else exists(p)
        os.access = lambda p, mode: False if p == '/dev/kvm' else access(p, mode)
        check('no permission is explained', '/dev/kvm' in ra._hakux_blocker(), True)
        os.access = lambda p, mode: True if p == '/dev/kvm' else access(p, mode)
        check('with KVM it launches', ra._hakux_blocker(), '')
        platform.machine = lambda: 'aarch64'
        os.path.exists = lambda p: False if p == '/dev/kvm' else exists(p)
        check('ARM needs no KVM', ra._hakux_blocker(), '')
    finally:
        platform.machine, os.path.exists, os.access = machine, exists, access


def main():
    with tempfile.TemporaryDirectory() as td:
        check_options(Path(td))
    check_kvm()
    if sigil_saves.available():
        with tempfile.TemporaryDirectory() as td:
            check_saves(Path(td))
    else:
        print("SKIP: sigil library not loaded")
    print()
    if FAILURES:
        print(f"{len(FAILURES)} FAILED: {', '.join(FAILURES)}")
        return 1
    print("all hakuX-lr checks passed")
    return 0


if __name__ == '__main__':
    sys.exit(main())
