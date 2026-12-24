"""Standalone PCSX2 (pcsx2-qt) as an optional emulator for PS2 games.

The libretro PS2 cores (LRPS2, PCEE2) stay the default. PCSX2 runs the same
games noticeably smoother on a Steam Deck, so a user can pin it in place of a
core for the PlayStation 2 platform -- an option, not an owner like Eden is
for Switch. The pin is 'standalone:pcsx2' in [CoreOverrides].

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

ARMSX2, the PCSX2 fork for ARM, is offered the same way on ARM machines. It
keeps PCSX2's options, settings and memory cards (PCSX2.ini by name too), so
only its key, its program and its data directory differ.
"""

import logging
import os
import platform
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from . import retrodeck_xemu as retrodeck

log = logging.getLogger(__name__)

KEY = 'pcsx2'
ARMSX2_KEY = 'armsx2'
KEYS = (KEY, ARMSX2_KEY)

FLATPAK_CONFIG = Path('~/.var/app/net.pcsx2.PCSX2/config/PCSX2')

# RetroDECK carries a PCSX2 of its own, run from inside its flatpak.
RETRODECK_CONFIG = Path(f'~/.var/app/{retrodeck.APP_ID}/config/PCSX2')
_IN_RETRODECK = '/app/retrodeck/components/pcsx2'

# The first PCSX2 with -gamecfg, for messages; supports_gamecfg looks for the
# option itself, as an AppImage or a PATH build doesn't tell its version.
MIN_VERSION = 'v2.9.80'
# ARMSX2 numbers its own releases: the oldest seen to have it.
ARMSX2_MIN_VERSION = 'v2.9.2'
_GAMECFG = b'-gamecfg'
# Where flatpak deploys apps: user, system, and system seen from a container.
_FLATPAK_ROOTS = ('~/.local/share/flatpak', '/var/lib/flatpak',
                  '/run/host/var/lib/flatpak')
# (path, mtime, size) of a build -> whether it has -gamecfg. The core page and
# every status fetch ask, and an AppImage takes a fraction of a second to read.
_gamecfg_builds = {}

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


def _binary_has_gamecfg(path):
    """Whether the PCSX2 binary at ``path`` knows -gamecfg; None if unreadable.

    Every build that parses the option has its name in the binary, and none
    before does (v2.8.2 against v2.9.243). Read, not run: pcsx2-qt needs a
    display even for -help or -version, which Ludo's backend may not have.
    """
    tail = b''
    try:
        with open(path, 'rb') as f:
            while block := f.read(1 << 20):
                block = tail + block
                if _GAMECFG in block:
                    return True
                tail = block[-len(_GAMECFG):]
    except OSError as e:
        log.warning("could not read %s: %s", path, e)
        return None
    return False


def _is_appimage(path):
    """A type 2 AppImage: an ELF whose header carries 'AI' 0x02 at offset 8."""
    try:
        with open(path, 'rb') as f:
            head = f.read(11)
    except OSError:
        return False
    return head[:4] == b'\x7fELF' and head[8:] == b'AI\x02'


def _appimage_has_gamecfg(appimage, program):
    """_binary_has_gamecfg for ``program`` inside an AppImage.

    The AppImage's own runtime extracts that one file, without starting PCSX2.
    It must not inherit the libraries of the bundle Ludo itself may run from.
    """
    env = {k: v for k, v in os.environ.items()
           if k not in ('LD_LIBRARY_PATH', 'LD_PRELOAD')}
    try:
        with tempfile.TemporaryDirectory(prefix='ludo-pcsx2-') as tmp:
            subprocess.run([str(appimage), '--appimage-extract', f'usr/bin/{program}'],
                           cwd=tmp, env=env, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=30, check=True)
            return _binary_has_gamecfg(
                Path(tmp, 'squashfs-root', 'usr', 'bin', program))
    except (OSError, subprocess.SubprocessError) as e:
        log.warning("could not look inside %s: %s", appimage, e)
        return None


