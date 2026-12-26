"""One PS3 hard drive for RetroArch's rpcs3 core and standalone RPCS3.

Both keep installed updates, DLC, licences and saves in a ``dev_hdd0`` of the
same layout. Linked, a game installed or saved in one is there in the other,
and there is one save to sync. Neither emulator's settings are written: one
``dev_hdd0`` becomes a symlink to the other.

A side that holds nothing is linked without asking. When both hold something,
the user is asked first, and RPCS3's drive takes in what it lacks:

- Saves that differ: the user picks. The newer one may be a minute of trying
  the game out, so no date decides it.
- A game in both: the newer version, plus the files only the other has, such as
  its DLC. RPCS3 installs packages the same way: each over the one before, and
  no file is ever taken out.
- Trophies in both: the set with more of them unlocked.

Nothing is deleted: the folder a link replaces is renamed beside it, with the
saves and trophies of RPCS3's that lost inside. A game folder of RPCS3's that
lost goes to KEPT, beside its drive. Only what lost is a copy of its own: on one
disk, the rest is the same files as the ones in use, and takes no room.

RetroDECK's RPCS3 is never linked.
"""
import contextlib
import datetime
import json
import logging
import os
import shutil
import struct
import threading
from pathlib import Path

from . import folder_saves, ps3_games
from .process_lock import ProcessLock

log = logging.getLogger(__name__)

# What RPCS3 writes in game/ by itself: a folder of its own, and its lock files.
_OWN_FOLDERS = ('TEST12345', '$LOCKS', '\uff04LOCKS', '.LOCKS')
# Where a save goes that lost to the other side's, in the folder set aside.
REPLACED = 'ludo-replaced'
# Where a game folder goes that another one took the place of, beside its drive.
KEPT = 'ps3-before-ludo'
_RUNNING = 'Quit the game that is running first.'
# Before the name, not after: a save folder is known by how its name starts, so
# neither save sync nor a game takes a half-made copy for the save.
_PARTIAL = '.ludo-partial-'
# A game made whole from two, on its way to take the place of the one here.
_READY = '.ludo-ready-'
# RPCS3's folder of empty files that say which discs' own packages are installed.
MARKS = '\uff04locks'
# Where an install works, beside the drive (ps3_install).
WORK = '.ludo-ps3-install'
_MARGIN = 256 << 20
# Held by whatever reads or changes the PS3 drives: this, save sync, installs.
# Within this process; alone() is for the other Ludo of this machine.
LOCK = threading.RLock()


class LinkError(Exception):
    """Why the two drives could not be linked, for the user."""


@contextlib.contextmanager
def alone(lock_file):
    """Keep any other install or link on this machine away. Gives False, and
    changes nothing, when one is at it already."""
    lock_file = Path(lock_file)
    lock_file.parent.mkdir(parents=True, exist_ok=True)
    lock = ProcessLock(lock_file)
    held = lock.acquire()
    try:
        yield held
    finally:
        lock.release()


def children(folder, want=Path.is_dir):
    try:
        return sorted(p for p in Path(folder).iterdir()
                      if want(p) and not p.name.startswith((_PARTIAL, _READY)))
    except OSError:
        return []


def _out_of_reach(drive):
    """The first folder of ``drive`` that is there but can't be read, such as a
    link to a card that isn't in, or None. It would pass for an empty one."""
    drive = Path(drive)
    look = [drive, drive / 'game', drive / 'home']
    for user in children(drive / 'home'):
        look += [user, user / 'savedata', user / 'exdata', user / 'trophy',
                 *children(user / 'savedata')]
    for folder in look:
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    if entry.is_symlink() and not os.path.exists(entry.path):
                        return Path(entry.path)
        except FileNotFoundError:
            if folder.is_symlink():
                return folder
        except OSError:
            return folder
    return None


def _contents(drive):
    """{kind: {path relative to the drive: path}} of what a player would miss."""
    drive = Path(drive)
    found = {'games': [g for g in children(drive / 'game')
                       if g.name.upper() not in _OWN_FOLDERS],
             'saves': [], 'licences': [], 'trophies': []}
    for user in children(drive / 'home'):
        found['saves'] += [s for s in children(user / 'savedata')
                           if any(p.is_file() for p in s.rglob('*'))]
        found['trophies'] += children(user / 'trophy')
        found['licences'] += children(
            user / 'exdata', lambda p: p.is_file() and p.suffix.lower() in ('.rap', '.edat'))
    return {kind: {str(p.relative_to(drive)): p for p in paths}
            for kind, paths in found.items()}


