"""Standalone PCSX2 (pcsx2-qt) as an optional emulator for PS2 games.

The libretro PS2 cores (LRPS2, PCEE2) stay the default. PCSX2 runs the same
games noticeably smoother on a Steam Deck, so a user can pin it in place of a
core for the PlayStation 2 platform -- an option, not an owner like Eden is
for Switch. Its value in [CoreOverrides] is OVERRIDE.

Saves are the point of doing this carefully. Ludo already syncs a PS2 game as
the RetroArch per-game memory card "<saves>/<folder>/<rom>.ps2" (see
RetroArchInterface._ensure_ps2_memcards). PCSX2 is pointed at THAT card, so the
two emulators share one save per game, the sync code needs no PCSX2-specific
discovery, and each Ludo profile keeps its own card (the saves folder is the
profile's). PCSX2's own cards (Mcd001.ps2 and friends, often managed by
EmuDeck) are never opened, moved or written.

How, without touching the user's PCSX2.ini: PCSX2 takes `-gamecfg <ini>`, a
file it uses instead of the game's own settings file for that run
(VMManager::GetGameSettingsPath). Ludo writes one per game, holding the user's
own per-game settings when there are any, plus:

  [MemoryCards] Slot1_Filename  the Ludo card, relative to PCSX2's MemoryCards
                                folder: PCSX2 joins the two without checking
                                (Pcsx2Config::FullpathToMcd), and the card is
                                opened "r+b" and written in place.
  [MemoryCards] Slot2_Enable    false, so no shared card can catch the save.

Folders come from PCSX2's base settings only (EmuFolders::LoadConfig), which is
why the card is given as a path relative to them rather than by redirecting
the folder.

The BIOS cannot be chosen the same way: PCSX2 loads it before it has read the
disc, so before the game's settings exist (seen in its log: "Using BIOS ..."
comes ahead of "Loading game settings"). It boots whatever its own setting or
its scan of the Bios folder finds, and its fast boot skips the region check.
What Ludo can do is make sure that folder HAS a BIOS: when it holds none,
Ludo's PS2 BIOS images are copied in (provide_bios), never over a file.
"""

import configparser
import io
import logging
import os
import re
import shutil
from pathlib import Path

log = logging.getLogger(__name__)

KEY = 'pcsx2'
# The [CoreOverrides] value that picks PCSX2 for a platform. Not a core name:
# the prefix keeps it out of every lookup of installed cores.
OVERRIDE = f'standalone:{KEY}'

FLATPAK_CONFIG = Path('~/.var/app/net.pcsx2.PCSX2/config/PCSX2')

# PCSX2's default folder names, under its data directory, when PCSX2.ini does
# not name them (Pcsx2Config.cpp, EmuFolders::LoadConfig).
_DEFAULT_FOLDERS = {'MemoryCards': 'memcards', 'Bios': 'bios',
                    'GameSettings': 'gamesettings'}


def covers(platform_name, platform_slug=None):
    """True when this platform is one PCSX2 can be chosen for."""
    hay = ' '.join(str(x or '').lower() for x in (platform_name, platform_slug))
    # 'ps2' as a whole word only, so no longer token that merely contains it
    # is taken for the PS2.
    return 'playstation 2' in hay or bool(re.search(r'(?<![a-z0-9])ps2(?![a-z0-9])', hay))


# The shape of sync_core.STANDALONE_EMULATORS, so detection and the build
# picker treat PCSX2 like Eden and Cemu, plus `covers`: whether the core
# picker offers it for a platform.
SPEC = {
    'name': 'PCSX2',
    'platforms': ('playstation 2', 'ps2'),
    'covers': covers,
    'flatpak_id': 'net.pcsx2.PCSX2',
    # EmuDeck installs ~/Applications/pcsx2-Qt.AppImage; upstream ships
    # pcsx2-v<ver>-linux-appimage-x64-Qt.AppImage. Both start with 'pcsx2'.
    'binaries': ('pcsx2-qt', 'pcsx2'),
    # What EmuDeck's Steam ROM Manager parser passes: no main window, quit
    # with the game, fullscreen. command() adds the game config and the disc.
    'args': ('-batch', '-nogui', '-fullscreen'),
}


