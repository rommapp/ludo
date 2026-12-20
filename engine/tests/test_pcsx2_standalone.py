"""Standalone PCSX2 as an optional emulator for PS2, sharing RetroArch's card.

Run with `python3 engine/tests/test_pcsx2_standalone.py`.

PCSX2 is picked per platform in the core picker ([CoreOverrides] ps2 =
standalone:pcsx2) and, once picked, boots with a -gamecfg written by Ludo that
points slot 1 at the game's RetroArch memory card. What matters, and what this
checks:

* the card path PCSX2 builds (its MemoryCards folder + our relative name)
  lands on the RetroArch card, through symlinked folders as EmuDeck makes them;
* PCSX2's own cards and PCSX2.ini are never written;
* the user's own per-game settings survive the override;
* nothing changes for a PS2 platform that is not pinned.
"""

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from romm_sync_engine import pcsx2_standalone as p2  # noqa: E402
from romm_sync_engine import ps2_memcard, sync_core  # noqa: E402
from romm_sync_engine.sync_core import (  # noqa: E402
    OPTIONAL_STANDALONE_EMULATORS, RetroArchInterface, find_standalone_executable,
    standalone_emulator_for_platform, standalone_spec)

FAILED = []


def check(name, got, want):
    ok = got == want
    print('ok  ' if ok else 'FAIL', name, '' if ok else f'\n   got  {got!r}\n   want {want!r}')
    if not ok:
        FAILED.append(name)


def touch(path, data=b'x', exec_=False):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    if exec_:
        path.chmod(0o755)
    return path


def as_pcsx2_opens(folder, name):
    """The file PCSX2 opens for `name` in `folder`: Path::Combine, then the
    kernel resolving '..' through symlinks."""
    return Path(os.path.realpath(os.path.join(folder, name)))


class Settings:
    def __init__(self, values=None):
        self.values = dict(values or {})

    def get(self, sec, key, default=''):
        return self.values.get((sec, key), default)

    @property
    def config(self):
        out = {}
        for (sec, key), v in self.values.items():
            out.setdefault(sec, {})[key] = v
        return out


def test_platforms():
    for name, slug in (('PlayStation 2', 'ps2'), ('Sony PlayStation 2', None),
                       ('x', 'ps2'), ('Sony - PlayStation 2', 'ps2')):
        check(f'covers {name!r}/{slug!r}', p2.covers(name, slug), True)
    for name, slug in (('PlayStation', 'psx'), ('PlayStation 3', 'ps3'),
                       ('PlayStation Portable', 'psp'), ('x', 'ps20')):
        check(f'not {name!r}/{slug!r}', p2.covers(name, slug), False)
    # An option, never an owner: PS2 stays a core platform by default.
    check('PS2 has no owning standalone emulator',
          standalone_emulator_for_platform('PlayStation 2', 'ps2'), None)
    check('spec reachable for the build picker', standalone_spec('pcsx2')['name'], 'PCSX2')
    check('owners still reachable', standalone_spec('eden')['name'], 'Eden')
    check('unknown key', standalone_spec('nope'), None)


