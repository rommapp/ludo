"""Newer builds of the standalone emulators: PCSX2, RPCS3, Eden, Cemu...

One installed as a flatpak is flatpak_updates' business. An AppImage doesn't
tell its version without a display to run on, so it is recognised by its
content: the SHA-256 GitHub gives for each file of a release, the SHA-1 in the
zsync file an AppImage names in its own header (Eden's, which keeps the flavour
in use), or only the size for Ryujinx, whose site gives no checksum. A build no release accounts for is taken as older
only when its file is older than the newest release: a home-made or a newer one
stays.

Only the build Ludo launches is updated, in place, so everything that names its
path (Steam shortcuts, EmuDeck, the user's own pick) still finds it. The new
file is checked before it takes the old one's place.

Not covered: Xenia Canary, whose Linux build is an archive to unpack, and any
other build that isn't an AppImage or a flatpak.
"""
import hashlib
import json
import logging
import os
import platform
import re
import shutil
import struct
import time
from dataclasses import dataclass
from datetime import datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import urljoin

import requests

from . import emulator_build, previous, retrodeck_xemu, ryujinx, sync_core
from .flatpak_updates import Flatpak
from .paths import machine_cache_dir
from .updates import (GITHUB_ANSWER_LASTS, ROOM, CheckFailed, UpdateFailed, failure, gather,
                      https_only)

log = logging.getLogger(__name__)

GROUP = 'standalone'
_GITHUB = 'https://api.github.com/repos/'
# Ryubing's own Canary counts as one: its settings may be too new for the stable
# version, which would then start with none.
_RYUJINX_FORKS = 'canary|kenji'


@dataclass(frozen=True)
class Project:
    """Where an emulator's AppImages are published."""
    api: str            # the repo, in GitHub's API or one shaped like it
    asset: str          # its AppImage's name, a regular expression
    # Its releases come in no useful order: only the latest can be asked for.
    latest_only: bool = False
    # A build Ludo can use that isn't in the list is a nightly.
    nightly: bool = False
    # Files Ludo launches as this emulator that come from someone else: a
    # regular expression their names hold. Left to their own updaters.
    not_ours: str = ''


def projects(machine=None):
    """{key: Project} for this machine's processor."""
    arch = {'amd64': 'x86_64', 'arm64': 'aarch64'}.get(
        (machine or platform.machine()).lower(), (machine or platform.machine()).lower())
    if arch == 'x86_64':
        return {
            'pcsx2': Project(_GITHUB + 'PCSX2/pcsx2',
                             r'pcsx2-v[\w.]+-linux-appimage-x64-Qt\.AppImage', nightly=True),
            'rpcs3': Project(_GITHUB + 'RPCS3/rpcs3-binaries-linux',
                             r'rpcs3-.+_linux64\.AppImage', latest_only=True),
            'cemu': Project(_GITHUB + 'cemu-project/Cemu', r'Cemu-[\w.-]+-x86_64\.AppImage'),
            'ryujinx': Project('https://git.ryujinx.app/api/v1/repos/Ryubing/Ryujinx',
                               r'ryujinx-[\w.]+-x64\.AppImage', not_ours=_RYUJINX_FORKS),
        }
    if arch == 'aarch64':
        return {
            'armsx2': Project(_GITHUB + 'ARMSX2/ARMSX2', r'ARMSX2-.+-Linux-arm64\.AppImage'),
            'rpcs3': Project(_GITHUB + 'RPCS3/rpcs3-binaries-linux-arm64',
                             r'rpcs3-.+_linux_aarch64\.AppImage', latest_only=True),
            'ryujinx': Project('https://git.ryujinx.app/api/v1/repos/Ryubing/Ryujinx',
                               r'ryujinx-[\w.]+-arm64\.AppImage', not_ours=_RYUJINX_FORKS),
        }
    return {}


@dataclass
class Build:
    """A published AppImage."""
    version: str
    published: float    # seconds since 1970
    url: str
    size: int
    sha256: str = ''
    sha1: str = ''
    nightly: bool = False

    def matches(self, seen):
        """Is it the installed file ``seen``, as _Files.read gives it?"""
        if self.sha256:
            return seen['sha256'] == self.sha256
        if self.sha1:
            return seen['sha1'] == self.sha1
        return seen['size'] == self.size    # Ryujinx's site gives no checksum