def _same(a, b):
    """Do two save folders hold the same files, byte for byte?"""
    def files(top):
        return {str(p.relative_to(top)): p for p in Path(top).rglob('*') if p.is_file()}
    one, two = files(a), files(b)
    return one.keys() == two.keys() and all(
        one[n].read_bytes() == two[n].read_bytes() for n in one)


def _version(game):
    return ps3_games.read_sfo(Path(game) / 'PARAM.SFO').get('APP_VER', '')


def _unlocked(trophies):
    """How many trophies of a set are unlocked, from the TROPUSR.DAT RPCS3
    writes (Loader/TROPUSR.h there); 0 when it can't be read."""
    try:
        raw = (Path(trophies) / 'TROPUSR.DAT').read_bytes()
        magic, _unknown, tables = struct.unpack_from('>III', raw)
        if magic != 0x818F54AD:
            return 0
        count = 0
        for n in range(tables):
            kind, _size, _one, entries, at = struct.unpack_from('>IIIIQ', raw, 0x30 + n * 0x20)
            if kind == 6:       # 0x70 bytes each, with the state after the trophy's id
                count += sum(bool(struct.unpack_from('>I', raw, at + i * 0x70 + 0x14)[0])
                             for i in range(entries))
        return count
    except (OSError, struct.error):
        return 0


def _lacks(folder, other):
    """The files of ``other`` that ``folder`` has nothing for, relative to both.
    Not one whose own folder is a file in ``folder``, or the reverse. All of
    them when ``folder`` is None. A link to a folder counts as a file, unless
    ``folder`` has that folder too. Raises OSError for what can't be read."""
    out = []

    def look(rel):
        with os.scandir(other / rel) as entries:
            entries = sorted(entries, key=lambda e: e.name)
        for entry in entries:
            at = rel / entry.name
            here = folder and folder / at
            if entry.name.startswith(_PARTIAL):
                continue
            if entry.is_dir() and (here and here.is_dir() or not entry.is_symlink()
                                   and not (here and os.path.lexists(here))):
                look(at)
            elif (entry.is_file() or entry.is_symlink()) and not (here and os.path.lexists(here)):
                out.append(at)
    look(Path())
    return out


def _fill(folder, other, rels):
    """Give ``folder`` the files ``rels`` of ``other``, which keeps them. Each is
    there whole or not at all. On one disk they take no room. A link keeps
    leading where it did."""
    for rel in rels:
        src, dst = other / rel, folder / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        if src.is_symlink():
            dst.symlink_to(os.path.realpath(src))
            continue
        with contextlib.suppress(OSError):
            os.link(src, dst)
            continue
        partial = dst.with_name(_PARTIAL + dst.name)
        partial.unlink(missing_ok=True)
        try:
            shutil.copy2(src, partial)
            os.rename(partial, dst)
        except OSError:
            partial.unlink(missing_ok=True)
            raise


def _remove(path):
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    else:
        path.unlink(missing_ok=True)


def size_of(path):
    path = Path(path)
    if path.is_file():
        return path.stat().st_size
    return sum(p.lstat().st_size for p in path.rglob('*') if not p.is_dir())


def _hidden(drive, app):
    """Is ``drive`` in the data of another flatpak than ``app`` (its id, or ''
    for an emulator that isn't one)? A flatpak never sees those, even one that
    may read the whole home folder."""
    apps = os.path.realpath(Path.home() / '.var/app') + os.sep
    real = os.path.realpath(drive)
    return bool(app) and real.startswith(apps) and real[len(apps):].split(os.sep)[0] != app