def data_dir(executable):
    """The data directory the PCSX2 at ``executable`` uses, existing or not.

    Native and AppImage builds use $XDG_CONFIG_HOME/PCSX2 (~/.config/PCSX2),
    or ~/PCSX2 when that exists instead, which is where PCSX2 kept it before
    it followed XDG (EmuFolders::SetDataDirectory). The Flathub build keeps it
    inside its sandbox. PCSX2 resolves the directory through symlinks, and so
    does this.
    """
    if str(executable or '').startswith('flatpak:'):
        return Path(os.path.realpath(FLATPAK_CONFIG.expanduser()))
    xdg = os.environ.get('XDG_CONFIG_HOME')
    base = Path(xdg) if xdg and os.path.isabs(xdg) else Path.home() / '.config'
    xdg_dir = base / 'PCSX2'
    legacy = Path.home() / 'PCSX2'
    if not xdg_dir.is_dir() and legacy.is_dir():
        return Path(os.path.realpath(legacy))
    return Path(os.path.realpath(xdg_dir))


def _read_ini(path):
    """A ConfigParser over one of PCSX2's ini files, or an empty one.

    PCSX2 writes keys more than once on occasion (EmuDeck's PCSX2.ini carries
    SaveStates twice), keeps their case, and puts '%' and '$' in values, so the
    parser is neither strict nor interpolating, and keeps case.
    """
    cfg = configparser.ConfigParser(strict=False, interpolation=None)
    cfg.optionxform = str
    try:
        cfg.read(path, encoding='utf-8')
    except (configparser.Error, OSError, UnicodeDecodeError) as e:
        log.warning("could not read %s: %s", path, e)
        cfg = configparser.ConfigParser(strict=False, interpolation=None)
        cfg.optionxform = str
    return cfg


def folders(data):
    """{'MemoryCards', 'Bios', 'GameSettings'} -> Path, as PCSX2 resolves them.

    A folder in PCSX2.ini may be absolute or relative to the data directory;
    one it does not name is the default under it.
    """
    data = Path(data)
    cfg = _read_ini(data / 'inis' / 'PCSX2.ini')
    out = {}
    for key, default in _DEFAULT_FOLDERS.items():
        value = (cfg.get('Folders', key, fallback='') or '').strip()
        path = Path(value).expanduser() if value else Path(default)
        out[key] = path if path.is_absolute() else data / path
    return out


def relative_to_folder(target, folder):
    """``target`` as PCSX2 must name it to reach it from ``folder``.

    PCSX2 appends a filename to its folder and opens the result, so the kernel
    resolves the '..' parts -- through symlinks, not lexically. Both ends are
    therefore resolved first; a lexical relpath across a symlinked folder
    (EmuDeck links some) would land somewhere else entirely.
    """
    return os.path.relpath(os.path.realpath(target), os.path.realpath(folder))


def user_game_settings(gamesettings_dir, serial):
    """The user's own per-game settings file for this disc serial, or None.

    PCSX2 names it "<serial>_<crc>.ini". The CRC is the boot ELF's, which this
    does not compute; matching on the serial alone is enough unless two
    revisions of the same serial both have a file, and then none is taken
    rather than the wrong one.
    """
    if not serial or not Path(gamesettings_dir).is_dir():
        return None
    want = serial.strip().upper().replace('_', '-').replace('.', '')
    hits = []
    for entry in Path(gamesettings_dir).iterdir():
        name = entry.name.upper()
        if not name.endswith('.INI') or '_' not in name:
            continue
        if name.rsplit('_', 1)[0].replace('_', '-').replace('.', '') == want:
            hits.append(entry)
    return hits[0] if len(hits) == 1 else None


