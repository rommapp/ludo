"""Newer builds of the RetroArch cores Ludo's games run on.

The libretro buildbot lists the CRC32 of every core it ships, so an installed
core that differs from it is out of date: the same test RetroArch's own Online
Updater makes. A core locked in RetroArch (its ``.lck`` file) is left alone, as
RetroArch leaves it.

Items have the shape updates.py describes.
"""
import json
import logging
import platform
import shutil
import time
import zlib
from pathlib import Path

from . import previous
from .paths import machine_cache_dir
from .updates import ROOM, CheckFailed, UpdateFailed, failure

log = logging.getLogger(__name__)

GROUP = 'cores'
_PREFIX = 'core:'
# What an ELF file says it runs on, for the processors the buildbot serves.
_ELF_MACHINE = {'x86_64': 62, 'amd64': 62, 'aarch64': 183, 'arm64': 183}


def is_locked(core_path):
    """``mgba_libretro.lck``, or ``mgba_libretro.so.lck`` up to RetroArch 1.20."""
    p = Path(core_path)
    return p.with_suffix('.lck').exists() or p.with_name(f'{p.name}.lck').exists()


def _for_another_machine(core_path):
    """A 32-bit RetroArch on a 64-bit system: the build for this system would
    replace a core that works with one it can't load."""
    wanted = _ELF_MACHINE.get(platform.machine().lower())
    with open(core_path, 'rb') as f:
        head = f.read(20)
    return bool(wanted and head[:4] == b'\x7fELF'
                and int.from_bytes(head[18:20], 'little') != wanted)


def _crc(path):
    crc = 0
    with open(path, 'rb') as f:
        while block := f.read(1 << 20):
            crc = zlib.crc32(block, crc)
    return f'{crc:08x}'


def cores_used(ra, games):
    """The cores that launch ``games``, each a (platform name, its slug, path),
    resolved as RetroArchInterface.build_launch_command does."""
    used, asked = set(), set()
    for platform_name, slug, path in games:
        folder = ra._system_slug_from_path(path)
        # The file's type can decide too; thousands of games come to a few asks.
        ask = (platform_name, slug, folder, Path(path).suffix.lower())
        if ask in asked:
            continue
        asked.add(ask)
        if ra.standalone_emulator_status(platform_name, slug):
            continue
        core, _ = ra.suggest_core_for_platform(
            platform_name, system_slug=folder, platform_slug=slug, rom_path=path)
        if core:
            used.add(core)
    return used


