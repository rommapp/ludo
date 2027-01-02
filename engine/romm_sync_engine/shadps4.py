"""PS4 games in shadPS4: what to start, and its saves.

A game is a folder with an ``eboot.bin``, or a ``.zar`` holding one. Updates
and mods sit beside it, under its name plus ``-UPDATE``, ``-patch`` or
``-mods``, where shadPS4 finds them itself.

shadPS4 keeps a game's saves in one folder, a folder inside for each save::

    home/<user>/savedata/CUSA00265/<save>/sce_sys/param.sfo
    home/<user>/savedata/CUSA00265/sce_bu_<save>/      its own spare copy

A save being written holds ``sce_sys/corrupted``, gone once it is whole. One
that still has it when the game next opens it is replaced by the spare copy.
So Ludo never uploads a marked save: it goes as Ludo last packed it, or as its
spare copy when that was made since. The game's other saves go with it, and the
marked one follows once shadPS4 has put it right.

Ludo's zip is that folder without the spare copies. A real console's saves, on
RomM as ``CUSA00265/sdimg_<save>`` files, are encrypted: never restored.
"""
import json
import logging
import os
import re
import shutil
import time
import zipfile
import zlib
from pathlib import Path

from . import cemu_saves, emulator_saves, folder_saves, ps3_games
from .i18n_msg import Msg

SLUGS = ('ps4', 'ps4--1', 'playstation-4', 'playstation4', 'playstation_4',
         'sony-playstation-4', 'sony_playstation_4')
KEY = 'shadps4'
# How its launcher's processes start: the program, and EmuDeck's AppImage of it.
LAUNCHER_NAMES = ('shadps4qt', 'shadps4-qt')
EMULATOR = 'shadps4'
APP_ID = 'net.shadps4.shadPS4'
# RetroArch's shadPS4 core, and the folder it keeps its files in.
CORE = 'shadps4'
CORE_DIR = 'shadPS4'
# The tag of a real console's saves on RomM.
CONSOLE = 'ps4'
PKG_MESSAGE = Msg('engine.ps4NeedsUnpacked',
                  "shadPS4 can't start a .pkg file. It needs the unpacked game.")
ZAR_MESSAGE = Msg('engine.ps4ZarOnCore',
                  "The shadPS4 core can't open a .zar file. It needs the unpacked game, "
                  "or shadPS4 itself.")
NO_VERSION = Msg('engine.ps4NoVersion',
                 'No shadPS4 version selected. Open shadPS4 and pick 0.16 or newer.')
OLD_SAVES = 'shadPS4 has saves in its old place. Open it once to move them'

# Older ones keep saves elsewhere: savedata/1, with no users.
_FIRST_WITH_USERS = (0, 16)
_said_old = set()
_BACKUP = 'sce_bu_'
_MARKER = 'corrupted'
_SFO = ('sce_sys', 'param.sfo')
_ID = re.compile(r'[A-Z]{4}\d{5}$')
_OVERLAYS = ('-update', '-patch', '-mods')
_ADD_ONS = {'update', 'updates', 'patch', 'patches', 'dlc', 'addon', 'addons', 'add-ons'}
_MODS = {'mod', 'mods'}


def is_ps4(slug):
    return str(slug or '').strip().lower() in SLUGS


# ── games ───────────────────────────────────────────────────────────────────

def _sfo(root):
    """The text values of a game's param.sfo, {} when it can't be read."""
    root = Path(root)
    if root.is_dir():
        return ps3_games.read_sfo(root.joinpath(*_SFO))
    try:
        with open(root, 'rb') as f:
            zar = cemu_saves._Wua(f)
            at, _entry = zar.find(0, _SFO[0])
            _at, entry = zar.find(at, _SFO[1]) if at is not None else (None, None)
            return ps3_games.parse_sfo(zar.read(entry[2], entry[3])) if entry else {}
    except Exception:       # not a .zar, or a damaged one
        return {}


