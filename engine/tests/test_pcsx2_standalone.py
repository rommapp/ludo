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
* nothing changes for a PS2 platform that is not pinned;
* a PCSX2 without -gamecfg (before v2.9.80) is never offered nor launched;
* with saves sorted by core, PCSX2 opens the card the game already has;
* repeated keys in the user's settings (one "Enable =" per patch) survive;
* ARMSX2 is offered on ARM only, and shares the same card.
"""

import configparser
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from romm_sync_engine import pcsx2_standalone as p2  # noqa: E402
from romm_sync_engine import ps2_memcard, sync_core  # noqa: E402
from romm_sync_engine.bios_manager import BiosManager  # noqa: E402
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


# What a PCSX2 binary that knows -gamecfg holds (its -help line), and one
# that does not: v2.8.2 has every other option but this one.
NEW_PCSX2 = b'\x7fELF..  -gamecfg <file>: Overrides the game settings..'
OLD_PCSX2 = b'\x7fELF..  -statefile <filename>: Loads state..'


def read_ini(path):
    cfg = configparser.ConfigParser(strict=False, interpolation=None)
    cfg.optionxform = str
    cfg.read(path, encoding='utf-8')
    return cfg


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
    twice = tmp / 'twice'
    touch(twice / 'inis' / 'PCSX2.ini', b"[folders]\nmemorycards = a\nMemoryCards = b\n")
    check('a folder named twice: the first, in any case, as PCSX2 reads it',
          p2.folders(twice)['MemoryCards'], twice / 'a')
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
    cfg = read_ini(out)
    name = cfg.get('MemoryCards', 'Slot1_Filename')
    check('slot 1 resolves to the RetroArch card through the symlink',
          as_pcsx2_opens(linked / 'memcards', name), card.resolve())
    check('slot 2 off, so no shared card catches the save',
          cfg.get('MemoryCards', 'Slot2_Enable'), 'false')
    check('no BIOS in the game config: PCSX2 loads it before reading it',
          cfg.has_section('Filenames'), False)
    check("user's per-game settings kept", cfg.get('EmuCore/GS', 'upscale_multiplier'), '3')
    check("key case kept",
          'upscale_multiplier' in out.read_text() and 'Slot1_Filename' in out.read_text(),
          True)
    check("user's own card untouched", own_card.read_bytes(), b'users own card')
    check("user's settings file untouched",
          'Mine.ps2' in (gs / 'SLES-52725_1A2B3C4D.ini').read_text(), True)

    p2.write_game_config(out, card, real_cards)
    cfg = read_ini(out)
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
    data = touch(bc / 'Game (Track 1).bin', b'1' * 50)
    touch(bc / 'Game (Track 2).bin', b'2' * 90)
    cue = touch(bc / 'Game.cue', b'FILE "Game (Track 1).bin" BINARY\r\n  TRACK 01 MODE2/2352\r\n'
                                 b'FILE "Game (Track 2).bin" BINARY\r\n  TRACK 02 AUDIO\r\n')
    check('folder with a .cue -> its data track, not the larger one', p2.disc_to_boot(bc), data)
    check('.cue -> its data track', p2.disc_to_boot(cue), data)
    cues = touch(bc / 'Game.m3u', b'Game.cue\n')
    check('m3u of .cue -> the data track', p2.disc_to_boot(cues), data)
    old = touch(tmp / 'renamed' / 'New.cue', b'FILE Old.bin BINARY\n')
    check('.cue whose image is gone is passed as-is', p2.disc_to_boot(old), old)
    new = touch(tmp / 'renamed' / 'New.bin', b'1')
    check('renamed dump -> the .bin beside it', p2.disc_to_boot(old), new)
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
    app = touch(home / 'Applications' / 'pcsx2-Qt.AppImage', NEW_PCSX2, exec_=True)
    check("EmuDeck's AppImage found", find_standalone_executable('pcsx2', spec), str(app))

    ra = RetroArchInterface.__new__(RetroArchInterface)
    ra.cores_dir = None
    ra.core_download_support = lambda: {'available': False}
    ra.retroarch_executable = '/usr/bin/retroarch'
    ra.settings = Settings()
    check('not pinned: PS2 stays on its core',
          ra.standalone_emulator_status('PlayStation 2', 'ps2'), {})
    check('picker offers PCSX2 for PS2',
          ra.standalone_options_for_platform('PlayStation 2', 'ps2'),
          [{'value': 'standalone:pcsx2', 'key': 'pcsx2', 'name': 'PCSX2',
            'installed': True, 'supported': True, 'min_version': 'v2.9.80'}])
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
    app = touch(home / 'Applications' / 'pcsx2-Qt.AppImage', NEW_PCSX2, exec_=True)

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
    cfg = read_ini(gamecfg)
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

    # No save folder to be had: no card to point PCSX2 at, so no PCSX2 --
    # it would save on its own cards, which nothing syncs.
    ra.save_dirs = {}
    ra._standalone_ps2_saves_dir = lambda: None
    check('no save folder -> no PCSX2 launch',
          ra.build_pcsx2_launch_command(iso, str(app)), None)
    sync_core.cache_dir = real_cache


def test_gamecfg_support(tmp):
    """Only a PCSX2 that knows -gamecfg is usable, however it is installed."""
    new = touch(tmp / 'new' / 'pcsx2-qt', NEW_PCSX2)
    old = touch(tmp / 'old' / 'pcsx2-qt', OLD_PCSX2)
    check('a build with -gamecfg', p2.supports_gamecfg(str(new)), True)
    check('one without it', p2.supports_gamecfg(str(old)), False)
    check('nothing there', p2.supports_gamecfg(str(tmp / 'gone')), False)
    edge = touch(tmp / 'edge', b'\0' * ((1 << 20) - 4) + b'-gamecfg' + b'\0' * 8)
    check('found across two reads', p2.supports_gamecfg(str(edge)), True)
    old.write_bytes(NEW_PCSX2 + b'.')
    check('a build updated in place is read again', p2.supports_gamecfg(str(old)), True)

    # AppImages: a stand-in for the runtime's --appimage-extract.
    runs = []
    payload = {}

    def extract(argv, cwd, env, check, **kw):
        runs.append((argv[1:], 'LD_LIBRARY_PATH' in env))
        data = payload[Path(argv[0]).name]
        if data is None:
            raise p2.emulator_build.subprocess.TimeoutExpired(argv, 30)
        touch(Path(cwd) / 'squashfs-root' / 'usr' / 'bin' / 'pcsx2-qt', data)

    real_run, p2.emulator_build.subprocess.run = p2.emulator_build.subprocess.run, extract
    os.environ['LD_LIBRARY_PATH'] = '/tmp/_MEI'
    try:
        head = b'\x7fELF\x02\x01\x01\x00AI\x02'
        for name, data, want in (('new', NEW_PCSX2, True), ('old', OLD_PCSX2, False)):
            app = touch(tmp / f'{name}.AppImage', head + name.encode())
            payload[app.name] = data
            check(f'AppImage, {name} build', p2.supports_gamecfg(str(app)), want)
        check('only its binary is extracted, without our own libraries', runs[0],
              (['--appimage-extract', 'usr/bin/pcsx2-qt'], False))
        p2.supports_gamecfg(str(tmp / 'new.AppImage'))
        check('an answer is kept', len(runs), 2)
        slow = touch(tmp / 'slow.AppImage', head)
        payload[slow.name] = None
        check('a failed look is a no', p2.supports_gamecfg(str(slow)), False)
        payload[slow.name] = NEW_PCSX2
        check('...for that time only', p2.supports_gamecfg(str(slow)), True)
    finally:
        p2.emulator_build.subprocess.run = real_run
        del os.environ['LD_LIBRARY_PATH']

    # A flatpak as flatpak deploys it; ostree gives every file the same mtime.
    real_roots, p2.emulator_build._FLATPAK_ROOTS = p2.emulator_build._FLATPAK_ROOTS, (str(tmp / 'user'), str(tmp / 'sys'))
    try:
        app = tmp / 'sys' / 'app' / 'net.pcsx2.PCSX2'
        branch = app / 'x86_64' / 'stable'
        for commit, data in (('c1', OLD_PCSX2), ('c2', NEW_PCSX2)):
            os.utime(touch(branch / commit / 'files' / 'bin' / 'pcsx2-qt', data), (0, 0))
        (app / 'current').symlink_to('x86_64/stable')
        (branch / 'active').symlink_to('c1')
        check('flatpak without it', p2.supports_gamecfg('flatpak:net.pcsx2.PCSX2'), False)
        (branch / 'active').unlink()
        (branch / 'active').symlink_to('c2')
        check('flatpak updated to one with it',
              p2.supports_gamecfg('flatpak:net.pcsx2.PCSX2'), True)
        check('flatpak not installed', p2.supports_gamecfg('flatpak:org.example.No'), False)
    finally:
        p2.emulator_build._FLATPAK_ROOTS = real_roots


def test_usable_build_preferred(tmp):
    """A build too old for Ludo doesn't hide one that isn't; a pinned one is
    still the one used."""
    home = tmp / 'home'
    os.environ['HOME'] = str(home)
    apps = home / 'Applications'
    old = touch(apps / 'pcsx2-a.AppImage', OLD_PCSX2, exec_=True)
    new = touch(apps / 'pcsx2-b.AppImage', NEW_PCSX2, exec_=True)
    spec = standalone_spec('pcsx2')
    check('automatic: the usable build', find_standalone_executable('pcsx2', spec), str(new))
    check('...and the build picker marks that one',
          [b['path'] for b in sync_core.find_standalone_builds('pcsx2', spec) if b['current']],
          [str(new)])
    pin = Settings({('Emulators', 'pcsx2_path'): str(old)})
    check('the build the user chose stays chosen',
          find_standalone_executable('pcsx2', spec, pin), str(old))
    new.unlink()
    check('only an old one: still reported as installed',
          find_standalone_executable('pcsx2', spec), str(old))


def test_retrodeck(tmp):
    """RetroDECK's own PCSX2: used once it is new enough, unseen until then."""
    home = tmp / 'home'
    home.mkdir()
    os.environ['HOME'] = str(home)
    os.environ['XDG_CONFIG_HOME'] = str(home / '.config')
    sync_core.flatpak_app_installed = lambda app: app == 'net.retrodeck.retrodeck'
    sync_core.shutil.which = lambda n: None
    real_cache = sync_core.cache_dir
    sync_core.cache_dir = lambda: home / '.config' / 'ludo' / 'cache'
    spec = standalone_spec('pcsx2')
    rd = 'flatpak:net.retrodeck.retrodeck'
    ra = RetroArchInterface.__new__(RetroArchInterface)
    ra.cores_dir = None
    ra.core_download_support = lambda: {'available': False}
    ra.retroarch_executable = 'flatpak run net.retrodeck.retrodeck'
    ra.settings = Settings({('CoreOverrides', 'ps2'): 'standalone:pcsx2'})

    def seen():
        opts = ra.standalone_options_for_platform('PlayStation 2', 'ps2')
        return (find_standalone_executable('pcsx2', spec),
                [b['label'] for b in sync_core.find_standalone_builds('pcsx2', spec)],
                [(o['installed'], o['supported']) for o in opts],
                ra.standalone_emulator_status('PlayStation 2', 'ps2').get('key'))

    try:
        nothing = ('', [], [(False, False)], None)
        check('RetroDECK without a PCSX2', seen(), nothing)
        data = home / '.var/app/net.retrodeck.retrodeck/config/PCSX2'
        cards = home / 'retrodeck' / 'saves' / 'ps2' / 'pcsx2' / 'memcards'
        settings = (f"[Folders]\nBios = {home}/retrodeck/bios\n"
                    f"MemoryCards = {cards}\n").encode()
        touch(data / 'inis' / 'PCSX2.ini', settings)
        binary = touch(home / '.local/share/flatpak/app/net.retrodeck.retrodeck/current'
                       '/active/files/retrodeck/components/pcsx2/bin/pcsx2-qt', OLD_PCSX2)
        check("RetroDECK's 2.8.2: not shown anywhere, PS2 on its core", seen(), nothing)
        binary.write_bytes(NEW_PCSX2)
        check('RetroDECK updated it: offered, and the pin works', seen(),
              (rd, ['PCSX2 (RetroDECK)'], [(True, True)], 'pcsx2'))
        (data / 'inis' / 'PCSX2.ini').unlink()
        check('RetroDECK never opened: not yet', seen(), nothing)
        touch(data / 'inis' / 'PCSX2.ini', settings)

        app = touch(home / 'Applications' / 'pcsx2-Qt.AppImage', NEW_PCSX2, exec_=True)
        check("the user's own PCSX2 comes first",
              find_standalone_executable('pcsx2', spec), str(app))
        check("...and RetroDECK's can be chosen", find_standalone_executable(
            'pcsx2', spec, Settings({('Emulators', 'pcsx2_path'): rd})), rd)
        app.write_bytes(OLD_PCSX2)
        check("the user's is too old: RetroDECK's",
              find_standalone_executable('pcsx2', spec), rd)

        saves = home / 'retrodeck' / 'saves'
        ra.save_dirs = {'saves': str(saves)}
        ra.get_save_subdir_mode = lambda kind: 'content'

        class BM:
            system_dir = str(home / 'retrodeck' / 'bios')
        ra.bios_manager = BM()
        iso = touch(home / 'retrodeck' / 'roms' / 'ps2' / 'Game.iso', b'\0' * 64)
        cmd, err = ra.build_launch_command(iso, 'PlayStation 2', platform_slug='ps2')
        lib = '/app/retrodeck/components/pcsx2'
        gamecfg = home / '.config/ludo/cache/pcsx2/Game.ini'
        card = saves / 'ps2' / 'Game.ps2'
        check('its command', (err, cmd), (None, [
            'flatpak', 'run', f'--env=LD_LIBRARY_PATH={lib}/lib',
            f'--filesystem={iso.parent}:ro', f'--filesystem={card.parent}',
            f'--filesystem={gamecfg.parent}:ro', f'--command={lib}/bin/pcsx2-qt',
            'net.retrodeck.retrodeck', '-batch', '-nogui', '-fullscreen',
            '-gamecfg', str(gamecfg), '--', str(iso)]))
        check("it opens the synced card from RetroDECK's card folder",
              as_pcsx2_opens(cards, read_ini(gamecfg).get('MemoryCards', 'Slot1_Filename')),
              card.resolve())
        check("RetroDECK's settings not written",
              (data / 'inis' / 'PCSX2.ini').read_bytes(), settings)
    finally:
        sync_core.cache_dir = real_cache


