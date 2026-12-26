"""Updates of standalone emulators: which AppImage is older, and the swap.

Run with `python3 engine/tests/test_standalone_updates.py`; HTTP is stubbed.
"""
import hashlib
import itertools
import os
import struct
import sys
import tempfile
import time
from pathlib import Path
from unittest import mock

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from romm_sync_engine import standalone_updates as su  # noqa: E402
from romm_sync_engine.updates import CheckFailed, Interrupted  # noqa: E402

FAILURES = []
API = 'https://api/p'
ZSYNC = 'https://eden/latest/Eden-deck.AppImage.zsync'


def check(label, got, want):
    if got != want:
        FAILURES.append(label)
    print(('ok  ' if got == want else 'FAIL'), label, '' if got == want else f'{got!r} != {want!r}')


def appimage(body, update_info=b''):
    """An AppImage's header, with its update information in a section."""
    names = b'\0.upd_info\0.shstrtab\0'
    info_at = 64
    names_at = info_at + len(update_info)
    table = names_at + len(names)
    head = bytearray(64)
    head[:6], head[8:11] = b'\x7fELF\x02\x01', b'AI\x02'
    struct.pack_into('<Q', head, 0x28, table)
    struct.pack_into('<HHH', head, 0x3A, 64, 3, 2)

    def section(name, at, size):
        return struct.pack('<IIQQQQ', name, 1, 0, 0, at, size).ljust(64, b'\0')
    return (bytes(head) + update_info + names + section(0, 0, 0)
            + section(1, info_at, len(update_info)) + section(11, names_at, len(names)) + body)


class Response:
    url, history, status = 'https://x', (), 200

    def __init__(self, content=b'', data=None, headers=None):
        self.content, self.data, self.headers = content, data, headers or {}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass

    def raise_for_status(self):
        if self.status >= 400:
            raise requests.HTTPError(str(self.status))

    def close(self):
        pass

    def json(self):
        return self.data

    def iter_content(self, size):
        return (self.content[i:i + size] for i in range(0, len(self.content), size))


class Web:
    """url -> Response; anything else is unreachable."""

    def __init__(self):
        self.pages = {}

    def get(self, url, **kw):
        if url not in self.pages:
            raise requests.ConnectionError(url)
        return self.pages[url]

    def releases(self, *releases, latest=0):
        """[(tag, day of December, content, nightly)], newest first."""
        listed = []
        for tag, day, content, nightly in releases:
            url = f'https://dl/{tag}'
            self.pages[url] = Response(content)
            listed.append({'tag_name': tag, 'name': f'name {tag}', 'prerelease': nightly,
                           'published_at': f'2026-12-{day:02}T00:00:00Z', 'assets': [
                               {'name': 'x.AppImage', 'browser_download_url': url,
                                'size': len(content), 'digest':
                                f'sha256:{hashlib.sha256(content).hexdigest()}'},
                               {'name': 'x.exe', 'browser_download_url': 'no', 'size': 1}]})
        self.pages[f'{API}/releases'] = Response(data=listed)
        self.pages[f'{API}/releases/latest'] = Response(data=listed[latest])
        su._asked.clear()