class CoreUpdates:
    group = GROUP

    def __init__(self, retroarch, games):
        """``games``: the downloaded ones, as cores_used() takes them."""
        self._ra, self._games = retroarch, games

    def _crcs(self, paths):
        """{path: crc} of ``paths``. A full set of cores is over a gigabyte, so
        each is read once and remembered until its file changes."""
        file = machine_cache_dir() / 'core_crcs.json'
        try:
            known = {p: s for p, s in json.loads(file.read_text(encoding='utf-8')).items()
                     if len(s) == 3}
        except (OSError, ValueError, TypeError, AttributeError):
            known = {}
        found = {}
        for path in paths:
            try:
                st = Path(path).stat()
                seen = known.get(path)
                if not seen or seen[:2] != [st.st_mtime_ns, st.st_size]:
                    seen = [st.st_mtime_ns, st.st_size, _crc(path)]
                found[path] = seen
            except OSError as e:
                log.warning("could not read %s: %s", path, e)
        if found != known:
            try:
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_text(json.dumps(found), encoding='utf-8')
            except OSError:
                pass
        return {path: seen[2] for path, seen in found.items()}

    def check(self):
        """The cores with a newer build. Raises CheckFailed when offline."""
        ra = self._ra
        if not ra.core_download_support()['available']:
            return []       # RetroDECK's cores come with RetroDECK
        folder = ra.find_writable_cores_directory()
        if folder:
            previous.clean(folder)
        used = cores_used(ra, self._games)
        log.info("[EMU-UPDATE] cores the downloaded games run on: %s",
                 ', '.join(sorted(used)) or 'none')
        installed = {}
        for name, path in ra.get_available_cores().items():
            if name not in used:
                continue
            why = self._untouchable(path)
            if why:
                log.info("[EMU-UPDATE] core %s left alone: %s", name, why)
            else:
                installed[name] = path
        if not installed:
            return []
        # Always the current list: against yesterday's, a core updated from
        # RetroArch today would look out of date.
        index = ra.list_downloadable_cores(force_refresh=True)
        if ra.core_index_unavailable():
            raise CheckFailed('the libretro buildbot did not answer')
        crcs = self._crcs([p for n, p in installed.items() if n in index])
        items, unknown = [], set()
        for name, path in installed.items():
            if name in index:
                crc = index[name]['crc']
                if path in crcs and crcs[path] != crc:
                    items.append(self._item(name, path, index[name]['date'], 0,
                                            lambda held: held.get('crc') == crc))
                continue
            try:
                release = ra.github_core_release(name)
            except CheckFailed as e:
                log.warning("[EMU-UPDATE] core %s: %s", name, e)
                unknown.add(_PREFIX + name)
                continue
            if release and self._day(path) < release['date']:
                items.append(self._item(name, path, release['date'], release['size'],
                                        lambda held: release['date'] <= held.get('day', '')))
        items.sort(key=lambda i: i['name'])
        if unknown:
            raise CheckFailed('GitHub did not answer', items, unknown)
        return items

    def _untouchable(self, path):
        """Why this core isn't replaced, or ''."""
        dest, path = self._ra.find_writable_cores_directory(), Path(path)
        return ('locked in RetroArch' if is_locked(path)
                # Loaded from another folder than downloads go to (a distro's
                # own cores): a new one would sit beside it, unused.
                else 'not in the folder downloads go to'
                if not dest or not path.parent.samefile(dest)
                else 'a link' if path.is_symlink()
                else 'for another processor' if _for_another_machine(path) else '')

    @staticmethod
    def _day(path):
        return time.strftime('%Y-%m-%d', time.gmtime(Path(path).stat().st_mtime))

    def _item(self, name, path, date, size, is_held=lambda held: False):
        # Cores carry no version: the day each was installed or built says it.
        held = previous.notes(_PREFIX + name).get('held')
        return {'id': _PREFIX + name, 'group': GROUP, 'name': name,
                'current': self._day(path), 'latest': date, 'size': size,
                **({'held': True} if held and is_held(held) else {})}

    def update(self, item, progress):
        """Install the newer build. progress(percent or None, done, total)."""
        name = item['id'][len(_PREFIX):]
        path = self._ra.get_available_cores().get(name)
        if not path:
            return failure(UpdateFailed('gone', 'It is no longer installed.'))
        # Asked again: the list may be a day old, and the core locked since.
        why = self._untouchable(path)
        if why:
            return failure(f'{path}: {why}')
        # The archive and the new core are both there before the old one goes.
        # The index gives no size; the new core is about as big as the old.
        if shutil.disk_usage(Path(path).parent).free < 2 * Path(path).stat().st_size + ROOM:
            return failure('Not enough free space', 'space')

        def step(done, total):
            # All of it here: what is left is to unpack and check it.
            progress(int(done * 100 / total) if total and done < total else None, done, total)
        r = self._ra.download_core(name, step, before_swap=previous.keep)
        if not r.get('success'):
            return failure(r.get('message') or '', r.get('why') or '')
        previous.note(item['id'])
        return {'success': True}

    # ── Going back ──────────────────────────────────────────────────────────

    def rollbacks(self):
        items = []
        for name, path in self._ra.get_available_cores().items():
            old = previous.kept(path)
            if old and not self._untouchable(path):
                items.append({**self._item(name, path, self._day(old), old.stat().st_size),
                              'since': previous.replaced_at(old)})
        return sorted(items, key=lambda i: i['name'])

    def rollback(self, item, progress):
        path = self._ra.get_available_cores().get(item['id'][len(_PREFIX):])
        if not path or not previous.kept(path):
            return failure(UpdateFailed('gone', 'There is no older version of it.'))
        why = self._untouchable(path)
        if why:
            return failure(f'{path}: {why}')
        held = {'crc': _crc(path), 'day': self._day(path)}
        previous.put_back(path)
        previous.note(item['id'], held=held)
        return {'success': True}

    def forget(self, item):
        path = self._ra.get_available_cores().get(item['id'][len(_PREFIX):])
        if path:
            previous.drop(path)