def test_too_old_falls_back_to_core(tmp):
    """A pinned PCSX2 without -gamecfg: not offered, not launched; the core."""
    home = tmp / 'home'
    os.environ['HOME'] = str(home)
    os.environ['XDG_CONFIG_HOME'] = str(home / '.config')
    sync_core.flatpak_app_installed = lambda app: False
    sync_core.shutil.which = lambda n: None
    app = touch(home / 'Applications' / 'pcsx2-Qt.AppImage', OLD_PCSX2, exec_=True)
    ra = RetroArchInterface.__new__(RetroArchInterface)
    ra.cores_dir = None
    ra.core_download_support = lambda: {'available': False}
    ra.retroarch_executable = None
    ra.settings = Settings()
    opts = ra.standalone_options_for_platform('PlayStation 2', 'ps2')
    check('picker marks the old build unsupported',
          [(o['installed'], o['supported'], o['min_version']) for o in opts],
          [(True, False, 'v2.9.80')])
    ra.settings = Settings({('CoreOverrides', 'ps2'): 'standalone:pcsx2'})
    check('pinned, too old: PS2 stays on its core',
          ra.standalone_emulator_status('PlayStation 2', 'ps2'), {})
    check('...and the UI is told PCSX2 does not own PS2',
          {e['key']: e for e in ra.standalone_emulators_status()}['pcsx2']['active'],
          False)
    iso = touch(tmp / 'roms' / 'ps2' / 'Game.iso', b'\0' * 64)
    cmd, err = ra.build_launch_command(iso, 'PlayStation 2', platform_slug='ps2')
    check('launch goes to the core path, never to PCSX2 without -gamecfg',
          (cmd, err), (None, 'RetroArch executable not found'))
    # Updated to a build that has it: offered and launched again.
    app.write_bytes(NEW_PCSX2)
    check('updated build: PCSX2 runs PS2 again',
          ra.standalone_emulator_status('PlayStation 2', 'ps2').get('key'), 'pcsx2')


