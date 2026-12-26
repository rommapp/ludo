"""Cores the buildbot lacks, offered from their own project's releases.

Run with `python3 engine/tests/test_github_cores.py`; all HTTP is stubbed.

hakuX-lr is offered for Xbox after xemu, only while its repo has a file for this
machine that can be checked. Gone, archived, unreachable or changed: it isn't
offered, and a download that doesn't match installs nothing.
"""
import hashlib
import io
import sys
import tarfile
import tempfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from romm_sync_engine import sync_core  # noqa: E402
from romm_sync_engine.sync_core import RetroArchInterface  # noqa: E402
from romm_sync_engine.updates import CheckFailed  # noqa: E402

FAILURES = []
API = 'https://api.github.com/repos/portare-ch/hakuX-lr'
SO, INFO = b'\x7fELF core', b'corename = "hakuX-lr"\nsystemid = "xbox"\n'


def check(label, got, want):
    if got != want:
        FAILURES.append(label)
    print(('ok  ' if got == want else 'FAIL'), label, '' if got == want else f'{got!r} != {want!r}')


def tarball(files):
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode='w:gz') as t:
        for name, data in files.items():
            m = tarfile.TarInfo('hakux-lr-0.39.1/lib/libretro/' + name)
            m.size = len(data)
            t.addfile(m, io.BytesIO(data))
    return out.getvalue()


GOOD = tarball({'hakux-lr_libretro.info': INFO, 'hakux-lr_libretro.so': SO})


def asset(name, digest=None):
    return {'name': name, 'size': len(GOOD), 'browser_download_url': f'https://dl/{name}',
            'digest': digest or 'sha256:' + hashlib.sha256(GOOD).hexdigest()}


ASSETS = [asset(f'hakux-lr-0.39.1-{n}') for n in (
    'aarch64.tar.gz', 'android-arm64.zip', 'x86_64.tar.gz.sha256', 'x86_64.tar.gz')]


class Site:
    """GitHub, as the test wants it."""

    def __init__(self, assets=ASSETS, archived=False, down=False, data=GOOD):
        self.assets, self.archived, self.down, self.data = assets, archived, down, data
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append(url)
        if self.down:
            raise OSError('404')
        r = mock.MagicMock(url=url, history=())
        r.__enter__.return_value = r
        r.headers = {}
        r.iter_content.return_value = [self.data]
        r.json.return_value = ({'archived': self.archived} if url == API else
                               {'published_at': '2026-12-02T22:08:54Z', 'assets': self.assets})
        return r


def interface(cores, installed=(), index=('xemu',)):
    ra = RetroArchInterface.__new__(RetroArchInterface)
    ra._github_cores = {}
    ra.cores_dir = cores
    ra.platform_core_map = {'xbox': ['xemu', 'hakux-lr'], 'nes': ['fceumm']}
    ra._keyword_core_lists = lambda low: []
    ra._info_cores_for_slug = lambda slug: ['xemu']
    ra.get_available_cores = lambda: dict.fromkeys(installed, '/c.so')
    ra.list_downloadable_cores = lambda **k: {c: {'file': c, 'crc': '0'} for c in index}
    ra._buildbot_base = lambda: ('https://bot', '.so')
    ra.core_download_support = lambda: {'available': True}
    ra.find_writable_cores_directory = lambda: cores
    ra._fetch_core_info = lambda core: None
    ra._hakux_blocker = lambda: ''
    return ra