@dataclass(frozen=True)
class Known:
    """What is remembered of a build once recognised."""
    version: str
    nightly: bool       # or one installed by someone who follows them
    published: float


def _numbers(version):
    """(2, 9, 263) for "v2.9.263", None for a version said another way."""
    return (tuple(map(int, re.findall(r'\d+', version)))
            if re.fullmatch(r'v?\d+(\.\d+)+(-\d+)?', version) else None)


def _newest(builds):
    """By version where they all have one: PCSX2's builds are not published in
    their order, and a fix for an old release comes out after newer ones."""
    if not builds:
        return None
    by_number = all(_numbers(b.version) for b in builds)
    return max(builds, key=lambda b: _numbers(b.version) if by_number else b.published)


# ── What is published ───────────────────────────────────────────────────────

def _get(url, **kw):
    try:
        r = requests.get(url, timeout=(5, 20), **kw)
        r.raise_for_status()
        https_only(r)
        return r
    except requests.RequestException as e:
        raise CheckFailed(f'{url}: {e}')


_asked = {}     # {project: (when, its builds)}


def _published(project):
    """The project's builds for this machine, as of a few minutes ago at most."""
    when, builds = _asked.get(project, (0, None))
    if builds is None or time.monotonic() - when >= GITHUB_ANSWER_LASTS:
        builds = _ask(project)
        _asked[project] = time.monotonic(), builds
    return builds


def _ask(project):
    answers = []
    try:
        answers.append(_get(f'{project.api}/releases/latest').json())
        if not project.latest_only:
            # GitHub's name for the page size, then Forgejo's.
            answers += _get(f'{project.api}/releases',
                            params={'per_page': 50, 'limit': 50}).json()
        builds = {}
        for r in answers:
            for a in [] if r.get('draft') or not r.get('published_at') else r['assets']:
                if not re.fullmatch(project.asset, a['name']):
                    continue
                algo, _, digest = (a.get('digest') or '').partition(':')
                tag = r['tag_name']
                builds[a['browser_download_url']] = Build(
                    # RPCS3 tags with a commit and puts the version in the name.
                    version=(r.get('name') or tag) if tag.startswith('build-') else tag,
                    published=datetime.fromisoformat(
                        r['published_at'].replace('Z', '+00:00')).timestamp(),
                    url=a['browser_download_url'], size=a['size'],
                    sha256=digest if algo == 'sha256' else '',
                    nightly=bool(r.get('prerelease')))
        if not builds:
            # Renamed files would otherwise read as "up to date" for ever.
            log.warning("[EMU-UPDATE] %s: no file is named like %s", project.api, project.asset)
        return list(builds.values())
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        raise CheckFailed(f'{project.api}: unexpected answer ({e})')


def update_url(appimage):
    """The zsync file this AppImage says its updates are at, or ''.

    It is the text of the ELF section .upd_info, "zsync|<url>". Other ways to
    say it, by naming a GitHub repo, are left to the projects above.
    """
    try:
        with open(appimage, 'rb') as f:
            head = f.read(64)
            if head[:6] != b'\x7fELF\x02\x01':
                return ''
            table, = struct.unpack_from('<Q', head, 0x28)
            entry, count, names_at = struct.unpack_from('<HHH', head, 0x3A)
            f.seek(table)
            raw = f.read(entry * count)
            sections = [struct.unpack_from('<IIQQQQ', raw, i * entry) for i in range(count)]
            f.seek(sections[names_at][4])
            names = f.read(min(sections[names_at][5], 1 << 16))
            for s in sections:
                if names[s[0]:].split(b'\0', 1)[0] == b'.upd_info':
                    f.seek(s[4])
                    kind, _, url = (f.read(min(s[5], 4096)).split(b'\0', 1)[0]
                                    .decode('utf-8', 'replace').partition('|'))
                    return url if kind == 'zsync' and url.startswith('https://') else ''
    except (OSError, struct.error, IndexError, ValueError, OverflowError, MemoryError):
        pass            # a damaged table: its sizes can be anything
    return ''