def game_root(rom):
    """What shadPS4 takes as the game: the folder of its eboot.bin, or a .zar."""
    rom = Path(rom)
    return rom if rom.suffix.lower() == '.zar' else rom.parent


def resolve_rom(rom_path):
    """The file to start for a PS4 game, or None.

    The game itself, not an update or a mod kept with it; an update alone still
    plays. A .pkg is returned when the game is only there as one, for the
    caller to say so.
    """
    path = Path(rom_path)
    if not path.is_dir():
        return path
    found, packages = [], []
    for root, dirs, names in os.walk(path):
        dirs.sort()
        within = [p.lower() for p in Path(root).relative_to(path).parts]
        eboot = next((n for n in sorted(names) if n.lower() == 'eboot.bin'), None)
        if eboot:
            dirs[:] = []
            found.append((Path(root) / eboot, within))
            continue
        for n in sorted(names):
            if n.lower().endswith('.zar'):
                found.append((Path(root) / n, [*within, n.lower()[:-4]]))
            elif n.lower().endswith('.pkg') and not _ADD_ONS.intersection(within):
                packages.append(Path(root) / n)

    def rank(item):
        rom, within = item
        mod = bool(_MODS.intersection(within)) or any(p.endswith('-mods') for p in within)
        add_on = bool(_ADD_ONS.intersection(within)) or any(
            p.endswith(_OVERLAYS) for p in within)
        full_game = _sfo(game_root(rom)).get('CATEGORY', '').startswith('gd')
        return mod, not full_game, add_on, len(within), str(rom).lower()
    if found:
        best = min(found, key=rank)
        mod, not_full, add_on, *_rest = rank(best)
        if not (packages and (mod or not_full and add_on)):
            return best[0]
    return min(packages, key=lambda p: (len(p.parts), str(p).lower())) if packages else None


def save_id(rom_path):
    """The folder shadPS4 keeps this game's saves in ("CUSA00265"), or None.

    Read as shadPS4 does: from the mod's param.sfo, else the update's, else the
    game's own.
    """
    rom = resolve_rom(rom_path)
    if rom is None or not rom.is_file() or (
            rom.name.lower() != 'eboot.bin' and rom.suffix.lower() != '.zar'):
        return None
    root = game_root(rom)
    name = root.stem if rom.suffix.lower() == '.zar' else root.name
    base = next((name[:-len(s)] for s in _OVERLAYS if name.lower().endswith(s)), name)

    def beside(suffix):
        return next((p for p in (root.with_name(base + suffix),
                                 root.with_name(f'{base}{suffix}.zar')) if p.exists()), None)
    for place in (beside('-mods'), beside('-UPDATE') or beside('-patch'), root):
        sfo = _sfo(place) if place else {}
        if sfo:
            found = (sfo.get('INSTALL_DIR_SAVEDATA') or sfo.get('CONTENT_ID', '')[7:16]
                     or sfo.get('TITLE_ID', ''))
            return found if _ID.match(found) else None
    return None


# ── shadPS4's folders ───────────────────────────────────────────────────────
# Unreadable is not empty: whatever can't be looked at raises OSError.

def data_dir(executable):
    """Where shadPS4 keeps its settings and saves (it may not exist yet), or
    None for another program's flatpak. A build that is none goes by the folder
    it is started in too: see start_in()."""
    executable = str(executable or '')
    if executable == f'flatpak:{APP_ID}':
        return Path.home() / '.var/app' / APP_ID / 'data/shadPS4'
    if not executable or executable.startswith('flatpak:'):
        return None
    return _data_home() / 'shadPS4'


def _data_home():
    return Path(os.environ.get('XDG_DATA_HOME') or Path.home() / '.local/share')


def start_in(executable):
    """What to put before a build that is not a flatpak, so that it uses
    data_dir(): a folder called "user" where it starts would win over it."""
    base = data_dir(executable)
    base.mkdir(parents=True, exist_ok=True)
    return ['env', '-C', str(base)]