def test_launch_fallback_is_a_core_launch(tmp):
    """PCSX2 giving way to the core at launch is reported as the core."""
    ra = RetroArchInterface.__new__(RetroArchInterface)
    ra.cores_dir = None
    ra.core_download_support = lambda: {'available': False}
    ra.retroarch_executable = '/usr/bin/retroarch'
    ra.standalone_emulator_status = lambda *a: {
        'key': 'pcsx2', 'name': 'PCSX2', 'installed': True, 'optional': True}
    ra.build_launch_command = lambda *a, **k: (['sleep', '3', '-L', 'lrps2'], None)
    ra._host_subprocess_env = lambda: dict(os.environ)
    focused = []
    ra._focus_window_after_launch = lambda proc, match: (focused.append(match), proc)

    class Proc:
        pid, returncode = 1, None

        def __init__(self, *a, **k):
            pass

        def poll(self):
            return None

        def communicate(self):
            return '', ''

    import subprocess
    real_popen, subprocess.Popen = subprocess.Popen, Proc
    real_expect = sync_core.proc_watch.expect_launch
    sync_core.proc_watch.expect_launch = lambda pid: None
    try:
        got = ra.launch_game(Path('/r/Game.iso'), 'PlayStation 2', platform_slug='ps2')
    finally:
        subprocess.Popen = real_popen
        sync_core.proc_watch.expect_launch = real_expect
    check('RetroArch window focused, core named', (focused, got),
          (['retroarch'], (True, 'Launched Game.iso with lrps2 core')))


