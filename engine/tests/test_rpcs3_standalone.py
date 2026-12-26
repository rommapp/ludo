"""Standalone RPCS3 for PS3: which builds, where its drives are, what is launched.

Run with `python3 engine/tests/test_rpcs3_standalone.py`.
"""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from romm_sync_engine import (emulator_build, rpcs3_common, rpcs3_standalone as r3,  # noqa: E402
                              sync_core)
from romm_sync_engine.bios_manager import BiosManager  # noqa: E402
from romm_sync_engine.sync_core import RetroArchInterface  # noqa: E402
import test_pcsx2_standalone as ps2  # noqa: E402

check, touch, FAILURES = ps2.check, ps2.touch, ps2.FAILED
NEW = b'..installpkg..Cannot install invalid package: ..'
OLD = b'..installpkg..'


def interface(exe=None, pins=None, cores=()):
    ra = RetroArchInterface.__new__(RetroArchInterface)
    ra.cores_dir = None
    ra.core_download_support = lambda: {'available': False}
    ra.retroarch_executable = exe
    ra.settings = ps2.Settings(pins or {})
    ra.bios_manager = None
    ra.flatpak_app_installed = lambda app: False
    ra._flatpak_installed_cache = {}
    ra._is_retrodeck_cache = None
    ra._retrodeck_core_map_cache = {}
    ra.platform_core_map = {}
    ra.save_dirs = {}
    ra.get_available_cores = lambda: {c: c for c in cores}
    ra.downloadable_cores_for_platform = lambda *a, **k: []
    return ra


def home_in(tmp):
    home = tmp / 'home'
    (home / '.config').mkdir(parents=True)
    os.environ['HOME'] = str(home)
    os.environ['XDG_CONFIG_HOME'] = str(home / '.config')
    sync_core.flatpak_app_installed = lambda app: False
    sync_core.shutil.which = lambda n: None
    return home


def test_covers():
    for name, slug, want in (('PlayStation 3', 'ps3', True), ('Sony - PlayStation 3', None, True),
                             (None, 'ps3', True), ('', 'playstation-3', True),
                             ('CP System III', 'cps3', False), ('PlayStation', 'psx', False),
                             ('PlayStation 2', 'ps2', False), ('PlayStation 4', 'ps4', False)):
        check(f'covers {name!r} {slug!r}', r3.covers(name, slug), want)


def test_drives(tmp):
    """vfs.yml as RPCS3 reads it."""
    cfg = tmp / 'my cfg'
    cfg.mkdir()

    def hdd0(text):
        (cfg / 'vfs.yml').write_text(text, encoding='utf-8')
        return str(rpcs3_common.drive(cfg, 'dev_hdd0'))
    check('no vfs.yml', str(rpcs3_common.drive(cfg, 'dev_hdd0')), f'{cfg}/dev_hdd0')
    check('empty file', hdd0(''), f'{cfg}/dev_hdd0')
    check('as RPCS3 writes it', hdd0('$(EmulatorDir): ""\n/dev_hdd0/: $(EmulatorDir)dev_hdd0/\n'),
          f'{cfg}/dev_hdd0')
    check('an empty entry is the default', hdd0('/dev_hdd0/: ""\n'), f'{cfg}/dev_hdd0')
    check('moved, as EmuDeck does', hdd0(
        '$(EmulatorDir): ""\n/dev_hdd0/: /sd/Emu lation/dev_hdd0/\n/dev_hdd1/: x\n'),
        '/sd/Emu lation/dev_hdd0')
    check('the emulator folder moved, no slash at its end',
          hdd0('$(EmulatorDir): /sd/r\n/dev_hdd0/: $(EmulatorDir)dev_hdd0/\n'), '/sd/r/dev_hdd0')
    check('double quotes', hdd0('/dev_hdd0/: "/sd/a: b/\\"hdd\\"/"\n'), '/sd/a: b/"hdd"')
    check('single quotes', hdd0("/dev_hdd0/: '/sd/l''ami/'\n"), "/sd/l'ami")
    check('another folder name', hdd0('/dev_hdd0/: /sd/ps3 disk/\r\n'), '/sd/ps3 disk')
    check('each drive on its own', str(rpcs3_common.drive(cfg, 'dev_flash')), f'{cfg}/dev_flash')


def test_config_dir(tmp):
    home = home_in(tmp)
    app = touch(home / 'Applications/rpcs3.AppImage', NEW, exec_=True)
    check('AppImage', r3.config_dir(app), home / '.config/rpcs3')
    check('flatpak', r3.config_dir('flatpak:net.rpcs3.RPCS3'),
          home / '.var/app/net.rpcs3.RPCS3/config/rpcs3')
    (app.parent / 'portable').mkdir()
    check('portable, beside the AppImage', r3.config_dir(app), app.parent / 'portable')