def plan(core, own, apps=('', '')):
    """What linking the core's drive and standalone RPCS3's would take.

    ``apps``: the flatpak id of each of the two emulators, or ''.
    ``state``: 'linked', 'ready' (one side holds nothing: no need to ask),
    'ask' (both hold something) or 'unavailable' (a disk that is not here, a
    link of the user's own that leads nowhere, a folder that can't be read, or a
    drive the other emulator's sandbox hides from it). With 'ready' and 'ask',
    ``keep`` is the drive that stays and ``other`` the one to become a link;
    ``conflicts`` lists the saves of one game that differ: {'id', 'name',
    'own', 'core'}, the last two when each was written.
    """
    core, own = Path(core), Path(own)
    if core.exists() and own.exists() and os.path.samefile(core, own):
        return {'state': 'linked'}
    for drive in (core, own):
        if drive.is_symlink() and not drive.exists():
            return {'state': 'unavailable', 'path': str(drive)}
    # The core's folder appears with its first start; RPCS3's parent is there
    # unless vfs.yml names a disk that is not plugged in.
    if not own.exists() and not own.parent.is_dir():
        return {'state': 'unavailable', 'path': str(own)}
    for drive in (core, own):
        # A mount point can't be renamed, so no link could take its place.
        lost = drive if os.path.ismount(drive) else _out_of_reach(drive)
        if lost:
            return {'state': 'unavailable', 'path': str(lost)}
    held = {side: _contents(drive) for side, drive in (('core', core), ('own', own))}
    has = {side: any(kinds[k] for k in ('games', 'saves', 'licences'))
           for side, kinds in held.items()}
    core_stays = has['core'] and not has['own']
    if _hidden(core, apps[1]) if core_stays else _hidden(own, apps[0]):
        return {'state': 'unavailable', 'path': str(core if core_stays else own)}
    if core_stays:
        return {'state': 'ready', 'keep': core, 'other': own, 'conflicts': []}
    conflicts = []
    for name, theirs in held['core']['saves'].items():
        mine = held['own']['saves'].get(name)
        if mine and not _same(mine, theirs):
            title = ps3_games.read_sfo(mine / 'PARAM.SFO').get('TITLE')
            conflicts.append({'id': name, 'name': title or mine.name,
                              'own': folder_saves.unit_newest([mine]),
                              'core': folder_saves.unit_newest([theirs])})
    return {'state': 'ask' if has['core'] and has['own'] else 'ready',
            'keep': own, 'other': core, 'conflicts': conflicts}


def _copy(src, dst):
    """A whole copy of ``src`` beside ``dst``, to be renamed to it."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    partial = dst.with_name(_PARTIAL + dst.name)
    _remove(partial)
    try:
        if src.is_dir():
            shutil.copytree(src, partial, symlinks=True)
        else:
            shutil.copy2(src, partial)
    except OSError:
        with contextlib.suppress(OSError):
            _remove(partial)
        raise
    return partial


def _move(src, dst):
    """Rename ``src``, on one disk. A link keeps leading where it did."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    if src.is_symlink():
        dst.symlink_to(os.path.realpath(src))
        src.unlink()
    else:
        os.rename(src, dst)


def _put(src, dst, move):
    """``src`` at ``dst``, whole or not at all."""
    if move:
        try:
            _move(src, dst)
            return
        except OSError:
            pass        # another disk: copied, and the original stays aside
    os.rename(_copy(src, dst), dst)


def free_name(path):
    """``path``, or the same with a number when something is there."""
    n, name = 1, path
    while name.exists() or name.is_symlink():
        n += 1
        name = path.with_name(f'{path.name}-{n}')
    return name


def _aside_name(path):
    stamp = datetime.datetime.now().strftime('%Y%m%d-%H%M%S')
    return free_name(path.with_name(f'{path.name}.before-link-{stamp}'))


def _disk_of(path):
    """Where the disk holding ``path`` is mounted."""
    path = Path(os.path.realpath(path))
    while not os.path.ismount(path) and path != path.parent:
        path = path.parent
    return path