def test_card_folder_by_core(tmp):
    """Saves sorted by core: the folder that has the game's card, else the
    folder of the core Ludo would use."""
    saves = tmp / 'saves'
    ra = RetroArchInterface.__new__(RetroArchInterface)
    ra.cores_dir = None
    ra.core_download_support = lambda: {'available': False}
    ra.save_dirs = {'saves': str(saves)}
    ra.get_save_subdir_mode = lambda kind: 'core'
    rom = tmp / 'roms' / 'ps2' / 'Game (USA).iso'
    name = 'Game (USA).ps2'

    check('no folder yet, LRPS2 (the default core): LRPS2',
          ra._pcee2_card_home(rom, 'pcsx2'), saves / 'LRPS2' / name)
    check('PCEE2 is the core: PCEE2', ra._pcee2_card_home(rom, 'pcee2'),
          saves / 'PCEE2' / name)
    (saves / 'ParaLLEl PS2').mkdir(parents=True)
    check("LRPS2's buildbot build made its folder under its other name: that one",
          ra._pcee2_card_home(rom, 'pcsx2'), saves / 'ParaLLEl PS2' / name)

    (saves / 'PCEE2').mkdir()
    card = touch(saves / 'LRPS2' / name, b'progress')
    check("both folders, card in LRPS2: LRPS2's card, not a new one in PCEE2",
          ra._pcee2_card_home(rom, 'pcsx2'), card)
    check('...whichever core would be used', ra._pcee2_card_home(rom, 'pcee2'), card)
    newer = touch(saves / 'PCEE2' / name, b'later progress')
    os.utime(card, (1000, 1000))
    os.utime(newer, (2000, 2000))
    check('cards in two folders: the one written last', ra._pcee2_card_home(rom, 'pcsx2'),
          newer)

    # The core Ludo would use ignores the PCSX2 pin itself.
    ra.settings = Settings({('CoreOverrides', 'ps2'): 'standalone:pcsx2'})
    ra.retroarch_executable = '/usr/bin/retroarch'
    ra._retrodeck_core_for_slug = lambda slug, cores: None
    ra.platform_core_map = {}
    ra._info_cores_for_slug = lambda slug: []
    for cores, want in (({'pcee2': '/c/pcee2_libretro.so'}, 'pcee2'),
                        ({'pcsx2': '/c/pcsx2_libretro.so',
                          'pcee2': '/c/pcee2_libretro.so'}, 'pcsx2'),
                        ({}, 'pcsx2')):
        ra.get_available_cores = lambda cores=cores: dict(cores)
        check(f'core for a new card with {sorted(cores) or "no core"}: {want}',
              ra._ps2_core_for_card(rom, 'PlayStation 2', 'ps2'), want)