def from_launcher():
    """(executable, label) of the shadPS4 picked in its Qt launcher, or None.

    The launcher, which EmuDeck installs, is a window that downloads versions
    of the emulator and starts one. Ludo starts that one itself.
    """
    return _launcher()[0]


def launcher_problem():
    """What keeps Ludo from using the one picked in its launcher, as a message
    for the player, or None: also when the launcher was never opened."""
    return _launcher()[1]


def _launcher():
    """(what from_launcher() gives, what launcher_problem() gives)."""
    folder = _data_home() / 'shadPS4QtLauncher'
    try:
        ini = (folder / 'qt_ui.ini').read_text(encoding='utf-8', errors='replace')
    except OSError:
        return None, None
    section = re.search(r'^\[version_manager\]$(.*?)(?=^\[|\Z)', ini, re.M | re.S)
    picked = section and re.search(r'^versionSelected=(.+)$', section.group(1), re.M)
    if not picked:
        return None, NO_VERSION
    path = picked.group(1).strip().strip('"')
    try:
        known = [v for v in json.loads((folder / 'versions.json').read_text(encoding='utf-8'))
                 if isinstance(v, dict) and v.get('path')]
    except (OSError, ValueError, TypeError):
        known = []
    if not Path(path).is_file() and len(known) == 1:
        path = str(known[0]['path'])    # Qt writes a name that isn't ASCII in its own way
    if not Path(path).is_file():
        return None, NO_VERSION
    name = next((str(v.get('name') or '') for v in known if v['path'] == path), '')
    number = re.search(r'(\d+)\.(\d+)\.\d+', name) or re.search(
        r'(\d+)\.(\d+)\.\d+', Path(path).parent.name)
    if number and tuple(map(int, number.groups())) < _FIRST_WITH_USERS:
        if path not in _said_old:       # the UI asks again and again
            _said_old.add(path)
            logging.warning(f'shadPS4: {path} is too old for Ludo, which needs 0.16 or newer')
        version = '.'.join(number.groups())
        return None, Msg('engine.ps4TooOld', f'shadPS4 {version} is too old. Open shadPS4 '
                         'and pick 0.16 or newer.', version=version)
    return (path, f'shadPS4 ({name})' if name else 'shadPS4'), None


def core_data_dir(system_dir):
    """The same for the core: a folder of its own, laid out alike, in the system
    folder RetroArch hands it."""
    return Path(system_dir) / CORE_DIR if system_dir else None


def packs(on_core):
    """The cache folder of the zips Ludo packed last from shadPS4, or its core."""
    return 'ps4_core' if on_core else 'ps4'


def endless_log(cmd):
    """Does this command start shadPS4 or its core? Both log without end, so
    nothing may keep what they print."""
    first = Path(str(cmd[3])).name.lower() if cmd[:2] == ['env', '-C'] else ''
    return first.startswith(KEY) or any(
        str(c) == APP_ID or Path(str(c)).name.startswith(f'{CORE}_libretro.') for c in cmd)


def _exists(path):
    try:
        os.stat(path)
        return True
    except FileNotFoundError:
        if os.path.islink(path):
            raise OSError(f'{path} leads to a place that is not there') from None
        return False


def _json(path):
    if not _exists(path):
        return {}
    try:
        found = json.loads(path.read_text(encoding='utf-8'))
    except ValueError as e:
        raise OSError(f'{path} can not be read: {e}') from e
    return found if isinstance(found, dict) else {}