def _binary_path(executable):
    """The file behind ``executable``, a path or 'flatpak:<id>', or None."""
    exe = str(executable)
    if not exe.startswith('flatpak:'):
        return Path(os.path.realpath(exe))
    if exe == retrodeck.EXECUTABLE:
        folder = retrodeck.component('pcsx2', binary='pcsx2-qt')
        return Path(os.path.realpath(folder / 'bin' / 'pcsx2-qt')) if folder else None
    for root in _FLATPAK_ROOTS:
        # current/active links to the deployed commit, so an update to the
        # flatpak changes the resolved path.
        binary = (Path(root).expanduser() / 'app' / exe.split(':', 1)[1]
                  / 'current' / 'active' / 'files' / 'bin' / 'pcsx2-qt')
        if binary.is_file():
            return Path(os.path.realpath(binary))
    return None


def supports_gamecfg(executable, program='pcsx2-qt', min_version=MIN_VERSION):
    """True when the PCSX2 at ``executable`` (a path or 'flatpak:<id>') takes
    -gamecfg, without which it cannot be pointed at the RetroArch card.

    -gamecfg came in v2.9.80 (PCSX2/pcsx2#14915). An older build stops at
    "Unknown parameter" and, started without it, would save to its own cards,
    which nothing syncs. A build that can't be read counts as one without it.
    ``program`` is the emulator's binary inside an AppImage.
    """
    binary = _binary_path(executable)
    try:
        st = binary.stat() if binary else None
    except OSError:
        st = None
    if not st:
        return False
    build = (str(binary), st.st_mtime_ns, st.st_size)
    if build not in _gamecfg_builds:
        has = (_appimage_has_gamecfg(binary, program) if _is_appimage(binary)
               else _binary_has_gamecfg(binary))
        if has is None:
            return False        # not an answer: ask again next time
        _gamecfg_builds[build] = has
        if not has:
            log.warning("%s has no -gamecfg, it needs %s or later",
                        executable, min_version)
    return _gamecfg_builds[build]


def bundled():
    """RetroDECK's own PCSX2 as (executable, label), or None.

    Only a build Ludo can use counts: RetroDECK's version is not the user's to
    change, so an old one (2.8.2 in 0.10.10b) is no more use to them listed as
    too old than left out. It appears by itself once RetroDECK updates it. The
    same goes for a RetroDECK never opened, which has no PCSX2 settings yet:
    PCSX2 would stop at its first-run setup instead of starting the game.
    """
    if (RETRODECK_CONFIG.expanduser() / 'inis' / 'PCSX2.ini').is_file() \
            and supports_gamecfg(retrodeck.EXECUTABLE):
        return retrodeck.EXECUTABLE, 'PCSX2 (RetroDECK)'
    return None


# The shape of sync_core.STANDALONE_EMULATORS, so detection and the build
# picker treat PCSX2 like Eden and Cemu, plus:
#   covers       whether the core picker offers it for a platform
#   usable       whether Ludo can use the build at a path; the others are
#                neither offered nor launched
#   bundled      a build that comes inside another app, used after the
#                emulator's own installs
#   min_version  what to tell the user when it can't
SPEC = {
    'name': 'PCSX2',
    'platforms': ('playstation 2', 'ps2'),
    'covers': covers,
    'usable': supports_gamecfg,
    'bundled': bundled,
    'min_version': MIN_VERSION,
    'flatpak_id': 'net.pcsx2.PCSX2',
    # EmuDeck installs ~/Applications/pcsx2-Qt.AppImage; upstream ships
    # pcsx2-v<ver>-linux-appimage-x64-Qt.AppImage. Both start with 'pcsx2'.
    'binaries': ('pcsx2-qt', 'pcsx2'),
    # What EmuDeck's Steam ROM Manager parser passes: no main window, quit
    # with the game, fullscreen. command() adds the game config and the disc.
    'args': ('-batch', '-nogui', '-fullscreen'),
}


def _armsx2_supports_gamecfg(executable):
    return supports_gamecfg(executable, 'armsx2-qt', ARMSX2_MIN_VERSION)