def test_end_to_end_core_sorting(tmp):
    """As PCSX2 is launched: it opens the card the cores already wrote."""
    home = tmp / 'home'
    os.environ['HOME'] = str(home)
    os.environ['XDG_CONFIG_HOME'] = str(home / '.config')
    real_cache = sync_core.cache_dir
    sync_core.cache_dir = lambda: home / 'cache'
    try:
        app = touch(home / 'Applications' / 'pcsx2-Qt.AppImage', NEW_PCSX2, exec_=True)
        memcards = home / '.config' / 'PCSX2' / 'memcards'
        memcards.mkdir(parents=True)
        saves = home / 'saves'
        card = touch(saves / 'LRPS2' / 'Game.ps2', b'progress')
        (saves / 'PCEE2').mkdir()
        ra = RetroArchInterface.__new__(RetroArchInterface)
        ra.cores_dir = None
        ra.core_download_support = lambda: {'available': False}
        ra.settings = Settings({('CoreOverrides', 'ps2'): 'standalone:pcsx2'})
        ra.save_dirs = {'saves': str(saves)}
        ra.get_save_subdir_mode = lambda kind: 'core'
        ra.get_available_cores = lambda: {'pcee2': '/c/pcee2_libretro.so'}
        ra._retrodeck_core_for_slug = lambda slug, cores: None
        ra.platform_core_map = {}
        ra._info_cores_for_slug = lambda slug: []
        ra._ps2_bios_images = lambda: []
        iso = touch(home / 'roms' / 'ps2' / 'Game.iso', b'\0' * 64)
        cmd = ra.build_pcsx2_launch_command(iso, str(app), 'PlayStation 2', 'ps2')
        cfg = read_ini(cmd[cmd.index('-gamecfg') + 1])
        check("PCSX2 opens LRPS2's card, though PCEE2's folder exists",
              as_pcsx2_opens(memcards, cfg.get('MemoryCards', 'Slot1_Filename')),
              card.resolve())
        check('no empty card made beside it', (saves / 'PCEE2' / 'Game.ps2').exists(), False)
        check('the card is untouched', card.read_bytes(), b'progress')
    finally:
        sync_core.cache_dir = real_cache