def _user_dir(base):
    """The folder of the user who is player 1, or None when nobody is."""
    base = Path(base)
    general = _json(base / 'config.json').get('General')
    custom = general.get('home_dir') if isinstance(general, dict) else ''
    if custom and not isinstance(custom, str):
        raise OSError("shadPS4's config.json has a home folder that is no path")
    if custom and not Path(custom).is_dir():
        raise OSError(f"shadPS4's folder {custom} is not there")
    home = Path(custom) if custom else base / 'home'
    users = _json(base / 'users.json').get('Users')
    if not isinstance(users, dict):
        return home / '1000'        # the ones it starts with
    uid = next((u.get('user_id') for u in users.get('user') or []
                if isinstance(u, dict) and u.get('player_index') == 1), None)
    try:
        return home / str(int(uid)) if uid is not None else None
    except (TypeError, ValueError) as e:
        raise OSError(f"shadPS4's users.json has a strange user: {e}") from e


def _has_old_data(base):
    """Are there saves or trophies from before shadPS4 had users?"""
    old, games = Path(base) / 'savedata/1', Path(base) / 'game_data'
    if _exists(old) and any(old.iterdir()):
        return True
    return _exists(games) and any(_exists(g / 'TrophyFiles') for g in games.iterdir())


def prepare(base):
    """Make the user's folders before shadPS4's first start; are they there?

    Without them it stops to ask about moving old saves, even with none to
    move. With some, that question is the player's to answer.
    """
    user = _user_dir(base)
    if user is None:
        return False
    if not _exists(user):
        if _has_old_data(base):
            return False
        for name in ('savedata', 'trophy', 'inputs'):
            (user / name).mkdir(parents=True, exist_ok=True)
    return True


def save_folder(base, title):
    """The folder of this game's saves (it may not exist yet), or None."""
    user = _user_dir(base)
    if user is None:
        return None
    _exists(user) and _exists(user / 'savedata')
    saves = user / 'savedata' / title
    if saves.is_symlink():
        saves = Path(os.path.realpath(saves))
        if not saves.parent.is_dir():
            raise OSError(f'{saves} is not there')
    return saves


def _aside(saves):
    return saves.with_name(saves.name + '.ludo-old')


def _part(saves):
    return saves.with_name(saves.name + '.ludo-part')


def settle(saves):
    """Finish a restore that was cut short: the old saves come back when the
    new ones, still in ``_part``, never got in place."""
    old = _aside(saves)
    if not _exists(old) or is_running():
        return
    if _exists(saves) and not _exists(_part(saves)):
        shutil.rmtree(old)
        return
    if _exists(saves):      # begun anew by a game started in between
        kept = saves.with_name(f'{saves.name}.ludo-kept-{time.time_ns()}')
        os.rename(saves, kept)
        logging.warning(f'shadPS4: a restore was cut short; what was in {saves} is now in {kept}')
    os.rename(old, saves)


def _saves_in(saves):
    if not _exists(saves):
        return []
    # With neither file it is no save to shadPS4 either.
    return sorted(d for d in Path(saves).iterdir()
                  if d.is_dir() and not d.name.startswith(_BACKUP)
                  and (_exists(d.joinpath(*_SFO)) or _exists(d / _SFO[0] / _MARKER)))


def has_save(saves):
    """Is there anything here to lose? A half-written save counts."""
    return bool(saves) and bool(_saves_in(saves))


def _whole(save):
    """Is this save as shadPS4 leaves it when it is done writing?"""
    sfo = save.joinpath(*_SFO)
    if not _exists(sfo) or _exists(sfo.with_name(_MARKER)):
        return False
    with open(sfo, 'rb') as f:
        return f.read(4) == b'\0PSF'


def half_written(saves):
    """The names of the saves shadPS4 has not finished."""
    return [d.name for d in _saves_in(saves) if not _whole(d)]


def _spare(save):
    """shadPS4's own copy of a save, or None without a whole one."""
    spare = save.with_name(_BACKUP + save.name)
    return spare if _exists(spare) and _whole(spare) else None