def link(core, own, choices=None, running=lambda: False, moved=None, apps=('', '')):
    """Link the two drives as plan() says; the drive that stays.

    ``choices``: {conflict id: 'own' or 'core'}, the save to go on with, for
    every conflict. ``running()`` says whether an emulator does: asked again
    once the copies are made, as they can take long, and before anything is
    taken from either drive. ``moved(title id, old drive, new drive, won)`` is
    told of each game brought over: ``won`` is None for one only the old drive
    had, and for one in both, whether the old drive's version was the newer.
    ``apps``: see plan(). Can be cut short and started again: each step leaves
    every save in one of the two drives, and the link comes last.
    Raises LinkError or OSError.
    """
    finish(core, own, moved)
    what = plan(core, own, apps)
    if what['state'] == 'linked':
        return Path(own)
    if what['state'] == 'unavailable':
        raise LinkError(f"{what['path']} is not available.")
    keep, other, choices = what['keep'], what['other'], choices or {}
    if any(choices.get(c['id']) not in ('own', 'core') for c in what['conflicts']):
        raise LinkError('Choose which save to keep first.')
    keep.mkdir(parents=True, exist_ok=True)
    other.parent.mkdir(parents=True, exist_ok=True)
    _check_links_work(other.parent, keep)
    if other.exists():
        _merge(keep, other, {c['id'] for c in what['conflicts']
                             if choices[c['id']] == 'core'}, running, moved)
    elif running():
        raise LinkError(_RUNNING)
    return _replace_by_link(keep, other)


def _check_links_work(folder, target):
    """Raise before anything is moved if ``folder`` can't hold a link (exFAT)."""
    probe = folder / f'.ludo-link-{os.getpid()}'
    probe.unlink(missing_ok=True)
    probe.symlink_to(target, target_is_directory=True)
    probe.unlink()


def beside(drive):
    """Where a title's folder can be made and kept: beside the drive, or in it
    when that is another disk, which a rename can't cross."""
    drive = Path(os.path.realpath(drive))
    games = Path(os.path.realpath(drive / 'game'))
    there = next((p for p in (games, drive) if p.is_dir()), drive.parent)
    if there.stat().st_dev == drive.parent.stat().st_dev:
        return drive.parent
    return games.parent


def put_back(drive):
    """Put back a title's folder that an install, cut short, had moved away."""
    by = beside(drive)
    work = by / WORK
    away = [(old, old.name) for old in children(work / 'old')]
    for note in children(work / 'kept', Path.is_file):
        away.append((by / KEPT / note.read_text(encoding='utf-8'), note.name))
    for old, title_id in away:
        target = Path(drive) / 'game' / title_id
        if old.is_dir() and not target.exists():
            os.rename(old, target)
            log.warning("PS3: put %s back after an install that was cut short", target)
    shutil.rmtree(work, ignore_errors=True)


def finish(core, own, moved=None):
    """End what an install or a link was cut short in, on either drive."""
    for drive, other in ((own, core), (core, own)):
        if drive and Path(drive).is_dir():
            put_back(drive)
            for path in (Path(drive) / 'game').glob(_PARTIAL + '*'):
                _remove(path)
            _swap_ready(Path(drive), other, moved)


def _swap_ready(drive, other, moved):
    """Put each game that is ready in its place; the one there goes to KEPT.
    What is known of it first: cut short, the game is still ready next time."""
    for made in sorted((drive / 'game').glob(_READY + '*')):
        here = made.with_name(made.name[len(_READY):])
        if not other and os.path.lexists(here):
            _remove(made)       # the other emulator is gone; this one's game is whole
            continue
        if moved and other:
            moved(here.name, other, drive, True)
        if os.path.lexists(here):
            _move(here, free_name(beside(drive) / KEPT / here.name))
        os.rename(made, here)


def _clear(drive):
    """Take away what an earlier try left half-made."""
    users = children(drive / 'home')
    for top in (drive / 'game', *(u / d for u in users for d in ('savedata', 'exdata', 'trophy'))):
        for path in list(top.rglob(_PARTIAL + '*')):
            _remove(path)


def _standing(path):
    """``path``, or the folder above it that is there."""
    while not path.exists():
        path = path.parent
    return path


def _one_disk(path, folder):
    return path.stat().st_dev == _standing(folder).stat().st_dev


def _check_room(copies):
    """Raise unless every disk has room for the [(folder, bytes to put in it)]."""
    needs = {}
    for folder, size in copies:
        folder = _standing(folder)
        disk = folder.stat().st_dev
        needs[disk] = folder, needs.get(disk, (folder, 0))[1] + size
    for folder, need in needs.values():
        if need + _MARGIN > shutil.disk_usage(folder).free:
            raise LinkError(f'Not enough free space: {(need + _MARGIN) / 1e9:.1f} GB needed.')


