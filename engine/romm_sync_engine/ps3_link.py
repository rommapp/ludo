"""One PS3 hard drive for RetroArch's rpcs3 core and standalone RPCS3.

Both keep installed updates, DLC, licences and saves in a ``dev_hdd0`` of the
same layout. Linked, a game installed or saved in one is there in the other,
and there is one save to sync. Neither emulator's settings are written: one
``dev_hdd0`` becomes a symlink to the other.

A side that holds nothing is linked without asking. When both hold something,
the user is asked first, and RPCS3's drive takes in what it lacks. Nothing is
deleted: the folder a link replaces is renamed beside it, with the saves that
lost to another one inside.

RetroDECK's RPCS3 is never linked.
"""
import contextlib
import datetime
import json
import logging
import os
import shutil
import threading
from pathlib import Path

from . import folder_saves, ps3_games
from .process_lock import ProcessLock

log = logging.getLogger(__name__)

# What RPCS3 writes in game/ by itself: a folder of its own, and its lock files.
_OWN_FOLDERS = ('TEST12345', '$LOCKS', '\uff04LOCKS', '.LOCKS')
# Where a save goes that lost to the other side's, in the folder set aside.
REPLACED = 'ludo-replaced'
_RUNNING = 'Quit the game that is running first.'
# Before the name, not after: a save folder is known by how its name starts, so
# neither save sync nor a game takes a half-made copy for the save.
_PARTIAL = '.ludo-partial-'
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
                      if want(p) and not p.name.startswith(_PARTIAL))
    except OSError:
        return []


def _out_of_reach(drive):
    """The first folder of ``drive`` that is there but can't be read, such as a
    link to a card that isn't in, or None. It would pass for an empty one."""
    drive = Path(drive)
    look = [drive, drive / 'game', drive / 'home']
    for user in children(drive / 'home'):
        look += [user, user / 'savedata', user / 'exdata', user / 'trophy']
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
        found['saves'] += children(user / 'savedata')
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


def _put(src, dst, move):
    """``src`` at ``dst``, whole or not at all."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    if move:
        try:
            os.rename(src, dst)
            return
        except OSError:
            pass        # another disk: copied, and the original stays aside
    partial = dst.with_name(_PARTIAL + dst.name)
    if partial.is_dir():
        shutil.rmtree(partial)
    try:
        if src.is_dir():
            shutil.copytree(src, partial, symlinks=True)
        else:
            shutil.copy2(src, partial)
        os.rename(partial, dst)
    except OSError:
        if partial.is_dir():
            shutil.rmtree(partial, ignore_errors=True)
        else:
            partial.unlink(missing_ok=True)
        raise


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
    taken from either drive. ``moved(title id, old drive, new drive)`` is told
    of each game brought over. ``apps``: see plan(). Can be cut short and started again: each
    step leaves every save in one of the two drives, and the link comes last.
    Raises LinkError or OSError.
    """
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


def _merge(keep, other, wins, running, moved=None):
    """Bring what ``keep`` lacks from ``other``, and the saves in ``wins``."""
    mine, theirs = _contents(keep), _contents(other)
    todo = [(kind, rel, path) for kind, items in theirs.items() for rel, path in items.items()
            if rel not in mine[kind] or rel in wins]
    # Saves are copied; the rest moves, which takes no room on the same disk.
    same_disk = keep.stat().st_dev == other.stat().st_dev
    need = sum(size_of(path) for kind, _rel, path in todo if kind == 'saves' or not same_disk)
    if need + _MARGIN > shutil.disk_usage(keep).free:
        raise LinkError(f'Not enough free space: {(need + _MARGIN) / 1e9:.1f} GB needed.')

    def bring(kind, path, target, move):
        _put(path, target, move)
        if kind == 'games' and moved:
            moved(path.name, other, keep)
    # First what takes long and leaves both drives whole.
    later = []
    for kind, rel, path in todo:
        if rel in wins or (kind != 'saves' and same_disk):
            later.append((kind, rel, path))
        else:
            bring(kind, path, keep / rel, move=False)
    if running():
        raise LinkError(_RUNNING)
    for kind, rel, path in later:
        target = keep / rel
        if rel in wins and target.exists():
            _put(target, free_name(other / REPLACED / rel), move=True)
            if target.exists():     # copied to another disk
                shutil.rmtree(target)
        bring(kind, path, target, move=kind != 'saves')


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