def _sources(saves, packed):
    """[(save, what goes up for it: a folder, or the zip packed last)].

    A spare copy is only as new as the last time the game asked for one, so it
    counts when it was made after ``packed``. None when a marked save has
    nothing to go by: without it, it would vanish from the other devices.
    """
    out, packed = [], Path(packed) if packed and _exists(packed) else None
    for save in _saves_in(saves):
        if _whole(save):
            out.append((save, save))
            continue
        spare = _spare(save)
        if spare and (packed is None
                      or folder_saves.unit_newest([spare]) > packed.stat().st_mtime):
            out.append((save, spare))
        elif packed:
            out.append((save, packed))
        else:
            return None
    return out


def unsure(saves, packed):
    """Would a spare copy go up with no zip to tell whether it is older than
    what went up before?"""
    return not _exists(Path(packed)) and any(
        save != source for save, source in _sources(saves, packed) or [])


def mend(saves, title, packed, backup_dir):
    """Bring the spare copies shadPS4 is about to put back up to what Ludo
    packed last, where that is newer: an old one would undo played progress,
    here and then on every other device. The spares go to ``backup_dir``."""
    if is_running() or not _exists(Path(packed)):
        return []
    done = []
    for save, source in _sources(saves, packed) or []:
        spare = _spare(save)
        if source != Path(packed) or not spare:
            continue
        name = f'{title}/{save.name}'
        ours = {i.filename[len(name) + 1:]: (i, data)
                for i, data in _entries_packed(packed, name)}
        files = {n: d for n, (i, d) in ours.items() if not i.is_dir()}
        if not files.get('/'.join(_SFO), b'').startswith(b'\0PSF') or files == {
                i.filename[len(name) + 1:]: d for i, d in _entries(spare, name)
                if not i.is_dir()}:
            continue
        part = Path(saves).with_name(f'{Path(saves).name}.ludo-spare')
        if part.exists():
            shutil.rmtree(part)
        for n, (info, data) in ours.items():
            if info.is_dir():
                (part / n).mkdir(parents=True, exist_ok=True)
            else:
                (part / n).parent.mkdir(parents=True, exist_ok=True)
                (part / n).write_bytes(data)
        kept = Path(backup_dir) / f'{title}-{time.time_ns()}'
        shutil.copytree(save, kept / save.name)
        shutil.copytree(spare, kept / spare.name)
        shutil.rmtree(spare)
        os.rename(part, spare)
        done.append(save.name)
    return done


def newest(saves, packed=None):
    """When the saves ``pack`` would send were written."""
    return max((float(p.stat().st_mtime if p.is_file() else folder_saves.unit_newest([p]))
                for _save, p in _sources(saves, packed) or []), default=0.0)


def is_running():
    """Is shadPS4 up? Its launcher window alone holds no save."""
    return bool(set(emulator_saves._pids_named('shadps4')).difference(
        *map(emulator_saves._pids_named, LAUNCHER_NAMES)))


# ── the zip ─────────────────────────────────────────────────────────────────

def _strict(error):
    raise error


def _entries(save, name):
    """[(zip entry, bytes)] of a save's folder, its empty folders included."""
    out = [(folder_saves._dir_entry(name, save), b'')]
    for root, dirs, files in os.walk(save, onerror=_strict, followlinks=True):
        dirs.sort()
        within = Path(root).relative_to(save)
        for d in dirs:
            if not os.listdir(Path(root) / d):
                out.append((folder_saves._dir_entry(
                    f'{name}/{(within / d).as_posix()}', Path(root) / d), b''))
        for f in sorted(files):
            info = zipfile.ZipInfo(f'{name}/{(within / f).as_posix()}',
                                   folder_saves._zip_time(Path(root) / f))
            out.append((info, (Path(root) / f).read_bytes()))
    return out


def _entries_packed(previous, name):
    """The same, from the zip Ludo packed last; [] when it has no such save,
    which then never went up. OSError when it can't be read."""
    try:
        with zipfile.ZipFile(previous) as z:
            return [(zipfile.ZipInfo(i.filename, i.date_time), z.read(i))
                    if not i.is_dir() else (i, b'')
                    for i in z.infolist() if i.filename.startswith(f'{name}/')]
    except (zipfile.BadZipFile, zlib.error) as e:
        raise OSError(f'{previous} is damaged: {e}') from e