def test_repeated_keys_kept(tmp):
    """Every 'Enable =' line of [Patches] survives, as does the rest."""
    memcards = tmp / 'memcards'
    memcards.mkdir()
    card = touch(tmp / 'saves' / 'Game.ps2', b'card')
    own = touch(tmp / 'gs' / 'SLUS-20001_00000000.ini', (
        "[Patches]\nEnable = Widescreen 16:9\nEnable = 60 FPS\nEnable = No-Interlacing\n"
        "\n[EmuCore/GS]\nupscale_multiplier = 3\n").encode())
    out = p2.write_game_config(tmp / 'out' / 'Game.ini', card, memcards, base_settings=own)
    text = out.read_text()
    check('all three patches still enabled',
          [l for l in text.splitlines() if l.startswith('Enable')],
          ['Enable = Widescreen 16:9', 'Enable = 60 FPS', 'Enable = No-Interlacing'])
    check("the user's file is copied line for line, the card section added",
          text.startswith(own.read_text()), True)
    cfg = read_ini(out)
    check('slot 1 is the card', as_pcsx2_opens(memcards, cfg.get('MemoryCards', 'Slot1_Filename')),
          card.resolve())
    check('slot 2 off', cfg.get('MemoryCards', 'Slot2_Enable'), 'false')

    # Through the file, byte for byte: CRLF, and characters str.splitlines
    # would break a line at.
    raw = "[Patches]\r\nEnable = A\x0cB\u2028C\r\nEnable = D\r\n".encode()
    own.write_bytes(raw)
    p2.write_game_config(out, card, memcards, base_settings=own)
    check('settings copied byte for byte', out.read_bytes()[:len(raw)], raw)
    check('...and the lines added end the same way',
          out.read_bytes().count(b'\n'), out.read_bytes().count(b'\r\n'))

    # Only the three card keys are replaced, whatever their case; any other
    # [MemoryCards] key and the line endings stay as the user had them.
    crlf = ("[memorycards]\r\nslot1_filename = Mine.ps2\r\nSlot1_Enable=false\r\n"
            "Multitap1_Enable = true\r\n[Patches]\r\nEnable = A\r\nEnable = B\r\n")
    got = p2.with_memory_cards(crlf, {'Slot1_Enable': 'true', 'Slot1_Filename': 'x.ps2',
                                      'Slot2_Enable': 'false'})
    check('card keys replaced in place, others kept, CRLF kept', got,
          "[memorycards]\r\nSlot1_Enable = true\r\nSlot1_Filename = x.ps2\r\n"
          "Slot2_Enable = false\r\nMultitap1_Enable = true\r\n[Patches]\r\n"
          "Enable = A\r\nEnable = B\r\n")
    check('no settings file: just the card section',
          p2.with_memory_cards('', {'Slot2_Enable': 'false'}),
          "[MemoryCards]\nSlot2_Enable = false\n")
    check('Enable lines outside [MemoryCards] are never taken for card keys',
          p2.with_memory_cards("[Patches]\nSlot1_Filename = z\n", {'Slot1_Filename': 'x'}),
          "[Patches]\nSlot1_Filename = z\n[MemoryCards]\nSlot1_Filename = x\n")