def test_choice_and_launch(tmp):
    home = home_in(tmp)
    apps = home / 'Applications'
    old = touch(apps / 'rpcs3-old.AppImage', OLD, exec_=True)
    pin = {('CoreOverrides', 'ps3'): 'standalone:rpcs3'}
    ra = interface('/usr/bin/retroarch', cores=('rpcs3',))

    def option():
        return [(o['key'], o['installed'], o['supported'])
                for o in ra.standalone_options_for_platform('PlayStation 3', 'ps3')]
    check('too old: said, not offered', option(), [('rpcs3', True, False)])
    ra.settings = ps2.Settings(pin)
    check('pinned but too old: the core', ra.standalone_emulator_status('PlayStation 3', 'ps3'), {})
    new = touch(apps / 'rpcs3.AppImage', NEW, exec_=True)
    ra.settings = ps2.Settings()
    check('a usable build beside it', option(), [('rpcs3', True, True)])
    check('not pinned: the core', ra.standalone_emulator_status('PlayStation 3', 'ps3'), {})
    check('...and not in use', ra.rpcs3_in_use(), '')
    check('...its drive is known', ra.rpcs3_drive(), (home / '.config/rpcs3/dev_hdd0', False))
    check('RetroDECK leaves another RPCS3 alone',
          interface('flatpak run net.retrodeck.retrodeck').rpcs3_drive(), (None, False))
    check('not for the PS2', [o['key'] for o in
                              ra.standalone_options_for_platform('PlayStation 2', 'ps2')
                              if o['key'] == 'rpcs3'], [])
    ra.settings = ps2.Settings(pin)
    drive = home / '.config/rpcs3/dev_hdd0'
    check('pinned', (ra.rpcs3_in_use(), ra.rpcs3_drive()), (str(new), (drive, True)))
    info = ra.describe_core_resolution('PlayStation 3', 'ps3')
    check('the core page says so', (info['resolved_core'], info['source']), ('RPCS3', 'standalone'))

    game = home / 'roms/ps3/Game'
    touch(game / 'PS3_GAME/PARAM.SFO', b'x')
    touch(game / 'PS3_DISC.SFB', b'x')
    bios = home / 'bios'

    class BM:
        system_dir = str(bios)
    ra.bios_manager = BM()

    def launch(rom=game):
        return ra.build_launch_command(rom, 'PlayStation 3', platform_slug='ps3')
    check('no firmware: named', 'PS3UPDAT.PUP' in (launch()[1] or ''), True)
    pup = touch(bios / 'PS3UPDAT.PUP', b'pup')
    version = home / '.config/rpcs3/dev_flash/vsh/etc/version.txt'
    calls = []

    def run(cmd, **kw):
        calls.append(cmd)
        touch(version, b'release')
    real, r3.prepare.__defaults__ = r3.prepare.__defaults__, (run, None)
    try:
        want = [str(new), '--no-gui', '--fullscreen', str(game)]
        check('firmware first, then the game', launch(), (want, None))
        check('headless, and without a core dump', calls, [[
            'sh', '-c', 'ulimit -c 0; exec "$@"', 'sh', str(new), '--headless', '--installfw', str(pup)]])
        check('once', (launch(), len(calls)), ((want, None), 1))
    finally:
        r3.prepare.__defaults__ = real
    iso = touch(home / 'roms/ps3/B/B.iso', b'x')
    check('an image is given as it is', launch(iso.parent)[0][-1], str(iso))
    new.unlink()
    check('pinned, then removed: the core', ra.standalone_emulator_status('PlayStation 3', 'ps3'), {})
    old.unlink()
    check('...even with no build left', ra.standalone_emulator_status('PlayStation 3', 'ps3'), {})
    check('...nor a drive', ra.rpcs3_drive(), (None, False))


def test_flatpak_command(tmp):
    home = home_in(tmp)
    exe = 'flatpak:net.rpcs3.RPCS3'
    real_roots = emulator_build._FLATPAK_ROOTS
    emulator_build._FLATPAK_ROOTS = (str(tmp / 'fp'),)
    try:
        check('not installed', r3.usable(exe), False)
        touch(tmp / 'fp/app/net.rpcs3.RPCS3/current/active/files/bin/rpcs3', NEW)
        check('installed and recent', r3.usable(exe), True)
    finally:
        emulator_build._FLATPAK_ROOTS = real_roots
    disk = home / 'disk'
    disk.mkdir()
    link = home / '.var/app/net.rpcs3.RPCS3/config/rpcs3/dev_hdd0'
    link.parent.mkdir(parents=True)
    link.symlink_to(disk)
    game = home / 'G'
    game.mkdir()
    check('sees the game, and the drive wherever it really is', r3.command(exe, game),
          ['flatpak', 'run', f'--filesystem={game}:ro', f'--filesystem={disk}',
           'net.rpcs3.RPCS3', '--no-gui', '--fullscreen', str(game)])