def main():
    with tempfile.TemporaryDirectory() as t:
        root = Path(t)
        web = Web()
        exe = {}                    # key -> path or 'flatpak:<id>'
        too_old = set()             # contents Ludo can't use
        project = su.Project(API, r'x\.AppImage')

        class Updates(su.StandaloneUpdates):
            def _specs(self):
                return {k: {'name': k.upper()} for k in exe}

            def _executable(self, key):
                return exe[key]

            def _usable(self, key, path):
                return Path(path).read_bytes() not in too_old

        apps = root / 'apps'
        apps.mkdir()
        file = apps / 'emu.AppImage'
        exe['emu'] = str(file)
        V1, V2, N3, N4 = (appimage(b'%d' % n) for n in range(1, 5))
        with mock.patch.object(su, 'machine_cache_dir', lambda: root / 'cache'), \
                mock.patch.object(su.previous, 'machine_cache_dir', lambda: root / 'cache'), \
                mock.patch.object(su.requests, 'get', web.get), \
                mock.patch.object(su.sync_core, '_standalone_appimage_dirs', lambda: []), \
                mock.patch.object(su, 'projects', lambda: {'emu': project}):

            puts = itertools.count(int(time.time()))

            def put(content, day=None):
                file.write_bytes(content)
                file.chmod(0o755)
                at = next(puts)     # its own second, however coarse the clock
                os.utime(file, (at, at))
                if day:
                    at = su.datetime.fromisoformat(f'2026-12-{day:02}T00:00:00+00:00').timestamp()
                    os.utime(file, (at, at))

            def offered():
                su._asked.clear()
                return [(i['current'], i['latest']) for i in Updates(None, {}).check()]

            web.releases(('n4', 9, N4, True), ('n3', 8, N3, True), ('v2', 7, V2, False),
                         ('v1', 1, V1, False), latest=2)
            put(V1)
            check('a release follows releases', offered(), [('v1', 'v2')])
            put(V2)
            check('the newest release', offered(), [])
            put(N3)
            check('a nightly follows nightlies', offered(), [('n3', 'n4')])
            put(N4)
            check('the newest nightly', offered(), [])

            other = appimage(b'home-made')
            put(other, day=20)
            check('an unknown build newer than all of them stays', offered(), [])
            put(other, day=2)
            check('an unknown older one', offered(), [('', 'v2')])
            project = su.Project(API, r'x\.AppImage', nightly=True)
            check('of an emulator used as nightlies', offered(), [('', 'n4')])
            too_old.add(other)
            check('but a release when Ludo cannot use it', offered(), [('', 'v2')])
            project = su.Project(API, r'x\.AppImage')

            # n3 leaves the list: still known, as an older nightly.
            put(N3, day=20)
            offered()
            web.releases(('n4', 9, N4, True), ('v2', 7, V2, False), latest=1)
            check('recognised before', offered(), [('n3', 'n4')])

            put(b'#!/bin/sh\n')
            check('not an AppImage', offered(), [])

            put(V1)
            web.releases(('v2', 7, V2, False), ('v1', 1, V1, False))
            web.pages[f'{API}/releases/latest'].data['assets'][0].pop('digest')
            check('GitHub gives no checksum: not taken', offered(), [])

            # PCSX2 publishes out of order: the version decides, not the day.
            web.releases(('v2.9.28', 9, N3, True), ('v2.9.33', 8, N4, True),
                         ('v2.8.2', 10, V2, False), latest=2)
            put(N4)
            check('a lower version published later', offered(), [])
            put(N3)
            check('the higher one', offered(), [('v2.9.28', 'v2.9.33')])
            web.releases(('0.0.44-20783', 9, V2, False), ('0.0.44-9999', 8, V1, False))
            put(V1)
            check('numbers, not text', offered(), [('0.0.44-9999', '0.0.44-20783')])

            # Whoever follows nightlies still does after a stable one.
            web.releases(('v3.1', 9, N4, True), ('v3.0', 8, V2, False), ('v2.9', 7, N3, True), latest=1)
            put(N3)
            web.releases(('v3.0', 8, V2, False), ('v2.9', 7, N3, True))
            u = Updates(None, {})
            u.update(u.check()[0], lambda *a: None)
            check('the stable one is installed', file.read_bytes(), V2)
            web.releases(('v3.1', 9, N4, True), ('v3.0', 8, V2, False), latest=1)
            check('and the next nightly offered', offered(), [('v3.0', 'v3.1')])

            # Ryujinx's site gives no checksum.
            plain = su.Project('https://site/api', r'x\.AppImage')
            for r in ('releases', 'releases/latest'):
                web.pages[f'https://site/api/{r}'] = web.pages[f'{API}/{r}']
            rel = web.pages[f'{API}/releases'].data
            for r in rel:
                r['assets'][0].pop('digest')
            with mock.patch.object(su, 'projects', lambda: {'emu': plain}):
                put(other + b'longer', day=1)
                check('no checksum: only from a build we know', offered(), [])

            web.releases(('v2', 7, V2, False))
            web.pages[f'{API}/releases'].data[0]['published_at'] = None
            web.pages[f'{API}/releases/latest'] = web.pages[f'{API}/releases']
            web.pages[f'{API}/releases/latest'] = Response(data=web.pages[f'{API}/releases'].data[0])
            check('a release without a date', offered(), [])

            for text in ('[]', '{"files": {"a": 1}, "versions": {}}', '{"files": [], "versions": []}'):
                (root / 'cache' / 'standalone_builds.json').write_text(text)
                check(f'a cache that makes no sense: {text}', offered(), [])

            # v2 is withdrawn: v1 is the newest there is, not an update.
            web.releases(('v2', 7, V2, False), ('v1', 1, V1, False))
            put(V2)
            offered()
            web.releases(('v1', 1, V1, False))
            check('never back to an older one', offered(), [])

            web.releases(('v2', 7, V2, False), ('v1', 1, V1, False))
            put(V1)
            file.chmod(0o555)
            check('a read-only one is left alone', offered(), [])
            file.chmod(0o755)
            exe['odd'] = str(root / 'missing')
            with mock.patch.object(su.emulator_build, 'is_appimage', lambda p: True), \
                    mock.patch.object(su.StandaloneUpdates, '_untouchable', lambda *a: ''), \
                    mock.patch.object(su, 'projects', lambda: {'emu': project, 'odd': project}):
                try:
                    Updates(None, {}).check()
                    check('one unreadable file is told', False, True)
                except su.CheckFailed as e:
                    check('one unreadable file spares the others',
                          ([i['latest'] for i in e.items], e.unknown), (['v2'], {'standalone:odd'}))
            del exe['odd']

            forks = su.Project(API, r'x\.AppImage', not_ours='canary|kenji')
            put(V1, day=1)
            web.releases(('v2', 7, V2, False))
            with mock.patch.object(su, 'projects', lambda: {'emu': forks}):
                check('a build of the project', offered(), [('v1', 'v2')])
                fork = apps / 'Kenji-NX-2.0.AppImage'
                fork.write_bytes(V1)
                os.utime(fork, (1, 1))
                exe['emu'] = str(fork)
                check('a fork is left alone', offered(), [])
                fork.unlink()
                exe['emu'] = str(file)

            # ── GitHub takes only so many questions ──
            web.releases(('v2', 7, V2, False), ('v1', 1, V1, False))
            put(V1)
            u, asked, clock = Updates(None, {}), [], [1000]

            def count(url, **kw):
                asked.append(url)
                return web.get(url, **kw)
            with mock.patch.object(su.requests, 'get', count), \
                    mock.patch.object(su.time, 'monotonic', lambda: clock[0]):
                u.check()
                once = len(asked)
                item = Updates(None, {}).check()[0]
                check('looked at twice, asked once', len(asked), once)
                clock[0] += su.GITHUB_ANSWER_LASTS
                u.check()
                check('asked again later', len(asked), 2 * once)
                good, web.pages['https://dl/v2'] = web.pages['https://dl/v2'], Response(b'')
                u.update(item, lambda *a: None)
                check('from what was just asked', asked[2 * once:], ['https://dl/v2'])
                web.pages['https://dl/v2'] = good
                u.update(item, lambda *a: None)
                check('asked again after a failure', len(asked), 3 * once + 2)
            check('and installed', file.read_bytes(), V2)
            u.forget(item)

            # ── the swap ──
            put(V1)
            web.releases(('v2', 7, V2, False), ('v1', 1, V1, False))
            u, steps = Updates(None, {}), []
            item = u.check()[0]
            check('the item', item, {'id': 'standalone:emu', 'group': 'standalone', 'name': 'EMU',
                                     'current': 'v1', 'latest': 'v2', 'size': len(V2)})
            link = root / 'link.AppImage'
            link.symlink_to(file)
            exe['emu'] = str(link)
            web.pages['https://dl/v2'] = Response(V2[:-1] + b'?')
            r = u.update(item, lambda *a: steps.append(a))
            check('a damaged download', (r['success'], r['why']), (False, 'damaged'))
            check('leaves the old one', file.read_bytes(), V1)
            web.pages['https://dl/v2'] = Response(V2 * 50)
            r = u.update(item, lambda *a: None)
            check('one that never ends', (r['why'], r['message']),
                  ('damaged', 'The download is too big.'))
            web.pages['https://dl/v2'] = Response(V2)
            for page in ({'url': 'http://elsewhere/v2'},
                         {'history': (mock.Mock(url='http://on/the/way'),)}):
                web.pages['https://dl/v2'] = Response(V2)
                vars(web.pages['https://dl/v2']).update(page)
                check(f'no HTTPS, no update: {list(page)}',
                      u.update(item, lambda *a: None)['success'], False)
            part = apps / '.emu.AppImage.ludo-part'
            part.write_bytes(b'left by a shutdown')
            web.pages['https://dl/v2'].status = 404
            r = u.update(item, lambda *a: None)
            check('not found', (r['why'], file.read_bytes()), ('offline', V1))
            web.pages['https://dl/v2'] = Response(V2)
            file.chmod(0o555)
            check('made read-only since', (u.update(item, None)['success'], file.read_bytes()),
                  (False, V1))
            file.chmod(0o755)
            with mock.patch.object(su.shutil, 'disk_usage',
                                   lambda p: mock.Mock(free=len(V2) + su.ROOM - 1)):
                check('room is left', u.update(item, None)['why'], 'space')
            with mock.patch.object(su.os, 'fsync', mock.Mock(side_effect=OSError(28, 'No space left on device'))):
                check('full on the way', u.update(item, lambda *a: None)['why'], 'space')
            del web.pages['https://dl/v2']
            check('no network', u.update(item, lambda *a: None)['why'], 'offline')
            exe['emu'] = ''
            check('removed meanwhile', u.update(item, None)['why'], 'gone')
            exe['emu'] = str(link)
            web.pages['https://dl/v2'] = Response(V2)
            too_old.add(V2)
            r = u.update(item, lambda *a: None)
            check('one Ludo cannot use is refused', (r['why'], file.read_bytes()), ('unusable', V1))
            too_old.clear()
            with mock.patch.object(su.shutil, 'disk_usage', lambda p: mock.Mock(free=10)):
                r = u.update(item, lambda *a: None)
            check('no room', (r['success'], r['why']), (False, 'space'))

            def game(*a):
                raise Interrupted
            try:
                u.update(item, game)
                check('a game stops it', 'went on', 'Interrupted')
            except Interrupted:
                check('a game stops it, the old one kept', file.read_bytes(), V1)
            check('nothing left behind', [p.name for p in apps.iterdir()], ['emu.AppImage'])
            file.chmod(0o700)
            inode = file.stat().st_ino
            r = u.update(item, lambda *a: steps.append(a))
            check('its rights kept, swapped whole, told', (file.stat().st_mode & 0o777,
                  file.stat().st_ino != inode, r['latest']), (0o700, True, 'v2'))
            check('updated in place, through a link', (r['success'], file.read_bytes(),
                  link.is_symlink(), os.access(file, os.X_OK)), (True, V2, True, True))
            check('progress', steps[-1], (None, len(V2), len(V2)))
            # ── back to the version before ──
            check('since when', 0 <= time.time() - u.rollbacks()[0]['since'] < 60, True)
            check('what to go back to', [{k: v for k, v in i.items() if k != 'since'}
                                         for i in u.rollbacks()], [{
                'id': 'standalone:emu', 'group': 'standalone', 'name': 'EMU',
                'current': 'v2', 'latest': 'v1', 'size': len(V1)}])
            now = file.read_bytes()
            file.write_bytes(V1)
            check('put back by the user already', u.rollbacks(), [])
            file.write_bytes(now)
            check('back, through the link', (u.rollback(item, None), file.read_bytes(),
                  link.is_symlink(), file.stat().st_mode & 0o777), ({'success': True}, V1, True, 0o700))
            check('only once', (u.rollbacks(), u.rollback(item, None)['why']), ([], 'gone'))
            check('the one left is marked', [i.get('held') for i in u.check()], [True])
            web.releases(('v3', 8, N3, False), ('v2', 7, V2, False), ('v1', 1, V1, False))
            check('the next one is not', [(i['latest'], i.get('held')) for i in u.check()], [('v3', None)])
            web.releases(('v2', 7, V2, False), ('v1', 1, V1, False))
            check('it can be installed again', (u.update(item, lambda *a: None)['success'],
                  file.read_bytes(), su.previous.notes('standalone:emu')), (True, V2, {}))
            u.forget(item)
            check('deleted when asked', (u.rollbacks(), [p.name for p in apps.iterdir()]),
                  ([], ['emu.AppImage']))

            # What is kept of an emulator that was deleted goes at the next look.
            gone = apps / '.gone.AppImage.ludo-previous'
            for p in (gone, apps / '.emu.AppImage.ludo-previous', apps / '.other'):
                p.touch()
            with mock.patch.object(su.sync_core, '_standalone_appimage_dirs', lambda: [apps, root / 'no']):
                u.check()
            check('nothing kept for nothing', sorted(p.name for p in apps.glob('.*')),
                  ['.emu.AppImage.ludo-previous', '.other'])
            (apps / '.other').unlink()
            u.forget(item)

            # Ryujinx starts with no settings when a newer version wrote them.
            exe['ryujinx'] = exe.pop('emu')
            data = root / 'Ryujinx'
            data.mkdir()
            config = data / 'Config.json'
            config.write_text('{"version": 70, "pad": 1}')
            put(V1)
            ryu = {**item, 'id': 'standalone:ryujinx'}
            with mock.patch.object(su, 'projects', lambda: {'ryujinx': project}), \
                    mock.patch.object(su.ryujinx, 'data_dir_for', lambda *a: data):
                u.update(ryu, lambda *a: None)
                config.write_text('{"version": 71, "pad": 2}')
                u.rollback(ryu, None)
                check('Ryujinx gets its settings back', config.read_text(), '{"version": 70, "pad": 1}')
                check('and loses none', (data / 'Config.json.ludo-newer').read_text(),
                      '{"version": 71, "pad": 2}')
                u.update(ryu, lambda *a: None)
                config.write_text('{"version": 70, "pad": 3}')
                u.rollback(ryu, None)
                check('left alone when it can read them', config.read_text(), '{"version": 70, "pad": 3}')
            exe['emu'] = exe.pop('ryujinx')
            put(V2)

            check('nothing more to do', (offered(), u.update(item, None)),
                  ([], {'success': True, 'unchanged': True}))

            # ── the AppImage names its own updates (Eden) ──
            new = appimage(b'new')
            web.pages[ZSYNC] = Response(
                b'zsync: 0.6.2\nFilename: Eden-Linux-v0.2.1-deck.AppImage\nLength: %d\n'
                b'URL: Eden-v0.2.1.AppImage\nSHA-1: %s\n\n\xff\n\n\x00' % (
                    len(new), hashlib.sha1(new).hexdigest().encode()),
                headers={'Last-Modified': 'Tue, 22 Dec 2026 09:57:54 GMT'})
            web.pages['https://eden/latest/Eden-v0.2.1.AppImage'] = Response(new)
            put(appimage(b'old', b'zsync|' + ZSYNC.encode() + b'\0\0'), day=1)
            check('its own channel wins over the project', offered(), [('', 'v0.2.1')])
            check('update from it', (u.update(item, lambda *a: None)['success'],
                                     file.read_bytes() == new), (True, True))
            check('http is refused', su.update_url(file), '')

            # ── several emulators ──
            exe['sandboxed'] = 'flatpak:org.emu'
            exe['bundled'] = su.retrodeck_xemu.EXECUTABLE
            newer = {'current': '1', 'latest': '2', 'size': 3}
            with mock.patch.object(su.Flatpak, 'newer', lambda self, app, id_: newer), \
                    mock.patch.object(su.Flatpak, 'update', lambda self, app, p, id_: {'success': True, 'latest': app}):
                put(V1)
                items = Updates(None, {}).check()
                check('a flatpak too, RetroDECK\'s own not', [i['id'] for i in items],
                      ['standalone:emu', 'standalone:sandboxed'])
                check('updated by flatpak', u.update(items[1], None)['latest'], 'org.emu')
                web.pages.clear()
                su._asked.clear()
                try:
                    Updates(None, {}).check()
                    check('one site down', 'no error', 'CheckFailed')
                except CheckFailed as e:
                    check('one site down', ([i['id'] for i in e.items], e.unknown),
                          (['standalone:sandboxed'], {'standalone:emu'}))

        for machine, keys in (('x86_64', ['cemu', 'pcsx2', 'rpcs3', 'ryujinx']),
                              ('aarch64', ['armsx2', 'rpcs3', 'ryujinx']), ('riscv64', [])):
            check(f'projects on {machine}', sorted(su.projects(machine)), keys)
        # The names as published in December 2026.
        for key, name in (('pcsx2', 'pcsx2-v2.9.263-linux-appimage-x64-Qt.AppImage'),
                          ('rpcs3', 'rpcs3-v0.0.44-20783-127867be_linux64.AppImage'),
                          ('cemu', 'Cemu-2.6-x86_64.AppImage'),
                          ('ryujinx', 'ryujinx-1.4.0-x64.AppImage')):
            check(name, bool(su.re.fullmatch(su.projects('x86_64')[key].asset, name)), True)
    return 1 if FAILURES else 0


if __name__ == '__main__':
    sys.exit(main())