def _check_kept(drive):
    """Raise before anything is made if a game can't be moved to KEPT."""
    kept = beside(drive) / KEPT
    kept.mkdir(exist_ok=True)
    if kept.stat().st_dev != (drive / 'game').stat().st_dev:
        raise LinkError(f"{drive / 'game'} is a disk of its own.")


def _join(made, newer, older):
    """Make the folder ``made`` of a game in both drives."""
    made.mkdir()
    for d in newer.rglob('*'):      # a game may look for an empty one
        if d.is_dir() and not d.is_symlink():
            (made / d.relative_to(newer)).mkdir(parents=True, exist_ok=True)
    _fill(made, newer, _lacks(None, newer))
    _fill(made, older, _lacks(made, older))


def _merge(keep, other, wins, running, moved=None):
    """Bring what ``keep`` lacks from ``other``, and the saves in ``wins``."""
    _clear(keep)
    mine, theirs = _contents(keep), _contents(other)
    wins = wins | {rel for rel, path in theirs['trophies'].items() if rel in mine['trophies']
                   and _unlocked(path) > _unlocked(mine['trophies'][rel])}
    shared = [(mine['games'][rel], path) for rel, path in theirs['games'].items()
              if rel in mine['games']]
    newer = [(here, path) for here, path in shared if _version(path) > _version(here)]
    added = [(here, path, _lacks(here, path)) for here, path in shared if (here, path) not in newer]
    # Saves are copied; the rest moves, which takes no room on the same disk.
    copied, moving, room = [], [], [(keep, 0)]
    for kind, items in theirs.items():
        for rel, path in items.items():
            if rel in mine[kind] and rel not in wins:
                continue
            target = keep / rel
            if kind == 'saves' or rel in wins or not _one_disk(path.parent, target.parent):
                copied.append((kind, rel, path))
                room.append((target.parent, size_of(path)))
            else:
                moving.append((kind, rel, path))
    # What is on the same disk is linked.
    for here, path in newer:
        room += [(here.parent, size_of(top)) for top in (path, here)
                 if not _one_disk(top, here.parent)]
    for here, path, rels in added:
        if not _one_disk(path, here):
            room.append((here, sum((path / rel).lstat().st_size for rel in rels)))
    _check_room(room)
    if newer:
        _check_kept(keep)

    def told(kind, path):       # before the game itself: a kill between must not lose it
        if kind == 'games' and moved:
            moved(path.name, other, keep, None)
    made = {}       # {what is half-made or waits: its place}
    try:
        # First what takes long, and takes nothing away from either drive.
        for kind, rel, path in copied:
            if rel in wins:
                made[_copy(path, keep / rel)] = rel
            else:
                if kind == 'saves':     # a folder there without a file is no save
                    _remove(keep / rel)
                told(kind, path)
                _put(path, keep / rel, move=False)
        for here, path, rels in added:
            _fill(here, path, rels)
            if moved:
                moved(here.name, other, keep, False)
        for here, path in newer:
            whole = here.with_name(_PARTIAL + here.name)
            made[whole] = None
            _join(whole, path, here)
        if running():
            raise LinkError(_RUNNING)
        _bring_marks(keep, other, theirs['games'].values())
        for kind, rel, path in moving:
            told(kind, path)
            _put(path, keep / rel, move=True)
        for whole, rel in made.items():
            if rel:
                _replace(keep / rel, whole, other / REPLACED / rel)
            else:
                os.rename(whole, whole.with_name(_READY + whole.name[len(_PARTIAL):]))
        _swap_ready(keep, other, moved)
    finally:
        for whole in made:
            with contextlib.suppress(OSError):
                _remove(whole)


def _replace(target, whole, aside):
    """``whole`` in the place of ``target``, which goes to ``aside``."""
    aside, gone = free_name(aside), target.with_name(_PARTIAL + 'old-' + target.name)
    try:
        _move(target, aside)
    except OSError:     # another disk; what is being deleted must not pass for a save
        os.rename(_copy(target, aside), aside)
        os.rename(target, gone)
    try:
        os.rename(whole, target)
    except OSError:
        _put(aside, target, move=True)
        raise
    _remove(gone)