def test_armsx2(tmp):
    """ARMSX2, on ARM machines only: same options and card, its own folders."""
    check('not offered on a PC', list(p2.specs('x86_64')), ['pcsx2'])
    check('offered on ARM', [list(p2.specs(m)) for m in ('aarch64', 'arm64')],
          [['pcsx2', 'armsx2']] * 2)

    home = tmp / 'home'
    (home / '.config').mkdir(parents=True)
    os.environ['HOME'] = str(home)
    os.environ['XDG_CONFIG_HOME'] = str(home / '.config')
    sync_core.flatpak_app_installed = lambda app: False
    sync_core.shutil.which = lambda n: None
    real_cache, sync_core.cache_dir = sync_core.cache_dir, lambda: home / 'cache'
    real_pids = sync_core.emulator_saves._pids_named
    had = dict(OPTIONAL_STANDALONE_EMULATORS)
    OPTIONAL_STANDALONE_EMULATORS.update(p2.specs('aarch64'))
    real_run = p2.emulator_build.subprocess.run
    try:
        # Upstream's AppImage: the program inside is armsx2-qt.
        asked = []

        def extract(argv, cwd, **kw):
            asked.append(argv[2])
            touch(Path(cwd) / 'squashfs-root' / argv[2], NEW_PCSX2)
        p2.emulator_build.subprocess.run = extract
        app = touch(home / 'Applications' / 'ARMSX2-3.0.5-Linux-arm64.AppImage',
                    b'\x7fELF\x02\x01\x01\x00AI\x02', exec_=True)
        ra = RetroArchInterface.__new__(RetroArchInterface)
        ra.cores_dir = None
        ra.core_download_support = lambda: {'available': False}
        ra.retroarch_executable = '/usr/bin/retroarch'
        ra.settings = Settings()
        offered = {o['key']: (o['installed'], o['supported'])
                   for o in ra.standalone_options_for_platform('PlayStation 2', 'ps2')}
        check('its AppImage is found and usable, and is no PCSX2', offered,
              {'pcsx2': (False, False), 'armsx2': (True, True)})
        check('its own program is looked at', set(asked), {'usr/bin/armsx2-qt'})
        check('not pinned: PS2 stays on its core',
              ra.standalone_emulator_status('PlayStation 2', 'ps2'), {})

        ra.settings = Settings({('CoreOverrides', 'ps2'): 'standalone:armsx2'})
        saves = home / 'saves'
        saves.mkdir()
        ra.save_dirs = {'saves': str(saves)}
        ra.get_save_subdir_mode = lambda kind: 'content'

        class BM:
            system_dir = str(home / 'system')
        ra.bios_manager = BM()
        rv = b'PS20230EC20080220'
        touch(home / 'system/pcsx2/bios/bios.bin', rv + b'\0' * (p2.BIOS_SIZE - len(rv)))
        cards = home / 'armcards'
        cards.mkdir()
        data = home / '.config' / 'ARMSX2'
        touch(data / 'inis' / 'PCSX2.ini', f"[Folders]\nMemoryCards = {cards}\n".encode())
        iso = touch(home / 'roms' / 'ps2' / 'Game' / 'Game.iso', b'\0' * 64)
        cmd, err = ra.build_launch_command(iso, 'PlayStation 2', platform_slug='ps2')
        check('a pinned ARMSX2 is launched', (err, cmd[:5], cmd[-2:]),
              (None, [str(app), '-batch', '-nogui', '-fullscreen', '-gamecfg'],
               ['--', str(iso)]))
        cfg = read_ini(cmd[5])
        check('...on the RetroArch card, from its own MemoryCards folder',
              as_pcsx2_opens(cards, cfg.get('MemoryCards', 'Slot1_Filename')),
              (saves / 'Game' / 'Game.ps2').resolve())
        check('...with a BIOS in its own folder',
              [p.name for p in (data / 'bios').iterdir()], ['bios.bin'])
        (home / 'PCSX2').mkdir()
        check("an old ~/PCSX2 isn't ARMSX2's", p2.data_dir(app, 'armsx2'), data)

        m = sync_core.AutoSyncManager.__new__(sync_core.AutoSyncManager)
        m.is_retroarch_running = lambda: False
        for prefix, name in (('armsx2', 'ARMSX2'), ('pcsx2', 'PCSX2'), (None, '')):
            sync_core.emulator_saves._pids_named = lambda p, want=prefix: [1] * (p == want)
            check(f'who holds the PS2 card: {name or "nobody"}', m._ps2_card_in_use(), name)
    finally:
        p2.emulator_build.subprocess.run = real_run
        sync_core.emulator_saves._pids_named = real_pids
        sync_core.cache_dir = real_cache
        OPTIONAL_STANDALONE_EMULATORS.clear()
        OPTIONAL_STANDALONE_EMULATORS.update(had)


