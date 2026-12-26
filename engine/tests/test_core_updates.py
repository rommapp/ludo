"""Which installed cores have a newer build on the buildbot.

Run with `python3 engine/tests/test_core_updates.py`; nothing goes online.
"""
import os
import sys
import tempfile
import time
import zlib
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from romm_sync_engine import core_updates, previous  # noqa: E402
from romm_sync_engine.core_updates import CoreUpdates  # noqa: E402
from romm_sync_engine.updates import CheckFailed  # noqa: E402

FAILURES = []


def check(label, got, want):
    if got != want:
        FAILURES.append(label)
    print(('ok  ' if got == want else 'FAIL'), label, '' if got == want else f'{got!r} != {want!r}')


class RetroArch:
    """RetroArchInterface, as far as the check asks."""

    def __init__(self, cores, index, writable=None):
        self.cores, self.index, self.writable = cores, index, writable or cores
        self.available, self.offline, self.release, self.answer = True, False, None, None
        self.refreshed, self.downloads, self.asked = [], [], []

    # Systems are named after their core; "ps2" has an emulator of its own.
    def standalone_emulator_status(self, platform, slug):
        return {'installed': True} if slug == 'ps2' else {}

    def _system_slug_from_path(self, path):
        return Path(path).parent.name

    def suggest_core_for_platform(self, platform, system_slug, platform_slug, rom_path):
        self.asked.append(rom_path)
        return (system_slug, 'path') if system_slug in self.get_available_cores() else (None, None)

    def core_download_support(self):
        return {'available': self.available}

    def find_writable_cores_directory(self):
        return self.writable

    def get_available_cores(self):
        return {p.name.split('_libretro')[0]: str(p) for p in self.cores.glob('*.so')}

    def list_downloadable_cores(self, force_refresh=False):
        self.refreshed.append(force_refresh)
        return self.index

    def core_index_unavailable(self):
        return self.offline

    def github_core_release(self, name):
        if self.release == 'down':
            raise CheckFailed('GitHub')
        return self.release if name == 'hakux-lr' else None

    def download_core(self, name, progress, before_swap):
        self.downloads.append(name)
        self.before_swap = before_swap
        progress(5, 10)
        progress(5, 0)
        progress(10, 10)
        return self.answer or {'success': True, 'core': name}


