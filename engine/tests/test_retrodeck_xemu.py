"""Xbox on RetroDECK runs its own xemu; stock RetroArch keeps the core.

Run with `python3 engine/tests/test_retrodeck_xemu.py`.
"""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from romm_sync_engine import retrodeck_xemu as rx  # noqa: E402
from romm_sync_engine.sync_core import RetroArchInterface  # noqa: E402

FAILED = []


def check(name, got, want):
    ok = got == want
    print('ok  ' if ok else 'FAIL', name, '' if ok else f'\n   got  {got!r}\n   want {want!r}')
    if not ok:
        FAILED.append(name)


def interface(exe):
    ra = RetroArchInterface.__new__(RetroArchInterface)
    ra.retroarch_executable = exe
    ra.settings = None
    ra.get_available_cores = lambda: {}
    ra.get_core_override = lambda slug: ''
    ra.platform_core_map = {}
    ra._retrodeck_core_map_cache = {}
    ra.downloadable_cores_for_platform = lambda *a, **k: []
    return ra


def main():
    home = Path(tempfile.mkdtemp())
    os.environ['HOME'] = str(home)
    rd = interface('flatpak run net.retrodeck.retrodeck')
    stock = interface('flatpak run org.libretro.RetroArch')

    check('xbox by slug', rx.covers('Xbox', 'xbox'), True)
    for name, slug in (('Xbox 360', 'xbox360'), ('Xbox One', 'xboxone'), ('Wii', 'wii')):
        check(f'not {name}', rx.covers(name, slug), False)

    check('without its xemu: not installed',
          rd.standalone_emulator_status('Xbox', 'xbox')['installed'], False)
    files = home / ('.local/share/flatpak/app/net.retrodeck.retrodeck/current/active/files'
                    '/retrodeck/components/xemu')
    for rel in ('bin/xemu', 'rd_extras/xbox_hdd.qcow2'):
        (files / rel).parent.mkdir(parents=True, exist_ok=True)
        (files / rel).write_bytes(b'blank')
    check('RetroDECK: its xemu', rd.standalone_emulator_status('Xbox', 'xbox')['key'], 'xemu')
    check('stock RetroArch: a core', stock.standalone_emulator_status('Xbox', 'xbox'), {})
    info = rd.describe_core_resolution('Xbox', 'xbox')
    check('resolves, so the BIOS check runs', (info['resolved_core'], info['source']),
          ('xemu', 'standalone'))

    rom = home / 'retrodeck/roms/xbox/Black (USA).xiso.iso'
    cmd, err = rd.build_launch_command(rom, 'Xbox', platform_slug='xbox')
    check('RetroDECK never set up: says so', (cmd, 'Open RetroDECK' in err), (None, True))

    bios = home / 'retrodeck/bios'
    bios.mkdir(parents=True)
    toml = home / '.var/app/net.retrodeck.retrodeck/config/xemu/xemu.toml'
    toml.parent.mkdir(parents=True)
    eeprom = home / 'retrodeck/saves/xbox/xemu/xbox-eeprom.bin'
    toml.write_text(f"[sys.files]\nbootrom_path = '{bios}/mcpx_1.0.bin'\n"
                    f"flashrom_path = '{bios}/Complex.bin'\neeprom_path = '{eeprom}'\n"
                    f"hdd_path = '{bios}/xbox_hdd.qcow2'\n")
    (bios / 'mcpx_1.0.bin').write_bytes(b'boot')
    cmd, err = rd.build_launch_command(rom, 'Xbox', platform_slug='xbox')
    check('missing BIOS is named', (cmd, 'Complex_4627.bin' in err, 'mcpx' in err),
          (None, True, False))

    (bios / 'Complex_4627.bin').write_bytes(b'flash')
    cmd, err = rd.build_launch_command(rom, 'Xbox', platform_slug='xbox')
    check('launches', (err, cmd[:2], cmd[-3:]),
          (None, ['flatpak', 'run'], ['-full-screen', '-dvd_path', str(rom)]))
    check("RomM's BIOS under the name xemu opens", (bios / 'Complex.bin').read_bytes(), b'flash')
    check('drive and EEPROM folder ready',
          ((bios / 'xbox_hdd.qcow2').read_bytes(), eeprom.parent.is_dir()), (b'blank', True))

    (bios / 'Complex.bin').write_bytes(b'mine')
    (bios / 'xbox_hdd.qcow2').write_bytes(b'saves')
    rd.build_launch_command(rom, 'Xbox', platform_slug='xbox')
    check('existing files are left alone',
          ((bios / 'Complex.bin').read_bytes(), (bios / 'xbox_hdd.qcow2').read_bytes()),
          (b'mine', b'saves'))
    print(f"\nFAILED: {', '.join(FAILED)}" if FAILED else '\nall passed')
    return 1 if FAILED else 0


if __name__ == '__main__':
    sys.exit(main())