def test_without_retroarch(tmp):
    """No RetroArch anywhere: the game still launches, on a card save sync sees."""
    home = tmp / 'home'
    (home / '.config').mkdir(parents=True)
    os.environ['HOME'] = str(home)
    os.environ['XDG_CONFIG_HOME'] = str(home / '.config')
    sync_core.flatpak_app_installed = lambda app: False
    sync_core.shutil.which = lambda n: None
    real_cache, sync_core.cache_dir = sync_core.cache_dir, lambda: home / 'cache'
    try:
        app = touch(home / 'Applications' / 'pcsx2-v2.9.80-linux-appimage-x64-Qt.AppImage',
                    NEW_PCSX2, exec_=True)
        ra = RetroArchInterface.__new__(RetroArchInterface)
        ra.cores_dir = None
        ra.core_download_support = lambda: {'available': False}
        ra.retroarch_executable = None
        ra.bios_manager = None
        ra.flatpak_app_installed = lambda app: False
        ra._flatpak_installed_cache = {}
        ra._is_retrodeck_cache = None
        ra.settings = Settings()
        aside = app.rename(home / 'aside')
        check('no PCSX2: no save folder made up', ra.find_retroarch_dirs(), {})
        check('...nor a BIOS folder', ra.standalone_bios_dir(), '')
        aside.rename(app)
        ra.save_dirs = {}       # as resolved before PCSX2 was installed
        ra.retroarch_executable = '/usr/bin/retroarch'
        check('RetroArch there, not pinned: PS2 stays on its core',
              ra.standalone_emulator_status('PlayStation 2', 'ps2'), {})
        ra.retroarch_executable = None
        check('no RetroArch: PCSX2 plays PS2 unpinned',
              ra.standalone_emulator_status('PlayStation 2', 'ps2').get('key'), 'pcsx2')
        check('...and nothing else', ra.standalone_emulator_status('PlayStation', 'psx'), {})
        check('...which the UI is told', [e['active'] for e in
              ra.standalone_emulators_status() if e['key'] == 'pcsx2'], [True])
        own = sync_core.library_dir() / 'saves'
        check("Ludo's own save folder", ra.find_retroarch_dirs(), {'saves': own})
        check("...and its own BIOS folder", BiosManager(ra, settings=ra.settings).system_dir,
              sync_core.library_dir() / 'bios')

        iso = touch(home / 'roms' / 'ps2' / 'Game' / 'Game.iso', b'\0' * 64)
        cmd, err = ra.build_launch_command(iso, 'PlayStation 2', platform_slug='ps2')
        check('launched without RetroArch', (err, cmd and cmd[0]), (None, str(app)))
        card = own / 'Game' / 'Game.ps2'
        check('on a card in that folder', card.is_file(), True)
        ra.save_dirs = ra.find_retroarch_dirs()
        check('which save sync lists', [Path(e['path']) for e in
                                        ra.get_save_files().get('saves', [])], [card])

        # RetroArch comes later: its folder takes over, the progress moves too.
        card.write_bytes(b'progress')
        ra.settings = Settings({('CoreOverrides', 'ps2'): 'standalone:pcsx2'})
        ra.retroarch_executable = '/usr/bin/retroarch'
        tree = home / '.config' / 'retroarch' / 'saves'
        check('installed, never run: the folder it will use',
              ra.find_retroarch_dirs(), {'saves': tree})
        ra.save_dirs = ra.find_retroarch_dirs()
        ra.build_launch_command(iso, 'PlayStation 2', platform_slug='ps2')
        check('the earlier card is brought over',
              (tree / 'Game' / 'Game.ps2').read_bytes(), b'progress')
        check('...and the original kept', card.read_bytes(), b'progress')

        # It cannot be prepared: say so, not that RetroArch is missing.
        ra.retroarch_executable = None
        ra.build_pcsx2_launch_command = lambda *a, **k: None
        _, err = ra.build_launch_command(iso, 'PlayStation 2', platform_slug='ps2')
        check('the error names the emulator', 'PCSX2' in err, True)
    finally:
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
        for test in (test_gamecfg_support, test_usable_build_preferred,
                     test_retrodeck,
                     test_too_old_falls_back_to_core,
                     test_launch_fallback_is_a_core_launch,
                     test_card_folder_by_core, test_end_to_end_core_sorting,
                     test_repeated_keys_kept, test_armsx2,
                     test_without_retroarch):
            with tempfile.TemporaryDirectory() as t:
                test(Path(t))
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