def _bring_marks(keep, other, games):
    """RPCS3 starts a disc's own packages again without its mark, and then
    refuses to run a game that is newer than they are."""
    ours, names = keep / 'game' / MARKS, tuple(g.name + '_v' for g in games)
    for mark in children(other / 'game' / MARKS, Path.is_file):
        if mark.name.startswith(names) and not (ours / mark.name).exists():
            ours.mkdir(parents=True, exist_ok=True)
            shutil.copy2(mark, ours / mark.name)


def _replace_by_link(keep, other):
    aside = None
    if other.is_symlink() or other.exists():
        aside = _aside_name(other)
        os.rename(other, aside)
    try:
        other.symlink_to(keep.resolve(), target_is_directory=True)
    except OSError:
        if aside:
            os.rename(aside, other)
        raise
    log.info("PS3: %s now links to %s%s", other, keep,
             f'; what was there is in {aside}' if aside else '')
    return keep


class Link:
    """The two drives on this machine, and what the user said about them.

    ``core`` and ``own`` are None when that emulator isn't here. ``record`` is
    the file that remembers the answer and the link made; ``running`` says
    whether either emulator runs; ``lock`` is the file for alone(); ``moved``
    and ``apps``: see link().
    """

    def __init__(self, core, own, record, running, lock, moved=None, apps=('', '')):
        self.core, self.own, self.moved, self.apps = core, own, moved, apps
        self.record, self.running, self.lock = Path(record), running, lock

    def _read(self):
        try:
            data = json.loads(self.record.read_text(encoding='utf-8'))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _write(self, **changes):
        self.record.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.record.with_name(self.record.name + '.tmp')
        tmp.write_text(json.dumps({**self._read(), **changes}), encoding='utf-8')
        os.replace(tmp, self.record)

    def _link(self, choices=None):
        keep = link(self.core, self.own, choices, self.running, self.moved, self.apps)
        made = self.core if Path(keep) == Path(self.own) else self.own
        self._write(link=str(made), disk=str(_disk_of(keep)), refused=False)

    def heal(self):
        """Make a normal folder again of a link of Ludo's whose drive is gone,
        so games start; saves come back with the sync. True if it did. Not when
        its whole disk is away: that one comes back."""
        said = self._read()
        path = Path(said['link']) if said.get('link') else None
        if (not path or not path.is_symlink() or path.exists()
                or not os.path.ismount(said.get('disk') or '/')):
            return False
        path.unlink()
        path.mkdir()
        self._write(link=None)
        log.warning("PS3: the drive %s linked to is gone; it is a folder again", path)
        return True

    @contextlib.contextmanager
    def _alone(self):
        """alone(), in this process too. What a disk refuses is a LinkError."""
        try:
            with LOCK, alone(self.lock) as ours:
                yield ours
        except OSError as e:
            raise LinkError(f'The PS3 folders could not be linked: {e}') from e

    def check(self, again=False):
        """Link what can be without asking. The question to ask, or None:
        {'conflicts': the saves to choose between}. ``again`` asks even if the
        user said no before. Raises LinkError.
        """
        with self._alone() as ours:
            if not ours or self.running():
                return None
            self.heal()
            finish(self.core, self.own, self.moved)
            if not self.core or not self.own:
                return None
            what = plan(self.core, self.own, self.apps)
            if what['state'] == 'ready':
                self._link()
            elif what['state'] == 'unavailable':
                log.warning("PS3: %s is not available; the folders stay apart", what['path'])
            elif what['state'] == 'ask' and (again or not self._read().get('refused')):
                return {'conflicts': what['conflicts']}
            return None

    def answer(self, accept, choices=None):
        """The user's answer to check()'s question. Raises LinkError."""
        with self._alone() as ours:
            if not accept:
                self._write(refused=True)
            elif not ours:
                raise LinkError('Another PS3 game is being installed.')
            elif self.running():
                raise LinkError(_RUNNING)
            elif self.core and self.own:
                self._link(choices)