def test_folders_and_config(tmp):
    data = tmp / 'pcsx2data'
    # EmuDeck's shape: absolute folders, a key written twice.
    touch(data / 'inis' / 'PCSX2.ini', (
        "[Folders]\nSaveStates = /x/states\nSaveStates = sstates\n"
        f"Bios = {tmp}/emu/bios\nMemoryCards = {tmp}/emu/saves/pcsx2/saves\n"
        "Cheats = cheats\n[Filenames]\nBIOS = \n").encode())
    f = p2.folders(data)
    check('absolute MemoryCards kept', f['MemoryCards'], tmp / 'emu/saves/pcsx2/saves')
    check('absolute Bios kept', f['Bios'], tmp / 'emu/bios')
    check('unnamed GameSettings -> default under data dir', f['GameSettings'],
          data / 'gamesettings')
    rel = tmp / 'reldata'
    touch(rel / 'inis' / 'PCSX2.ini', b"[Folders]\nMemoryCards = cards\n")
    check('relative folder is under the data dir', p2.folders(rel)['MemoryCards'],
          rel / 'cards')
    check('no ini at all -> defaults', p2.folders(tmp / 'none')['Bios'],
          tmp / 'none' / 'bios')

    # The card lives in RetroArch's saves; PCSX2's memcards folder is a
    # symlink elsewhere (EmuDeck links its trees), which a lexical relpath
    # would get wrong.
    real_cards = tmp / 'emu' / 'saves' / 'pcsx2' / 'saves'
    real_cards.mkdir(parents=True)
    own_card = touch(real_cards / 'Mcd001.ps2', b'users own card')
    linked = tmp / 'linkdir'
    linked.mkdir()
    (linked / 'memcards').symlink_to(real_cards)
    card = touch(tmp / 'ra' / 'saves' / 'Game (Europe)' / 'Game (Europe).ps2', b'card')

    # The user's own settings for this game.
    gs = data / 'gamesettings'
    touch(gs / 'SLES-52725_1A2B3C4D.ini',
          b"[EmuCore/GS]\nupscale_multiplier = 3\n[MemoryCards]\nSlot1_Filename = Mine.ps2\n")
    touch(gs / 'SLUS-20001_00000000.ini', b"[EmuCore]\nx = 1\n")
    own = p2.user_game_settings(gs, 'SLES_527.25')
    check('user settings found by serial (ELF spelling)', own and own.name,
          'SLES-52725_1A2B3C4D.ini')
    check('PCSX2 spelling too', p2.user_game_settings(gs, 'SLES-52725').name,
          'SLES-52725_1A2B3C4D.ini')
    check('no serial, no file', p2.user_game_settings(gs, ''), None)
    touch(gs / 'SLES-52725_99999999.ini', b"")
    check('two revisions: neither is guessed', p2.user_game_settings(gs, 'SLES-52725'), None)
    (gs / 'SLES-52725_99999999.ini').unlink()

    out = tmp / 'out' / 'Game (Europe).ini'
    p2.write_game_config(out, card, linked / 'memcards', base_settings=own)
    cfg = p2._read_ini(out)
    name = cfg.get('MemoryCards', 'Slot1_Filename')
    check('slot 1 resolves to the RetroArch card through the symlink',
          as_pcsx2_opens(linked / 'memcards', name), card.resolve())
    check('slot 2 off, so no shared card catches the save',
          cfg.get('MemoryCards', 'Slot2_Enable'), 'false')
    check('no BIOS in the game config: PCSX2 loads it before reading it',
          cfg.has_section('Filenames'), False)
    check("user's per-game settings kept", cfg.get('EmuCore/GS', 'upscale_multiplier'), '3')
    check("key case kept (PCSX2 is case-sensitive)",
          'upscale_multiplier' in out.read_text() and 'Slot1_Filename' in out.read_text(),
          True)
    check("user's own card untouched", own_card.read_bytes(), b'users own card')
    check("user's settings file untouched",
          'Mine.ps2' in (gs / 'SLES-52725_1A2B3C4D.ini').read_text(), True)

    p2.write_game_config(out, card, real_cards)
    cfg = p2._read_ini(out)
    check('rewritten, not appended', cfg.has_option('EmuCore/GS', 'upscale_multiplier'), False)


def test_bios(tmp):
    rv = b'PS20230EC20080220'
    img = touch(tmp / 'ludo' / 'ps2-0230e.bin', rv + b'\0' * (p2.BIOS_SIZE - len(rv)))
    junk = touch(tmp / 'ludo' / 'notbios.bin', b'\0' * p2.BIOS_SIZE)
    check('real image recognised', p2.is_bios_image(img), True)
    check('4 MB of zeros is not a BIOS', p2.is_bios_image(junk), False)
    empty = tmp / 'pcsx2bios'
    check('missing folder has no BIOS', p2.has_bios(empty), False)
    check('copied when PCSX2 has none', p2.provide_bios(empty, [img, junk]), ['ps2-0230e.bin'])
    check('copy is identical', (empty / 'ps2-0230e.bin').read_bytes(), img.read_bytes())
    check('no temp file left', sorted(p.name for p in empty.iterdir()), ['ps2-0230e.bin'])
    check('second call: already has one, nothing copied', p2.provide_bios(empty, [img]), [])
    own = tmp / 'own'
    touch(own / 'ps2-0230e.bin', b'users file')   # same name, not a BIOS
    check('a file of the same name is never replaced', p2.provide_bios(own, [img]), [])
    check('...and keeps its bytes', (own / 'ps2-0230e.bin').read_bytes(), b'users file')


