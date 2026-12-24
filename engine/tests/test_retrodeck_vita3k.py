"""PS Vita on RetroDECK installs and runs games in its own Vita3K.

Run with `python3 engine/tests/test_retrodeck_vita3k.py`.
"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from romm_sync_engine import retrodeck_vita3k as rv, unit_channels  # noqa: E402
import test_retrodeck_xemu as base  # noqa: E402
import test_vita_saves as vita  # noqa: E402

check, FAILED = base.check, base.FAILED
GAME = vita.GAME

# Vita3K 4103 as measured: a path without "--" is ignored, and after installing
# it stays open at its library instead of starting the game.
FAKE = r'''#!/bin/bash
echo "$@" >>"$CALLS"
case $1 in
  --firmware) mkdir -p "$DATA/vs0/x" "$DATA/sa0/x";;
  --) if [ -n "$BROKEN" ]; then echo "[E] miniz error"; echo "Loaded stylesheet"; exit 0; fi
      mkdir -p "$DATA/ux0/app/PCSG00163"; echo x >"$DATA/ux0/app/PCSG00163/eboot.bin"
      echo "Game (App) [PCSG00163] installed successfully!"
      echo "Content installed, will auto-boot: PCSG00163"
      trap "" TERM; exec sleep 60;;
esac
'''


def main():
    tmp = Path(tempfile.mkdtemp())
    home = tmp / 'home'
    os.environ['HOME'] = str(home)
    rd = base.interface('flatpak run net.retrodeck.retrodeck')
    stock = base.interface('flatpak run org.libretro.RetroArch')
    bios = home / 'retrodeck/bios'
    (bios / 'vita3k').mkdir(parents=True)
    rd.bios_manager = type('B', (), {'system_dir': bios})()
    game = home / 'roms/psvita/Game (Japan).zip'
    vita.package(game)

    def launch(rom=game):
        return rd.build_launch_command(rom, 'PlayStation Vita', platform_slug='psvita')

    check('covers the Vita only', [rv.covers(n, s) for n, s in (
        ('PlayStation Vita', 'psvita'), ('x', 'vita'), ('PlayStation 3', 'ps3'),
        ('PlayStation Portable', 'psp'))], [True, True, False, False])
    binary = home / ('.local/share/flatpak/app/net.retrodeck.retrodeck/current/active/files'
                     '/retrodeck/components/vita3k/bin/Vita3K')
    binary.parent.mkdir(parents=True)
    binary.write_bytes(b'x')
    status = lambda ra: ra.standalone_emulator_status('PlayStation Vita', 'psvita').get('key')
    check('RetroDECK: its Vita3K; stock: a core', (status(rd), status(stock)), ('vita3k', None))
    check('resolves, so the firmware check runs',
          rd.describe_core_resolution('PlayStation Vita', 'psvita')['resolved_core'], 'vita3k')
    check('never set up: says so', 'Open RetroDECK' in launch()[1], True)

    data = home / 'retrodeck/storage/psvita/Vita3K'
    config = home / '.var/app/net.retrodeck.retrodeck/config/Vita3K/config.yml'
    config.parent.mkdir(parents=True)
    config.write_text('log-level: 0\npref-path: RETRODECKHOMEDIR/bios/Vita3K/\n')
    check('an unfilled setting is not a folder', rv.data_dir(), None)
    config.write_text(f'log-level: 0\npref-path: {data}/\n')
    data.mkdir(parents=True)
    check('its data folder', rv.data_dir(), data)

    (bios / 'PS3UPDAT.PUP').write_bytes(b'x')
    check('missing firmware is named', 'PSVUPDAT.PUP' in launch()[1], True)
    fonts, main_fw = bios / 'vita3k/fonts.pup', bios / 'vita3k/3.74.PUP'
    fonts.write_bytes(b'x')
    check('the fonts alone are not enough', launch()[0], None)
    with open(main_fw, 'wb') as f:
        f.truncate(rv._MAIN_SIZE + 1)
    cmd, err = launch()
    check('fonts first, then the console\'s own; not the PS3\'s',
          (err, cmd[-2:]), (None, [str(fonts), str(main_fw)]))
    (data / 'vs0/x').mkdir(parents=True)
    check('only the fonts are missing', rv._firmware_to_install(data, bios), [fonts])
    fonts.rename(tmp / 'fonts')
    check('no fonts here: the game still starts', rv._firmware_to_install(data, bios), [])
    (tmp / 'fonts').rename(fonts)
    (data / 'vs0/x').rmdir()

    # The setup script for real, on a Vita3K that behaves as the measured one.
    fake, calls = tmp / 'Vita3K', tmp / 'calls'
    fake.write_text(FAKE)
    fake.chmod(0o755)

    def play(broken=''):
        calls.write_text('')
        cmd = launch()[0]
        args = cmd[cmd.index('-c') + 1:]
        args[2] = str(fake)
        code = subprocess.run(['bash', '-c', *args], timeout=20, env={
            **os.environ, 'CALLS': str(calls), 'DATA': str(data), 'BROKEN': broken}).returncode
        return code, calls.read_text().splitlines()
    check('grants only the files it reads',
          [a for a in launch()[0] if a.startswith('--filesystem')],
          [f'--filesystem={f}:ro' for f in (game, fonts, main_fw)])
    code, ran = play(broken='1')
    check('a failed install starts nothing', (code, ran[-1]), (1, f'-- {game}'))
    check('and is tried again', rv.game_installed(data, GAME), False)
    check('installs, closes, starts', play(), (0, [f'-- {game}', f'-r {GAME}']))
    check('from then on it just starts',
          launch()[0][-3:], ['net.retrodeck.retrodeck', '-r', GAME])

    unpacked = home / 'roms/psvita/Other'
    vita.dump(unpacked / 'app/PCSB00001', 'PCSB00001')
    check('an unpacked game: its own folder', str(unpacked / 'app/PCSB00001') in launch(unpacked)[0], True)
    real, rv.shutil.disk_usage = rv.shutil.disk_usage, lambda p: type('U', (), {'free': 10})()
    try:
        check('no room: says so', 'Not enough space' in launch(unpacked)[1], True)
    finally:
        rv.shutil.disk_usage = real
    check('a package is refused', '.pkg' in launch(home / 'G.pkg')[1], True)
    (home / 'bad.zip').write_bytes(b'x')
    check('a broken file is refused', launch(home / 'bad.zip')[0], None)

    # Saves: RetroDECK links the folder to its own saves.
    saves = home / 'retrodeck/saves/psvita/vita3k'
    saves.mkdir(parents=True)
    (data / 'ux0/user/00').mkdir(parents=True)
    (data / 'ux0/user/00/savedata').symlink_to(saves)
    vita.write(saves / GAME / 'SAVE.bin', b'mine')
    m = vita.manager(tmp, game)
    m.retroarch.retroarch_executable = rd.retroarch_executable
    unit = unit_channels.VitaUnit(m, m._game_for_rom(7))
    running, rv.is_running = rv.is_running, lambda: False
    try:
        check('uploads as Vita3K, no core', unit.stamp(), ('vita3k', None))
        packed, _ = m._vita_collect(7)
        check('one save to sync', len(m._vita_units()), 1)
        rv.is_running = lambda: True
        check('none while it runs', (m._vita_units(), unit.busy()), ([], 'Vita3K'))
        rv.is_running = lambda: False
        (saves / GAME / 'SAVE.bin').write_bytes(b'other')
        m._restore_vita_save(7, packed, tmp / 'backups')
        check('restored through the link',
              ((saves / GAME / 'SAVE.bin').read_bytes(),
               (data / 'ux0/user/00/savedata').is_symlink()), (b'mine', True))
    finally:
        rv.is_running = running

    check('deleting takes the installed copy', rv.remove_installed(data, GAME), True)
    check('and only that', ((data / 'ux0/app' / GAME).exists(), (saves / GAME).exists()), (False, True))
    vita.write(data / 'ux0/app' / GAME / 'eboot.bin', b'x')
    check('never one installed by hand', (rv.remove_installed(data, GAME),
                                          rv.game_installed(data, GAME)), (False, True))
    print(f"\nFAILED: {', '.join(FAILED)}" if FAILED else '\nall passed')
    return 1 if FAILED else 0


if __name__ == '__main__':
    sys.exit(main())