def main():
    machine = mock.patch('platform.machine', return_value='x86_64')
    with tempfile.TemporaryDirectory() as td, machine as arch, \
            mock.patch.object(sync_core, 'IS_WINDOWS', False):
        cores = Path(td)

        def offered(site, slug='xbox', **kw):
            ra = interface(cores, **kw)
            with mock.patch.object(sync_core.requests, 'get', side_effect=site.get):
                return ra.downloadable_cores_for_platform(slug, slug)

        both = ['xemu', 'hakux-lr']
        check('offered after xemu', offered(Site()), both)
        check('alone once xemu is here', offered(Site(), installed=['xemu']), ['hakux-lr'])
        for what, site in (('a missing repo', Site(down=True)),
                           ('an archived one', Site(archived=True)),
                           ('no file for this machine', Site(ASSETS[:2])),
                           ('no checksum', Site([asset('hakux-lr-1-x86_64.tar.gz', 'md5:0')]))):
            check(f'not with {what}', offered(site), ['xemu'])
        site = Site()
        offered(site, installed=both)
        offered(site, slug='nes')
        check('GitHub is only asked when it matters', site.calls, [])

        blocked = interface(cores)
        blocked._hakux_blocker = lambda: 'no KVM'
        check('not where it cannot run', blocked._github_core('hakux-lr'), None)
        with mock.patch.object(sync_core, 'IS_WINDOWS', True):
            check('nor on Windows', offered(Site()), ['xemu'])

        with mock.patch.object(sync_core.requests, 'get', side_effect=site.get):
            ra = interface(cores)
            ra._github_core('hakux-lr')
            ra._github_core('hakux-lr')
            check('asked once a day', len(site.calls), 2)
            check('for the PC file', ra._github_core('hakux-lr')['url'],
                  'https://dl/hakux-lr-0.39.1-x86_64.tar.gz')
            arch.return_value = 'aarch64'
            check('or the ARM one', interface(cores)._github_core('hakux-lr')['url'],
                  'https://dl/hakux-lr-0.39.1-aarch64.tar.gz')
            arch.return_value = 'x86_64'

        for what, data in (('a changed file', GOOD + b'x'), ('an archive without the core', None)):
            bad = tarball({'x': b''}) if data is None else data
            digest = 'sha256:' + hashlib.sha256(bad if data is None else GOOD).hexdigest()
            site = Site([asset('hakux-lr-1-x86_64.tar.gz', digest)], data=bad)
            with mock.patch.object(sync_core.requests, 'get', side_effect=site.get):
                got = interface(cores).download_core('hakux-lr')
            check(f'{what} is refused', got['success'], False)
            check('and leaves nothing', list(cores.iterdir()), [])
        # Asked by the update check: no answer isn't "no release".
        ra = interface(cores)
        site = Site()
        with mock.patch.object(sync_core.requests, 'get', side_effect=site.get):
            ra.github_core_release('hakux-lr')
            check('looked at twice, asked once',
                  (ra.github_core_release('hakux-lr')['date'], len(site.calls)), ('2026-12-02', 2))

            def later():
                when, entry = ra._github_cores['hakux-lr']
                ra._github_cores['hakux-lr'] = when - sync_core.GITHUB_ANSWER_LASTS, entry
            later()
            ra.github_core_release('hakux-lr')
            check('asked again later', len(site.calls), 4)
            later()
            site.down = True
            try:
                ra.github_core_release('hakux-lr')
                check('no answer', 'none', 'CheckFailed')
            except CheckFailed:
                check('no answer', True, True)
            site.down = False
            check('which is not remembered', bool(ra.github_core_release('hakux-lr')), True)
        with mock.patch.object(sync_core.requests, 'get', side_effect=Site(down=True).get):
            check('gone by then: a plain message',
                  interface(cores).download_core('hakux-lr')['message'],
                  'Core not available from its project right now: hakux-lr')
        with mock.patch.object(sync_core.requests, 'get', side_effect=Site().get):
            check('installs', interface(cores).download_core('hakux-lr')['success'], True)
        check('the core and its info file', {p.name: p.read_bytes() for p in cores.iterdir()},
              {'hakux-lr_libretro.so': SO, 'hakux-lr_libretro.info': INFO})

        ra = interface(cores)
        ra._configured_info_dir = lambda cfg: None
        ra._info_bundle = lambda: None
        used = ra._info_dir_override(str(cores / 'hakux-lr_libretro.so'), cores / 'cfg')
        check('RetroArch is given that info file',
              (Path(used) / 'hakux-lr_libretro.info').read_bytes() if used else None, INFO)
    print()
    if FAILURES:
        print(f"{len(FAILURES)} FAILED: {', '.join(FAILURES)}")
        return 1
    print("all GitHub core checks passed")
    return 0


if __name__ == '__main__':
    sys.exit(main())