def test_discs(tmp):
    d = tmp / 'discs'
    a = touch(d / 'Game (Disc 1).chd', b'1' * 10)
    b = touch(d / 'Game (Disc 2).chd', b'2' * 20)
    m3u = touch(d / 'Game.m3u', b"#EXTM3U\nGame (Disc 1).chd\nGame (Disc 2).chd\n")
    check('m3u -> first disc it names', p2.disc_to_boot(m3u), a)
    check('folder -> largest image, never the playlist', p2.disc_to_boot(d), b)
    check('an image is itself', p2.disc_to_boot(a), a)
    bc = tmp / 'bincue'
    touch(bc / 'Game (Track 1).bin', b'1' * 50)
    cue = touch(bc / 'Game.cue', b'FILE "Game (Track 1).bin" BINARY\n')
    check('folder with a .cue -> the .cue, not its larger .bin', p2.disc_to_boot(bc), cue)
    broken = touch(tmp / 'broken.m3u', b"missing.iso\n")
    check('m3u naming nothing on disk is passed as-is', p2.disc_to_boot(broken), broken)


def test_command():
    check('AppImage argv',
          p2.command('/h/Applications/pcsx2-Qt.AppImage', '/r/-odd.iso', '/c/g.ini'),
          ['/h/Applications/pcsx2-Qt.AppImage', '-batch', '-nogui', '-fullscreen',
           '-gamecfg', '/c/g.ini', '--', '/r/-odd.iso'])
    check('flatpak argv grants each path once, card folder writable',
          p2.command('flatpak:net.pcsx2.PCSX2', '/r/g.iso', '/c/g.ini',
                     [('/r', 'ro'), ('/s', 'rw'), ('/c', 'ro'), ('/r', 'ro')]),
          ['flatpak', 'run', '--filesystem=/r:ro', '--filesystem=/s',
           '--filesystem=/c:ro', 'net.pcsx2.PCSX2', '-batch', '-nogui',
           '-fullscreen', '-gamecfg', '/c/g.ini', '--', '/r/g.iso'])
    check('no game config -> plain launch',
          p2.command('/x/pcsx2', '/r/g.iso', None),
          ['/x/pcsx2', '-batch', '-nogui', '-fullscreen', '--', '/r/g.iso'])


def test_data_dir(tmp):
    home = tmp / 'h'
    (home / '.config').mkdir(parents=True)
    os.environ['HOME'] = str(home)
    os.environ.pop('XDG_CONFIG_HOME', None)
    check('native default', p2.data_dir('/x/pcsx2-qt'), home / '.config' / 'PCSX2')
    (home / 'PCSX2').mkdir()
    check('legacy ~/PCSX2 when the XDG one is absent', p2.data_dir('/x/pcsx2-qt'),
          home / 'PCSX2')
    (home / '.config' / 'PCSX2').mkdir()
    check('XDG one wins once it exists', p2.data_dir('/x/pcsx2-qt'),
          home / '.config' / 'PCSX2')
    check('flatpak', p2.data_dir('flatpak:net.pcsx2.PCSX2'),
          home / '.var/app/net.pcsx2.PCSX2/config/PCSX2')