ARMSX2_SPEC = {
    'name': 'ARMSX2',
    'platforms': SPEC['platforms'],
    'covers': covers,
    'usable': _armsx2_supports_gamecfg,
    'min_version': ARMSX2_MIN_VERSION,
    # EmuDeck installs ~/Applications/armsx2.AppImage; upstream ships
    # ARMSX2-<ver>-Linux-arm64.AppImage.
    'binaries': ('armsx2-qt', 'armsx2'),
    'args': SPEC['args'],
}


def specs(machine=None):
    """{key: spec} of the emulators this machine can run: ARMSX2 has only ARM
    builds, so elsewhere it isn't mentioned at all."""
    out = {KEY: SPEC}
    if (machine or platform.machine()).lower() in ('aarch64', 'arm64'):
        out[ARMSX2_KEY] = ARMSX2_SPEC
    return out


def data_dir(executable, key=KEY):
    """The data directory the PCSX2 at ``executable`` uses, existing or not.

    Native and AppImage builds use $XDG_CONFIG_HOME/PCSX2 (~/.config/PCSX2),
    or ~/PCSX2 when that exists instead, which is where PCSX2 kept it before
    it followed XDG (EmuFolders::SetDataDirectory). The Flathub build keeps it
    inside its sandbox, and RetroDECK's inside RetroDECK's. PCSX2 resolves the
    directory through symlinks, and so does this.

    ARMSX2 follows the same rule with its own name, without the old ~/PCSX2.
    """
    if str(executable or '') == retrodeck.EXECUTABLE:
        return Path(os.path.realpath(RETRODECK_CONFIG.expanduser()))
    if str(executable or '').startswith('flatpak:'):
        return Path(os.path.realpath(FLATPAK_CONFIG.expanduser()))
    xdg = os.environ.get('XDG_CONFIG_HOME')
    base = Path(xdg) if xdg and os.path.isabs(xdg) else Path.home() / '.config'
    if key == ARMSX2_KEY:
        return Path(os.path.realpath(base / 'ARMSX2'))
    xdg_dir = base / 'PCSX2'
    legacy = Path.home() / 'PCSX2'
    if not xdg_dir.is_dir() and legacy.is_dir():
        return Path(os.path.realpath(legacy))
    return Path(os.path.realpath(xdg_dir))


_SECTION = re.compile(r'\s*\[([^\]]*)\]')
_KEY = re.compile(r'\s*([^=;#\s][^=]*?)\s*=\s*(.*?)\s*$')


def _ini_lines(text):
    """(section, key, value, line) for each line of a PCSX2 ini.

    Section and key are lowercased, as PCSX2 ignores their case, and key is
    None on a line that sets nothing. Not configparser: PCSX2 repeats keys,
    which it folds into the last one.
    """
    section = ''
    for line in text.replace('\r\n', '\n').removesuffix('\n').split('\n'):
        if m := _SECTION.match(line):
            section = m[1].strip().lower()
            yield section, None, None, line
        elif m := _KEY.match(line):
            yield section, m[1].lower(), m[2], line
        else:
            yield section, None, None, line


def _read_text(path):
    """The text of one of PCSX2's ini files, line endings kept, or ''."""
    try:
        return Path(path).read_bytes().decode('utf-8-sig')
    except FileNotFoundError:
        return ''
    except (OSError, UnicodeDecodeError) as e:
        log.warning("could not read %s: %s", path, e)
        return ''


def folders(data):
    """{'MemoryCards', 'Bios', 'GameSettings'} -> Path, as PCSX2 resolves them.

    A folder in PCSX2.ini may be absolute or relative to the data directory;
    one it does not name is the default under it. PCSX2 takes the first value
    of a key written twice (EmuDeck's PCSX2.ini has some).
    """
    data = Path(data)
    named = {}
    for section, key, value, _ in _ini_lines(_read_text(data / 'inis' / 'PCSX2.ini')):
        if section == 'folders' and key:
            named.setdefault(key, value)
    out = {}
    for key, default in _DEFAULT_FOLDERS.items():
        value = named.get(key.lower())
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