def pack(saves, title, destination, previous=None):
    """The game's saves as the zip Ludo uploads, or None with none to send."""
    entries = []
    for save, source in _sources(saves, previous) or []:
        entries += (_entries if source.is_dir() else _entries_packed)(
            source, f'{title}/{save.name}')
    if not any(not i.is_dir() for i, _data in entries):
        return None
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(destination, 'w', zipfile.ZIP_DEFLATED) as z:
        for info, data in entries:
            if not info.is_dir():
                info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, data)
    return destination


def read(source, title):
    """({path in the game's folder: bytes}, [its empty folders]) of a server
    zip. ValueError when it is not saves of this game."""
    files, folders = {}, []
    with zipfile.ZipFile(source) as z:
        for info in z.infolist():
            parts = info.filename.rstrip('/').split('/')
            if '\\' in info.filename or any(p in ('', '.', '..') for p in parts):
                raise ValueError(f'unsafe path {info.filename!r}')
            if any(p.lower().startswith('sdimg_') for p in parts) or (
                    len(parts) == 2 and not info.is_dir()):
                raise ValueError("a real PS4's save, which shadPS4 can't open")
            if parts[0] != title:
                raise ValueError(f'a save of {parts[0]}, not {title}')
            if len(parts) == 1:
                continue
            if parts[1].startswith(_BACKUP) or parts[2:] == [_SFO[0], _MARKER]:
                continue
            if info.is_dir():
                folders.append('/'.join(parts[1:]))
                continue
            try:
                files['/'.join(parts[1:])] = z.read(info)
            except (zlib.error, RuntimeError, NotImplementedError) as e:
                raise ValueError(f'damaged zip: {e}') from e
    names = {f.split('/', 1)[0] for f in files} | {f.split('/', 1)[0] for f in folders}
    if not names or not all(
            files.get('/'.join((n, *_SFO)), b'').startswith(b'\0PSF') for n in names):
        raise ValueError('no PS4 save in it')
    return files, folders


def restore(source, saves, title, backup_dir):
    """Put a server zip in place of the game's saves; how many saves it holds.

    Everything here goes to ``backup_dir`` first. The new saves are written
    beside the old ones and swapped in whole, shadPS4's spare copies of the old
    ones leaving with them: it would put those back over the new ones.
    """
    files, folders = read(source, title)
    saves = Path(saves)
    settle(saves)
    if _exists(_aside(saves)):
        raise OSError('shadPS4 is running')
    if not all(_whole(d) or _spare(d) for d in _saves_in(saves)):
        # shadPS4 opens it as it is, and what is new in it never went up.
        raise ValueError('shadPS4 has not finished the save here. '
                         'Start the game once, then quit it')
    if _exists(saves):
        kept = Path(backup_dir) / f'{title}-{time.time_ns()}'
        try:
            shutil.copytree(saves, kept)
        except (OSError, shutil.Error):
            shutil.rmtree(kept, ignore_errors=True)
            raise
    part, old = _part(saves), _aside(saves)
    if part.exists():
        shutil.rmtree(part)
    try:
        for name in folders:
            (part / name).mkdir(parents=True, exist_ok=True)
        for name, data in files.items():
            (part / name).parent.mkdir(parents=True, exist_ok=True)
            (part / name).write_bytes(data)
        if is_running():        # started while the save was on its way
            raise OSError('shadPS4 is running')
        if _exists(saves):
            os.rename(saves, old)
        try:
            os.rename(part, saves)
        except OSError:
            if _exists(old):
                os.rename(old, saves)
            raise
    except OSError:
        shutil.rmtree(part, ignore_errors=True)
        raise
    shutil.rmtree(old, ignore_errors=True)
    return len({n.split('/', 1)[0] for n in files})