def _zsync_build(url):
    """The Build a zsync file describes. Its header is text, then a blank line."""
    # Streamed and dropped after its start rather than asked for in part: Eden's
    # server leaves the date out of a partial answer.
    with _get(url, stream=True) as r:
        try:
            head = next(r.iter_content(2048), b'').split(b'\n\n', 1)[0].decode('latin-1')
        except requests.RequestException as e:
            raise CheckFailed(f'{url}: {e}')
        modified = r.headers.get('Last-Modified')
    said = dict(line.split(': ', 1) for line in head.splitlines() if ': ' in line)
    try:
        published = parsedate_to_datetime(modified)
        name = said.get('Filename', '')
        found = re.search(r'v\d+(\.\d+)+(-rc\d+)?', name)
        link = urljoin(url, said['URL'])
        if not link.startswith('https://') or not re.fullmatch('[0-9a-f]{40}', said['SHA-1']):
            raise ValueError('no usable link or checksum')
        return Build(version=found.group(0) if found else published.strftime('%Y-%m-%d'),
                     published=published.timestamp(), url=link,
                     size=int(said['Length']), sha1=said['SHA-1'])
    except (KeyError, ValueError, TypeError) as e:
        raise CheckFailed(f'{url}: unexpected answer ({e})')


# ── What is installed ───────────────────────────────────────────────────────

class _Files:
    """The checksums of the AppImages here, each read once, and the versions
    recognised so far: a release leaves the list, a build of it can stay."""

    def __init__(self):
        self._file = machine_cache_dir() / 'standalone_builds.json'
        try:
            saved = json.loads(self._file.read_text(encoding='utf-8'))
            self._seen = {p: s for p, s in saved['files'].items()
                          if {'mtime', 'size', 'sha256', 'sha1'} <= set(s)}
            self._versions = {h: v for h, v in saved['versions'].items() if len(v) == 3}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            self._seen, self._versions = {}, {}

    def _save(self):
        try:
            self._file.parent.mkdir(parents=True, exist_ok=True)
            self._seen = {p: s for p, s in self._seen.items() if os.path.exists(p)}
            self._file.write_text(json.dumps(
                {'files': self._seen, 'versions': self._versions}), encoding='utf-8')
        except OSError:
            pass

    def read(self, path):
        st = os.stat(path)
        seen = self._seen.get(str(path))
        if not seen or (seen['mtime'], seen['size']) != (st.st_mtime_ns, st.st_size):
            sha256, sha1 = hashlib.sha256(), hashlib.sha1()
            with open(path, 'rb') as f:
                while block := f.read(1 << 20):
                    sha256.update(block)
                    sha1.update(block)
            seen = {'mtime': st.st_mtime_ns, 'size': st.st_size,
                    'sha256': sha256.hexdigest(), 'sha1': sha1.hexdigest()}
            self._seen[str(path)] = seen
            self._save()
        return seen

    def recognised(self, seen):
        """What is Known of this file, or None."""
        known = self._versions.get(seen['sha256'])
        return Known(*known) if known else None

    def recognise(self, seen, build, nightly=False):
        """``nightly``: it was installed by someone who follows them."""
        before = self.recognised(seen)
        known = [build.version, bool(build.nightly or nightly or before and before.nightly),
                 build.published]
        if self._versions.get(seen['sha256']) != known:
            self._versions[seen['sha256']] = known
            self._save()


# ── The two together ────────────────────────────────────────────────────────