def main():
    with tempfile.TemporaryDirectory() as t:
        root = Path(t)
        core_updates.machine_cache_dir = previous.machine_cache_dir = lambda: root / 'cache'
        cores, elsewhere = root / 'cores', root / 'mine'
        cores.mkdir(), elsewhere.mkdir()
        for name in ('old', 'same', 'locked', 'locked120', 'homemade', 'hakux-lr', 'unused', 'ps2'):
            (cores / f'{name}_libretro.so').write_bytes(name.encode())
        (cores / 'locked_libretro.lck').touch()
        (cores / 'locked120_libretro.so.lck').touch()       # RetroArch up to 1.20
        # A core of a 32-bit RetroArch, and one shared through a link.
        (cores / 'arm32_libretro.so').write_bytes(b'\x7fELF\x01\x01' + bytes(12) + b'\x28\x00')
        (cores / 'linked_libretro.so').symlink_to(cores / 'old_libretro.so')
        same = f'{zlib.crc32(b"same"):08x}'
        entry = {'crc': 'ffffffff', 'date': '2026-12-25'}
        ra = RetroArch(cores, {'old': entry, 'locked': entry, 'locked120': entry,
                               'arm32': entry, 'linked': entry, 'missing': entry,
                               'unused': entry, 'ps2': entry,
                               'same': {'crc': same, 'date': '2026-12-25'}})
        updates = CoreUpdates(ra, [(s, s, f'/roms/{s}/{n}.rom') for n in (1, 2) for s in (
            'old', 'same', 'locked', 'locked120', 'arm32', 'linked', 'homemade', 'hakux-lr', 'missing', 'ps2')])
        names = lambda: [i['name'] for i in updates.check()]

        check('only the one that differs: not an unused, a locked, a home-made or a missing one',
              names(), ['old'])
        check('one question for all the games of a system', len(ra.asked), 9)
        check('the list is asked for afresh', ra.refreshed, [True])
        item = updates.check()[0]
        check('its id, group and date', (item['id'], item['group'], item['latest']),
              ('core:old', 'cores', '2026-12-25'))

        # Its bytes are read again only once the file changes.
        read, real = [], core_updates._crc
        core_updates._crc = lambda p: read.append(Path(p).name) or real(p)
        names()
        check('no core is read twice', read, [])
        (cores / 'old_libretro.so').write_bytes(b'updated from RetroArch')
        ra.index['old'] = {'crc': f'{zlib.crc32(b"updated from RetroArch"):08x}', 'date': 'x'}
        check('one updated outside Ludo is seen', (names(), read), ([], ['old_libretro.so']))

        # A core from its own project has no CRC to compare, only a date.
        os.utime(cores / 'hakux-lr_libretro.so', (0, 0))
        ra.release = {'date': '2026-11-02', 'size': 7}
        check('a newer GitHub release', [(i['name'], i['current'], i['size']) for i in updates.check()],
              [('hakux-lr', '1970-01-01', 7)])
        ra.release = 'down'
        try:
            updates.check()
            check('GitHub down is said', False, True)
        except CheckFailed as e:
            check('GitHub down is said', e.unknown, {'core:hakux-lr', 'core:homemade'})
        ra.release = None

        cache = root / 'cache' / 'core_crcs.json'
        for text in ('[]', '{"/x": 5}', '{'):
            cache.write_text(text)
            check(f'a cache that makes no sense: {text}', len(updates.check()), 0)

        ra.index['old'] = entry
        ra.offline = True
        try:
            updates.check()
            check('offline is said', False, True)
        except CheckFailed:
            check('offline is said', True, True)
        ra.offline = False
        ra.writable = elsewhere
        check('cores Ludo cannot replace are left out', names(), [])
        ra.writable, ra.available = cores, False
        check('RetroDECK: none', names(), [])

        steps = []
        check('update', updates.update(item, lambda *a: steps.append(a)),
              {'success': True})
        check('update asks for that core', ra.downloads, ['old'])
        check('progress, with and without a total', steps, [(50, 5, 10), (None, 5, 0), (None, 10, 10)])
        ra.answer = {'success': False, 'message': 'HTTPSConnectionPool(...)', 'why': 'offline'}
        check('why it failed is passed on', updates.update(item, lambda *a: None)['why'], 'offline')
        ra.answer, ra.downloads = None, ['old']
        # The list can be a day old: locked or deleted since.
        (cores / 'old_libretro.lck').touch()
        check('locked since', updates.update(item, None)['success'], False)
        (cores / 'old_libretro.lck').unlink()
        check('deleted since', updates.update({'id': 'core:missing'}, None)['why'], 'gone')
        check('neither is downloaded', ra.downloads, ['old'])
        usage = core_updates.shutil.disk_usage
        core_updates.shutil.disk_usage = lambda p: SimpleNamespace(
            free=core_updates.ROOM + (cores / 'old_libretro.so').stat().st_size)
        check('disk full: said, nothing downloaded', (updates.update(item, None), ra.downloads),
              ({'success': False, 'message': 'Not enough free space', 'why': 'space'}, ['old']))
        core_updates.shutil.disk_usage = usage

        # ── back to the version before ──
        ra.available = True
        core = cores / 'old_libretro.so'
        core.write_bytes(b'v1')
        os.utime(core, (86400, 86400))
        core.chmod(0o700)

        def updated(content):
            # As download_core does it.
            new = cores / 'new'
            new.write_bytes(content)
            ra.before_swap(core)
            os.replace(new, core)
        check('nothing to go back to', updates.rollbacks(), [])
        updated(b'v2')
        core.chmod(0o750)
        check('what to go back to', [(i['id'], i['latest'], i['size']) for i in updates.rollbacks()],
              [('core:old', '1970-01-02', 2)])
        check('it is no core of its own', '.old' in ra.get_available_cores(), False)
        ra.index['old'] = {'crc': f'{zlib.crc32(b"v2"):08x}', 'date': '2026-12-25'}
        (cores / 'old_libretro.lck').touch()
        check('locked: not touched', (updates.rollbacks(), updates.rollback(item, None)['success']), ([], False))
        (cores / 'old_libretro.lck').unlink()
        check('back', (updates.rollback(item, None), core.read_bytes(), core.stat().st_mode & 0o777),
              ({'success': True}, b'v1', 0o750))
        check('only once', (updates.rollbacks(), updates.rollback(item, None)['why']), ([], 'gone'))
        check('the one left is marked', [i.get('held') for i in updates.check()], [True])
        ra.index['old'] = entry
        check('the next one is not', [i.get('held') for i in updates.check()], [None])
        updates.update(item, lambda *a: None)
        check('nor once it is installed again', previous.notes('core:old'), {})
        for n in (b'v3', b'v4'):
            updated(n)
        check('one is kept, the last', previous.kept(core).read_bytes(), b'v3')
        check('and nothing else', sorted(p.name for p in cores.glob('.*')), ['.old_libretro.so.ludo-previous'])
        updates.forget(item)
        check('deleted when asked', (updates.rollbacks(), core.read_bytes()), ([], b'v4'))

        # A GitHub one has only its day.
        core = cores / 'hakux-lr_libretro.so'
        updated(b'v2')
        updates.rollback({'id': 'core:hakux-lr'}, None)
        os.utime(core, (0, 0))
        for date, held in ((time.strftime('%Y-%m-%d', time.gmtime()), True), ('2999-01-01', None)):
            ra.release = {'date': date, 'size': 7}
            check(f'GitHub, released {date}', [i.get('held') for i in updates.check()
                                               if i['name'] == 'hakux-lr'], [held])

        # Without links (an SD card), a copy; and never the file itself.
        with mock.patch.object(previous.os, 'link', side_effect=OSError):
            previous.keep(core)
        check('a copy', previous.kept(core).read_bytes(), core.read_bytes())
        previous.keep(core)
        check('stopped before the swap: nothing to go back to', previous.kept(core), None)
    return 1 if FAILURES else 0


if __name__ == '__main__':
    sys.exit(main())