def test_link(tmp):
    """Which two folders are linked."""
    home = home_in(tmp)
    touch(home / 'Applications/rpcs3.AppImage', NEW, exec_=True)
    system = home / 'bios'

    class BM:
        system_dir = str(system)
    core, own = system / 'rpcs3/dev_hdd0', home / '.config/rpcs3/dev_hdd0'
    pin = {('CoreOverrides', 'ps3'): 'standalone:rpcs3'}

    def sides(exe='/usr/bin/retroarch', pins=pin, cores=('rpcs3',)):
        ra = interface(exe, pins, cores)
        ra.bios_manager = BM()
        ra.emulator_process_running = lambda: False
        return ra, (ra.ps3_link().core, ra.ps3_link().own)
    check('both', sides()[1], (core, own))
    check('RPCS3 not picked: its folder is left alone', sides(pins={})[1], (core, None))
    check('no core and no folder of its own', sides(cores=())[1], (None, own))
    check('no RetroArch', sides(exe=None)[1], (None, own))
    check('a snap can not be given the folder', sides(exe='snap run retroarch')[1], (None, own))
    check('packages go where PS3 games run', [sides(pins=p, cores=c)[0].ps3_installer()[1:] for p, c in (
        (pin, ('rpcs3',)), ({}, ('rpcs3',)), ({}, ()))], [(own, ''), (core, ''), (own, '')])
    vfs = touch(core.parent / 'vfs.yml', f'/dev_hdd0/: {tmp}/sd/hdd/\n'.encode())
    check("...also when the core's vfs.yml moved it",
          (sides(pins={})[0].ps3_installer()[1], sides()[1][0]), (tmp / 'sd/hdd', tmp / 'sd/hdd'))
    vfs.unlink()
    check('RetroDECK is never linked',
          sides(exe='flatpak run net.retrodeck.retrodeck')[1], (None, None))
    ra, _ = sides(exe='flatpak run org.libretro.RetroArch')
    own.parent.mkdir(parents=True)
    check('linked', (ra.ps3_link().check(), core.resolve()), (None, own.resolve()))
    ra.rpcs3_in_use = lambda: 'flatpak:net.rpcs3.RPCS3'
    check('which of the two are flatpaks', ra.ps3_link().apps, ('org.libretro.RetroArch', 'net.rpcs3.RPCS3'))


def test_without_retroarch(tmp):
    """Each console finds its own emulator, whatever else is installed."""
    home = home_in(tmp)
    apps = home / 'Applications'

    def plays(ra):
        return [ra.standalone_emulator_status(n, s).get('key')
                for n, s in (('PlayStation 2', 'ps2'), ('PlayStation 3', 'ps3'))]

    def active(ra):
        return sorted(e['key'] for e in ra.standalone_emulators_status()
                      if e['optional'] and e['active'])
    ra = interface()
    check('neither', (plays(ra), ra.standalone_bios_dir()), ([None, None], ''))
    rpcs3 = touch(apps / 'rpcs3.AppImage', NEW, exec_=True)
    check('RPCS3 alone', (plays(ra), active(ra)), ([None, 'rpcs3'], ['rpcs3']))
    check('...with a BIOS folder for the firmware', BiosManager(ra, settings=ra.settings).system_dir,
          sync_core.library_dir() / 'bios')
    check('...and no PS2 save folder', ra.find_retroarch_dirs(), {})
    pcsx2 = touch(apps / 'pcsx2.AppImage', ps2.NEW_PCSX2, exec_=True)
    check('both', (plays(ra), active(ra)), (['pcsx2', 'rpcs3'], ['pcsx2', 'rpcs3']))
    ra.settings = ps2.Settings({('CoreOverrides', 'ps2'): 'standalone:pcsx2'})
    check('a pin on one leaves the other', plays(ra), ['pcsx2', 'rpcs3'])
    rpcs3.unlink()
    check('PCSX2 alone', (plays(ra), active(ra)), (['pcsx2', None], ['pcsx2']))
    rpcs3.write_bytes(NEW)
    pcsx2.unlink()
    ra.retroarch_executable = '/usr/bin/retroarch'
    ra.settings = ps2.Settings()
    check('RetroArch there: the cores', (plays(ra), active(ra)), ([None, None], []))


def main():
    test_covers()
    for test in (test_drives, test_config_dir, test_choice_and_launch, test_flatpak_command,
                 test_link, test_without_retroarch):
        with tempfile.TemporaryDirectory() as td:
            test(Path(td))
    print(f"\nFAILED: {', '.join(FAILURES)}" if FAILURES else '\nall passed')
    return 1 if FAILURES else 0


if __name__ == '__main__':
    sys.exit(main())