class StandaloneUpdates:
    group = GROUP

    def __init__(self, settings, env):
        self._settings = settings
        self._flatpak = Flatpak(env)
        self._files = _Files()

    def _specs(self):
        return {**sync_core.STANDALONE_EMULATORS, **sync_core.OPTIONAL_STANDALONE_EMULATORS}

    def _executable(self, key):
        """The build of ``key`` that Ludo launches, or ''."""
        return sync_core.find_standalone_executable(key, self._specs()[key], self._settings)

    def _usable(self, key, path):
        return sync_core.standalone_usable(self._specs()[key], str(path))

    def check(self):
        for folder in sync_core._standalone_appimage_dirs():
            previous.clean(folder)
        return gather({f'{GROUP}:{key}': lambda key=key: self._item(key)
                       for key in self._specs()})

    def _item(self, key):
        exe = self._executable(key)
        if not exe or exe == retrodeck_xemu.EXECUTABLE:
            return None         # RetroDECK's own come with RetroDECK
        if exe.startswith('flatpak:'):
            newer = self._flatpak.newer(exe.split(':', 1)[1], f'{GROUP}:{key}')
        else:
            found = self._newer(key, exe)
            newer = found and {'current': found[1], 'latest': found[0].version,
                               'size': found[0].size,
                               **({'held': True} if self._held(key, found[0]) else {})}
        return newer and {'id': f'{GROUP}:{key}', 'group': GROUP,
                          'name': self._specs()[key]['name'], **newer}

    @staticmethod
    def _held(key, build):
        held = previous.notes(f'{GROUP}:{key}').get('held')
        return isinstance(held, dict) and build.matches(held)

    @staticmethod
    def _untouchable(path):
        """Why this file isn't replaced, or ''."""
        return ('is not an AppImage' if not emulator_build.is_appimage(path)
                else 'is read-only' if not (os.access(path, os.W_OK)
                                            and os.access(path.parent, os.W_OK)) else '')

    def _newer(self, key, exe):
        """(the Build to install, the version here or '', whether nightlies are
        followed) or None."""
        path = Path(os.path.realpath(exe))
        why = self._untouchable(path)
        if why:
            log.info("[EMU-UPDATE] %s left alone: %s %s", key, path, why)
            return None
        url, project = update_url(path), projects().get(key)
        if url:
            builds = [_zsync_build(url)]
        elif project and not (project.not_ours and re.search(
                project.not_ours, f'{exe} {path.name}'.rsplit('/', 1)[-1], re.I)):
            builds = _published(project)
        else:
            log.info("[EMU-UPDATE] %s left alone: nowhere known to update %s from", key, path)
            return None
        seen = self._files.read(path)
        here = next((b for b in builds if b.matches(seen)), None)
        if here:
            self._files.recognise(seen, here)
        known = self._files.recognised(seen)
        # A nightly is followed by the newest of all, a release by a release.
        nightly = (known.nightly if known else bool(
            project and project.nightly and self._usable(key, exe)))
        newest = _newest([b for b in builds if url or nightly or not b.nightly])
        if not newest or newest is here:
            return None
        if not url and not newest.sha256 and (project.api.startswith(_GITHUB) or not known):
            # Ryujinx's site gives no checksum: there, a file not recognised can
            # also be a fork under another name.
            log.warning("[EMU-UPDATE] %s left alone: %s comes without a checksum",
                        key, newest.url)
            return None
        # A build recognised before can be gone from the list: replaced by a newer
        # one, or withdrawn, and then the newest there is would be older.
        older = (_newest([known, newest]) is newest if known
                 else path.stat().st_mtime < newest.published)
        # Says why one isn't offered: a build not recognised is judged by date.
        log.info("[EMU-UPDATE] %s: %s is %s, the newest is %s%s", key, path,
                 known.version if known else 'an unknown build', newest.version,
                 '' if older else ', not newer')
        return (newest, known.version if known else '', nightly) if older else None

    # ── Installing ──────────────────────────────────────────────────────────

    def update(self, item, progress):
        r = self._update(item, progress)
        if r['success'] and not r.get('unchanged'):
            self._ryujinx_settings(item, ryujinx.keep_settings)
        return r

    def _ryujinx_settings(self, item, do):
        """Ryujinx alone drops settings a newer version wrote, to start with none."""
        key = item['id'].split(':', 1)[1]
        if key == 'ryujinx':
            try:
                do(ryujinx.data_dir_for(self._executable(key), self._settings))
            except OSError as e:
                log.warning("[EMU-UPDATE] Ryujinx's settings: %s", e)

    def _update(self, item, progress):
        key = item['id'].split(':', 1)[1]
        exe = self._executable(key)
        if not exe or exe == retrodeck_xemu.EXECUTABLE:
            return failure(UpdateFailed('gone', 'It is no longer installed.'))
        if exe.startswith('flatpak:'):
            return self._flatpak.update(exe.split(':', 1)[1], progress, item['id'])
        try:
            # Looked up again: the list may be a day old, and its links gone.
            path = Path(os.path.realpath(exe))
            why = self._untouchable(path)
            if why:
                return failure(f'{path} {why}')
            found = self._newer(key, exe)
            if not found:
                return {'success': True, 'unchanged': True}
            self._replace(key, path, found[0], found[2], progress)
        except (CheckFailed, UpdateFailed, OSError, requests.RequestException) as e:
            _asked.clear()      # its link may be what failed
            return failure(e)
        previous.note(item['id'])
        return {'success': True, 'latest': found[0].version}

    # ── Going back ──────────────────────────────────────────────────────────

    def rollbacks(self):
        items = []
        for key in self._specs():
            try:
                old = self._rollback_of(key)
            except (CheckFailed, OSError) as e:
                log.warning("[EMU-UPDATE] %s: what it was before is unknown: %s", key, e)
                continue
            if old:
                items.append({'id': f'{GROUP}:{key}', 'group': GROUP,
                              'name': self._specs()[key]['name'], **old})
        return items

    def _rollback_of(self, key):
        exe = self._executable(key)
        if not exe or exe == retrodeck_xemu.EXECUTABLE:
            return None
        if exe.startswith('flatpak:'):
            return self._flatpak.rollback_of(exe.split(':', 1)[1], f'{GROUP}:{key}')
        path = Path(os.path.realpath(exe))
        old = previous.kept(path)
        if not old or self._untouchable(path) \
                or self._files.read(old)['sha256'] == self._files.read(path)['sha256']:
            return None         # the same: the user put it back themselves
        return {'current': self._version(path), 'latest': self._version(old),
                'size': old.stat().st_size, 'since': previous.replaced_at(old)}

    def _version(self, path):
        """Its version when recognised, else the day of its file."""
        known = self._files.recognised(self._files.read(path))
        return known.version if known else datetime.fromtimestamp(
            path.stat().st_mtime).strftime('%Y-%m-%d')

    def rollback(self, item, progress):
        r = self._rollback(item, progress)
        if r['success']:
            self._ryujinx_settings(item, ryujinx.settings_back)
        return r

    def _rollback(self, item, progress):
        key = item['id'].split(':', 1)[1]
        exe = self._executable(key)
        if exe.startswith('flatpak:'):
            return self._flatpak.rollback(exe.split(':', 1)[1], item['id'], progress)
        path = Path(os.path.realpath(exe)) if exe else None
        if not path or not previous.kept(path):
            return failure(UpdateFailed('gone', 'There is no older version of it.'))
        why = self._untouchable(path)
        if why:
            return failure(f'{path} {why}')
        try:
            held = self._files.read(path)
            previous.put_back(path)
        except OSError as e:
            return failure(e)
        previous.note(item['id'], held=held)
        return {'success': True}

    def forget(self, item):
        exe = self._executable(item['id'].split(':', 1)[1])
        if exe.startswith('flatpak:'):
            previous.note(item['id'])
        elif exe:
            previous.drop(os.path.realpath(exe))

    def _replace(self, key, path, build, nightly, progress):
        if shutil.disk_usage(path.parent).free < build.size + ROOM:
            raise UpdateFailed('space', f'{build.size / 1e6:.0f} MB needed')
        # Beside the old one, for the swap to be a rename: a launch meanwhile
        # finds one or the other, never half a file.
        part = path.with_name(f'.{path.name}.ludo-part')
        log.info("[EMU-UPDATE] %s: %s to %s", key, build.url, path)
        part.unlink(missing_ok=True)        # left by a shutdown
        try:
            sha256, sha1, done = hashlib.sha256(), hashlib.sha1(), 0
            with requests.get(build.url, stream=True, timeout=(10, 60)) as r, \
                    open(part, 'xb') as f:
                r.raise_for_status()
                https_only(r)
                for block in r.iter_content(1 << 14):
                    f.write(block)
                    sha256.update(block)
                    sha1.update(block)
                    done += len(block)
                    if done > build.size:
                        raise UpdateFailed('damaged', 'The download is too big.')
                    progress(int(done * 100 / build.size), done, build.size)
                # On the disk before it takes the old one's place.
                f.flush()
                os.fsync(f.fileno())
            progress(None, done, build.size)
            seen = {'size': done, 'sha256': sha256.hexdigest(), 'sha1': sha1.hexdigest()}
            if done != build.size or not build.matches(seen) \
                    or not emulator_build.is_appimage(part):
                raise UpdateFailed('damaged', 'The download is damaged.')
            part.chmod(path.stat().st_mode | 0o100)
            if self._usable(key, path) and not self._usable(key, part):
                raise UpdateFailed('unusable', 'Ludo cannot use this new version yet.')
            previous.keep(path)
            os.replace(part, path)
        finally:
            part.unlink(missing_ok=True)
        self._files.recognise(self._files.read(path), build, nightly)