def with_memory_cards(text, values):
    """``text``, a PCSX2 ini, with ``values`` set in [MemoryCards].

    Every other line is kept as it is: repeated keys are normal in these files
    (one "Enable = <name>" per enabled patch) and must all survive.
    """
    ours = [f'{k} = {v}' for k, v in values.items()]
    replaced = {k.lower() for k in values}
    out = []
    placed = False
    for section, key, _, line in _ini_lines(text) if text else ():
        if section == 'memorycards' and key in replaced:
            continue
        out.append(line)
        if section == 'memorycards' and not placed:
            out += ours         # right under the section's header
            placed = True
    if not placed:
        out += ['[MemoryCards]', *ours]
    return ('\r\n' if '\r\n' in text else '\n').join([*out, ''])


def write_game_config(out_path, card, memcards_dir, base_settings=None):
    """Write the -gamecfg file for one launch. Returns its path.

    ``base_settings``: the user's own per-game settings file, kept whole -- the
    override replaces it for this run, and a game tuned in PCSX2 must not lose
    its tuning (or one of its patches) because Ludo launched it.
    """
    text = with_memory_cards(_read_text(base_settings) if base_settings else '', {
        'Slot1_Enable': 'true',
        'Slot1_Filename': relative_to_folder(card, memcards_dir),
        'Slot2_Enable': 'false',
    })
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + '.tmp')
    tmp.write_bytes(text.encode('utf-8'))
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


def _cue_image(cue):
    """The data image a .cue names, or the .cue itself when it's not on disk.

    PCSX2's file dialog offers .cue, but it can't read one: with -batch it
    quits without a word. It wants the .bin, and on a PS2 disc the data is
    always the first track.
    """
    try:
        text = cue.read_text(encoding='utf-8', errors='replace')
    except OSError:
        return cue
    m = re.search(r'^\s*FILE\s+(?:"([^"]+)"|(\S+))', text, re.I | re.M)
    if m:
        image = cue.parent / (m.group(1) or m.group(2))
        if image.is_file():
            return image
    # A renamed dump: the .cue still names the old file.
    image = cue.with_suffix('.bin')
    return image if image.is_file() else cue


def disc_to_boot(rom_path):
    """The disc image PCSX2 should open for ``rom_path``.

    PCSX2 opens images, not playlists or cue sheets: a .m3u (Ludo's multi-disc
    set) gives the first disc it names, a .cue its data track, and a folder its
    .cue's data track when it has one, else its largest file.
    """
    path = Path(rom_path)
    if path.is_dir():
        files = [f for f in path.iterdir() if f.is_file()]
        cues = sorted(f for f in files if f.suffix.lower() == '.cue')
        if cues:
            return _cue_image(cues[0])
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
                        path = disc
                        break
        except OSError:
            pass
    return _cue_image(path) if path.suffix.lower() == '.cue' else path


def command(executable, disc, gamecfg, grants=()):
    """argv for PCSX2 booting ``disc`` with ``gamecfg``.

    A flatpak PCSX2 cannot see paths its manifest does not grant: the ROM, the
    card's folder and the config file are granted for this run only, never as
    a lasting `flatpak override`. ``grants`` is ((path, 'ro'|'rw'), ...).
    """
    args = [*SPEC['args'], '-gamecfg', str(gamecfg), '--', str(disc)]
    if str(executable).startswith('flatpak:'):
        opts = []
        seen = set()
        for path, mode in grants:
            path = str(path)
            if path in seen:
                continue
            seen.add(path)
            opts.append(f'--filesystem={path}' + (':ro' if mode == 'ro' else ''))
        if executable == retrodeck.EXECUTABLE:
            # Its libraries are its own, not the ones RetroDECK shares.
            opts = [f'--env=LD_LIBRARY_PATH={_IN_RETRODECK}/lib', *opts,
                    f'--command={_IN_RETRODECK}/bin/pcsx2-qt']
        return ['flatpak', 'run', *opts, executable.split(':', 1)[1], *args]
    return [str(executable), *args]