def test_pinning_and_launch(tmp):
    home = tmp / 'home'
    home.mkdir()
    os.environ['HOME'] = str(home)
    os.environ['XDG_CONFIG_HOME'] = str(home / '.config')
    sync_core.flatpak_app_installed = lambda app: False
    sync_core.shutil.which = lambda n: None
    real_cache = sync_core.cache_dir
    sync_core.cache_dir = lambda: home / '.config' / 'ludo' / 'cache'

    spec = OPTIONAL_STANDALONE_EMULATORS['pcsx2']
    check('nothing installed', find_standalone_executable('pcsx2', spec), '')
    app = touch(home / 'Applications' / 'pcsx2-Qt.AppImage', exec_=True)
    check("EmuDeck's AppImage found", find_standalone_executable('pcsx2', spec), str(app))

    ra = RetroArchInterface.__new__(RetroArchInterface)
    ra.retroarch_executable = '/usr/bin/retroarch'
    ra.settings = Settings()
    check('not pinned: PS2 stays on its core',
          ra.standalone_emulator_status('PlayStation 2', 'ps2'), {})
    check('picker offers PCSX2 for PS2',
          ra.standalone_options_for_platform('PlayStation 2', 'ps2'),
          [{'value': 'standalone:pcsx2', 'key': 'pcsx2', 'name': 'PCSX2',
            'installed': True}])
    check('...and not for PS1', ra.standalone_options_for_platform('PlayStation', 'psx'), [])
    listed = {e['key']: e for e in ra.standalone_emulators_status()}
    check('listed for the Emulators page, optional, inactive',
          (listed['pcsx2']['optional'], listed['pcsx2']['active']), (True, False))
    check('owners stay active', (listed['eden']['optional'], listed['eden']['active']),
          (False, True))

    ra.settings = Settings({('CoreOverrides', 'ps2'): 'standalone:pcsx2'})
    got = ra.standalone_emulator_status('PlayStation 2', 'ps2')
    check('pinned: PCSX2 runs PS2', (got.get('key'), got.get('optional')), ('pcsx2', True))
    check('pinned status is active',
          {e['key']: e for e in ra.standalone_emulators_status()}['pcsx2']['active'], True)
    check('a pin on PS2 says nothing about PS1',
          ra.standalone_emulator_status('PlayStation', 'psx'), {})
    app.unlink()
    check('pinned but uninstalled: back to the core',
          ra.standalone_emulator_status('PlayStation 2', 'ps2'), {})
    app = touch(home / 'Applications' / 'pcsx2-Qt.AppImage', exec_=True)

    # --- end to end: the argv and the config it points at ------------------
    pdata = home / '.config' / 'PCSX2'
    emucards = home / 'Emulation' / 'saves' / 'pcsx2' / 'saves'
    shared = touch(emucards / 'Mcd001.ps2', b'shared card')
    touch(pdata / 'inis' / 'PCSX2.ini',
          f"[Folders]\nMemoryCards = {emucards}\nBios = {home}/Emulation/bios\n".encode())
    ini_before = (pdata / 'inis' / 'PCSX2.ini').read_bytes()
    saves = home / 'Emulation' / 'saves' / 'retroarch' / 'saves'
    saves.mkdir(parents=True)
    ra.save_dirs = {'saves': str(saves)}
    ra.get_save_subdir_mode = lambda kind: 'content'

    class BM:
        system_dir = str(home / 'Emulation' / 'bios')
    ra.bios_manager = BM()
    rom_dir = home / 'Ludo' / 'roms' / 'ps2' / 'Need for Speed (Europe)'
    iso = touch(rom_dir / 'Need for Speed (Europe).iso', b'\0' * 64)
    # A PAL and an NTSC BIOS: the disc's region picks.
    for fname, rv in (('ps2-0230a.bin', b'PS20230AC20080220'), ('ps2-0230e.bin', b'PS20230EC20080220')):
        touch(home / 'Emulation' / 'bios' / 'pcsx2' / 'bios' / fname,
              rv + b'\0' * (4 * 1024 * 1024 - len(rv)))

    # PCSX2's own Bios folder is ~/Emulation/bios (EmuDeck's), and it already
    # holds a BIOS at its top level, the only level PCSX2 scans.
    rv = b'PS20200EC20040614'
    touch(home / 'Emulation' / 'bios' / 'PS2 Bios 30004R V6 Pal.bin',
          rv + b'\0' * (4 * 1024 * 1024 - len(rv)))

    cmd = ra.build_pcsx2_launch_command(iso, str(app))
    check('argv shape', cmd[:5] + cmd[-2:],
          [str(app), '-batch', '-nogui', '-fullscreen', '-gamecfg', '--', str(iso)])
    gamecfg = Path(cmd[5])
    card = saves / 'Need for Speed (Europe)' / 'Need for Speed (Europe).ps2'
    check('config in the profile cache', gamecfg.parent,
          home / '.config' / 'ludo' / 'cache' / 'pcsx2')
    check('the RetroArch card was created, as LRPS2 formats one',
          card.is_file() and len(card.read_bytes()) == len(ps2_memcard.format_card()), True)
    cfg = p2._read_ini(gamecfg)
    check('PCSX2 opens the RetroArch card',
          as_pcsx2_opens(emucards, cfg.get('MemoryCards', 'Slot1_Filename')),
          card.resolve())
    check("PCSX2.ini not written", (pdata / 'inis' / 'PCSX2.ini').read_bytes(), ini_before)
    check("shared card not written", shared.read_bytes(), b'shared card')

    # An existing card is never reformatted.
    card.write_bytes(b'progress')
    ra.build_pcsx2_launch_command(iso, str(app))
    check('existing card kept', card.read_bytes(), b'progress')

    # PCSX2's Bios folder already had one (the setup above): left alone.
    check("PCSX2's BIOS folder untouched when it has a BIOS",
          sorted(p.name for p in (home / 'Emulation' / 'bios').iterdir()),
          ['PS2 Bios 30004R V6 Pal.bin', 'pcsx2'])

    # The full path through build_launch_command, as both launchers call it.
    cmd2, err = ra.build_launch_command(iso, 'PlayStation 2', platform_slug='ps2')
    check('build_launch_command routes a pinned PS2 to PCSX2',
          (err, cmd2 and cmd2[0]), (None, str(app)))

    # Flatpak: the ROM, the card folder and the config are granted.
    fcmd = ra.build_pcsx2_launch_command(iso, 'flatpak:net.pcsx2.PCSX2')
    grants = [a for a in fcmd if a.startswith('--filesystem=')]
    check('flatpak grants rom ro, card folder rw, config ro', grants,
          [f'--filesystem={rom_dir}:ro', f'--filesystem={card.parent}',
           f'--filesystem={gamecfg.parent}:ro'])
    fbios = home / '.var/app/net.pcsx2.PCSX2/config/PCSX2/bios'
    check("an empty flatpak PCSX2 gets Ludo's BIOS images copied in",
          sorted(p.name for p in fbios.iterdir()),
          ['PS2 Bios 30004R V6 Pal.bin', 'ps2-0230a.bin', 'ps2-0230e.bin'])
    check('...as real files the sandbox can read', (fbios / 'ps2-0230e.bin').is_symlink(), False)

    # No RetroArch save folder: launch anyway, on PCSX2's own settings.
    ra.save_dirs = {}
    cmd3 = ra.build_pcsx2_launch_command(iso, str(app))
    check('no save folder -> plain launch', '-gamecfg' in cmd3, False)
    sync_core.cache_dir = real_cache


def main():
    old_home = os.environ.get('HOME', '')
    old_xdg = os.environ.get('XDG_CONFIG_HOME')
    try:
        test_platforms()
        test_command()
        with tempfile.TemporaryDirectory() as t:
            test_folders_and_config(Path(t))
        with tempfile.TemporaryDirectory() as t:
            test_bios(Path(t))
        with tempfile.TemporaryDirectory() as t:
            test_discs(Path(t))
        with tempfile.TemporaryDirectory() as t:
            test_data_dir(Path(t))
        with tempfile.TemporaryDirectory() as t:
            test_pinning_and_launch(Path(t))
    finally:
        os.environ['HOME'] = old_home
        if old_xdg is None:
            os.environ.pop('XDG_CONFIG_HOME', None)
        else:
            os.environ['XDG_CONFIG_HOME'] = old_xdg
    if FAILED:
        print(f"\n{len(FAILED)} FAILED: {', '.join(FAILED)}")
        return 1
    print("\nall passed")
    return 0


if __name__ == '__main__':
    sys.exit(main())