def write_game_config(out_path, card, memcards_dir, base_settings=None):
    """Write the -gamecfg file for one launch. Returns its path.

    ``base_settings``: the user's own per-game settings file, kept whole -- the
    override replaces it for this run, and a game tuned in PCSX2 must not lose
    its tuning because Ludo launched it.
    """
    cfg = (_read_ini(base_settings) if base_settings
           else configparser.ConfigParser(strict=False, interpolation=None))
    cfg.optionxform = str
    if not cfg.has_section('MemoryCards'):
        cfg.add_section('MemoryCards')
    cfg.set('MemoryCards', 'Slot1_Enable', 'true')
    cfg.set('MemoryCards', 'Slot1_Filename', relative_to_folder(card, memcards_dir))
    cfg.set('MemoryCards', 'Slot2_Enable', 'false')
    buf = io.StringIO()
    cfg.write(buf)
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + '.tmp')
    tmp.write_text(buf.getvalue(), encoding='utf-8')
    os.replace(tmp, out)
    return out


# A PS2 BIOS image is 4 MB and carries its ROMVER ("PS20230EC20080220")
# within its first pages; PCSX2 tells them apart the same way.
BIOS_SIZE = 4 * 1024 * 1024
_ROMVER = re.compile(rb'PS2\d{4}[A-Z][A-Z]\d{8}')


def is_bios_image(path):
    try:
        if Path(path).stat().st_size != BIOS_SIZE:
            return False
        with open(path, 'rb') as f:
            return bool(_ROMVER.search(f.read(0x10000)))
    except OSError:
        return False


def has_bios(folder):
    """True when PCSX2's Bios folder holds a PS2 BIOS image it can boot."""
    try:
        return any(is_bios_image(e) for e in Path(folder).iterdir() if e.is_file())
    except OSError:
        return False


def provide_bios(folder, images):
    """Copy Ludo's BIOS ``images`` into PCSX2's Bios folder when it has none.

    Returns the names copied. A folder that already holds a BIOS is the
    user's setup and is left alone; an existing file is never replaced.
    """
    folder = Path(folder)
    if has_bios(folder):
        return []
    copied = []
    for image in images:
        target = folder / Path(image).name
        if target.exists() or not is_bios_image(image):
            continue
        try:
            folder.mkdir(parents=True, exist_ok=True)
            tmp = target.with_name(target.name + '.ludo-tmp')
            shutil.copyfile(image, tmp)
            os.replace(tmp, target)
            copied.append(target.name)
        except OSError as e:
            log.warning("could not copy BIOS %s into %s: %s", image, folder, e)
    return copied


def disc_to_boot(rom_path):
    """The disc image PCSX2 should open for ``rom_path``.

    PCSX2 opens images, not playlists: for a .m3u (Ludo's multi-disc set) it is
    handed the first disc the playlist names. A folder gives its .cue when it
    has one (a .bin alone loses the track layout), else its largest file.
    """
    path = Path(rom_path)
    if path.is_dir():
        files = [f for f in path.iterdir() if f.is_file()]
        cues = sorted(f for f in files if f.suffix.lower() == '.cue')
        if cues:
            return cues[0]
        files = sorted((f for f in files if f.suffix.lower() != '.m3u'),
                       key=lambda f: f.stat().st_size, reverse=True)
        return files[0] if files else path
    if path.suffix.lower() == '.m3u':
        try:
            for line in path.read_text(encoding='utf-8', errors='replace').splitlines():
                line = line.strip()
                if line and not line.startswith('#'):
                    disc = Path(line)
                    disc = disc if disc.is_absolute() else path.parent / disc
                    if disc.is_file():
                        return disc
        except OSError:
            pass
    return path


def command(executable, disc, gamecfg, grants=()):
    """argv for PCSX2 booting ``disc`` with ``gamecfg``.

    A flatpak PCSX2 cannot see paths its manifest does not grant: the ROM, the
    card's folder and the config file are granted for this run only, never as
    a lasting `flatpak override`. ``grants`` is ((path, 'ro'|'rw'), ...).
    """
    args = list(SPEC['args'])
    if gamecfg:
        args += ['-gamecfg', str(gamecfg)]
    args += ['--', str(disc)]
    if str(executable).startswith('flatpak:'):
        opts = []
        seen = set()
        for path, mode in grants:
            path = str(path)
            if path in seen:
                continue
            seen.add(path)
            opts.append(f'--filesystem={path}' + (':ro' if mode == 'ro' else ''))
        return ['flatpak', 'run', *opts, executable.split(':', 1)[1], *args]
    return [str(executable), *args]
