"""PS3 on RetroDECK runs its own RPCS3; stock RetroArch keeps the core.

Run with `python3 engine/tests/test_retrodeck_rpcs3.py`.
"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from romm_sync_engine import proc_watch, retrodeck_rpcs3 as rr  # noqa: E402
import test_retrodeck_xemu as base  # noqa: E402

check, FAILED = base.check, base.FAILED


def main():
    home = Path(tempfile.mkdtemp())
    os.environ['HOME'] = str(home)
    rd = base.interface('flatpak run net.retrodeck.retrodeck')
    stock = base.interface('flatpak run org.libretro.RetroArch')
    bios = home / 'retrodeck/bios'
    bios.mkdir(parents=True)
    rd.bios_manager = type('B', (), {'system_dir': bios})()
    game = home / 'roms/ps3/Game'
    (game / 'PS3_GAME/USRDIR').mkdir(parents=True)
    (game / 'PS3_GAME/PARAM.SFO').write_bytes(b'x')

    def launch(rom=game, ra=rd):
        return ra.build_launch_command(rom, 'PlayStation 3', platform_slug='ps3')

    check('not the other PlayStations', [rr.covers(n, s) for n, s in (
        ('PlayStation', 'psx'), ('PlayStation 2', 'ps2'), ('PlayStation 4', 'ps4'))], [False] * 3)
    binary = home / ('.local/share/flatpak/app/net.retrodeck.retrodeck/current/active/files'
                     '/retrodeck/components/rpcs3/bin/rpcs3')
    binary.parent.mkdir(parents=True)
    binary.write_bytes(b'x')
    check('RetroDECK: its RPCS3',
          rd.standalone_emulator_status('PlayStation 3', 'ps3')['key'], 'rpcs3')
    check('RetroDECK: no standalone to pick instead',
          rd.standalone_options_for_platform('PlayStation 3', 'ps3'), [])
    check('stock RetroArch: a core',
          stock.standalone_emulator_status('PlayStation 3', 'ps3'), {})
    info = rd.describe_core_resolution('PlayStation 3', 'ps3')
    check('resolves, so the firmware check runs', info['resolved_core'], 'rpcs3')
    check('RetroDECK never set up: says so', 'Open RetroDECK' in launch()[1], True)

    data = home / 'retrodeck/storage/rpcs3'
    vfs = home / '.var/app/net.retrodeck.retrodeck/config/rpcs3/vfs.yml'
    vfs.parent.mkdir(parents=True)
    vfs.write_text(f'$(EmulatorDir): {data}/\n/dev_hdd0/: $(EmulatorDir)dev_hdd0/\n')
    check('missing firmware is named', 'PS3UPDAT.PUP' in launch()[1], True)

    (bios / 'PS3UPDAT.PUP').write_bytes(b'pup')
    calls, outcome, envs = [], [], []
    version = data / 'dev_flash/vsh/etc/version.txt'

    def run(cmd, **kw):
        calls.append((cmd, not proc_watch.is_rpcs3('rpcs3', cmd)))
        envs.append(kw['env'].get('LD_LIBRARY_PATH'))
        if outcome[0] != 'fails':
            version.parent.mkdir(parents=True, exist_ok=True)
            version.write_text('release:04.9300:')
        if outcome[0] == 'hangs':
            raise subprocess.TimeoutExpired(cmd, 1)
        return subprocess.CompletedProcess(cmd, 134)   # as it really ends
    os.environ['LD_LIBRARY_PATH'] = '/tmp/_MEIdecky'
    real, rr.prepare.__defaults__ = rr.prepare.__defaults__, (None, run, None)
    try:
        for how in ('fails', 'hangs'):
            outcome[:] = [how]
            check(f'an install that {how} is reported',
                  ('could not be installed' in launch()[1], version.exists()), (True, False))
        outcome[:] = ['works']
        calls.clear()
        cmd, err = launch()
        check('installs headless, out of the play watch\'s sight',
              [(c[-3:], hidden) for c, hidden in calls],
              [(['--headless', '--installfw', str(bios / 'PS3UPDAT.PUP')], True)])
        check('then boots the dump\'s folder', (err, cmd[-3:], f'--filesystem={game}:ro' in cmd),
              (None, ['--no-gui', '--fullscreen', str(game)], True))
        pads = [a for a in cmd if 'SteamVirtualGamepadInfo' in a]
        check('no pad setup yet: left alone', pads, [])
        setup = vfs.parent / 'input_configs/global/Default.yml'
        setup.parent.mkdir(parents=True)
        for device, renamed in (('Steam Deck Controller 1', True), ('DualSense 1', False)):
            setup.write_text(f'Player 1 Input:\n  Handler: SDL\n  Device: {device}\n')
            pads = [a for a in launch()[0] if 'SteamVirtualGamepadInfo' in a]
            check(f'pads renamed for "{device}": {renamed}', bool(pads), renamed)
            if pads:
                text = Path(pads[0].split('=', 2)[2]).read_text()
                check('every slot has the name', text.count('name=Steam Deck Controller\n'), 8)
                handles = [int(x[7:], 0) for x in text.splitlines() if x.startswith('handle=')]
                check('and a handle, or SDL ignores it', len([h for h in handles if h]), 8)
        check('once only', len(calls), 1)
        check("without Decky's own libraries", set(envs), {None})
        check('the watch sees the game itself', proc_watch.is_rpcs3('rpcs3', cmd), True)
    finally:
        rr.prepare.__defaults__ = real

    for ra in (rd, stock):
        check('a package is refused, not booted',
              (lambda r: (r[0], '.pkg' in r[1]))(launch(home / 'G.pkg', ra)), (None, True))
    print(f"\nFAILED: {', '.join(FAILED)}" if FAILED else '\nall passed')
    return 1 if FAILED else 0


if __name__ == '__main__':
    sys.exit(main())
