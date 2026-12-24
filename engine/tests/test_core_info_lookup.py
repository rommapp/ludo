"""Cores no hand-tuned list names are found through their .info files.

Run with `python3 engine/tests/test_core_info_lookup.py`.

Sega Model 3's Supermodel core needed a code change before it could launch.
With the .info index, a core is found from its `database` field instead, and
the hand-tuned lists only decide the order.
"""

import os
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from romm_sync_engine import libretro_systems  # noqa: E402
from romm_sync_engine.sync_core import RetroArchInterface  # noqa: E402

FAILURES = []


def check(name, got, want):
    ok = got == want
    print(f"{'ok  ' if ok else 'FAIL'} {name}: got={got!r} want={want!r}")
    if not ok:
        FAILURES.append(name)


def info(dirpath, core, database, experimental=False):
    text = f'corename = "{core}"\ndatabase = "{database}"\n'
    if experimental:
        text += 'is_experimental = "true"\n'
    (Path(dirpath) / f'{core}_libretro.info').write_text(text)


def ra_with(info_dir, bundle=None, core_map=None):
    ra = RetroArchInterface.__new__(RetroArchInterface)
    ra.platform_core_map = core_map or {}
    ra._info_dirs = lambda: [Path(info_dir)]
    ra._info_core_index_cache = libretro_systems.build_index([info_dir], bundle)
    return ra


def main():
    with tempfile.TemporaryDirectory() as d:
        info(d, 'supermodel', 'Sega - Model 3')
        info(d, 'newgb', 'Nintendo - Game Boy|Nintendo - Game Boy Color')
        info(d, 'dolphin_launcher', 'Nintendo - GameCube')
        info(d, 'dolphin', 'Nintendo - GameCube')
        info(d, 'aaa_wip', 'Sega - Saturn', experimental=True)
        info(d, 'zzz_saturn', 'Sega - Saturn')
        info(d, 'nodb', 'null')
        info(d, 'uzem', 'Uzebox')
        info(d, 'xemu', 'Microsoft - Xbox')

        ra = ra_with(d)
        check('model3 slug finds supermodel',
              ra._info_cores_for_slug('model3'), ['supermodel'])
        check('xbox slug finds xemu', ra._info_cores_for_slug('xbox'), ['xemu'])
        check('one core, two databases (gb)', ra._info_cores_for_slug('gb'), ['newgb'])
        check('one core, two databases (gbc)', ra._info_cores_for_slug('gbc'), ['newgb'])
        check('RomM slug goes through the ES-DE folder (ngc -> gc)',
              ra._info_cores_for_slug('ngc'), ['dolphin'])
        check('experimental cores rank last',
              ra._info_cores_for_slug('saturn'), ['zzz_saturn', 'aaa_wip'])
        check('unknown slug', ra._info_cores_for_slug('nosuch'), [])
        check('no slug', ra._info_cores_for_slug(None), [])

        # Uzebox is in no hand-tuned list, so only the index can find uzem.
        avail = {'uzem': '/c/uzem_libretro.so'}
        check('guess falls back to the .info index',
              ra._guess_core_for_platform('Uzebox', avail, 'uzebox')[0], 'uzem')
        check('no slug, no .info fallback',
              ra._guess_core_for_platform('Uzebox', avail)[0], None)

        # A hand-tuned entry still wins over an index-only core.
        ra = ra_with(d, core_map={'Game Boy': ['gambatte']})
        avail = {'gambatte': '/c/g.so', 'newgb': '/c/n.so'}
        check('hand-tuned list wins',
              ra._guess_core_for_platform('Game Boy', avail, 'gb')[0], 'gambatte')
        cands = ra._candidate_cores_for_platform('Game Boy', 'gb')
        check('candidates: hand-tuned first, index after',
              cands.index('gambatte') < cands.index('newgb'), True)

    # No local .info files: the cached buildbot bundle is used instead.
    with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as z:
        bundle = Path(z) / 'info.zip'
        with zipfile.ZipFile(bundle, 'w') as zf:
            zf.writestr('supermodel_libretro.info', 'database = "Sega - Model 3"\n')
        ra = ra_with(d, bundle)
        check('bundle fallback', ra._info_cores_for_slug('model3'), ['supermodel'])

    # Local file beats the bundle copy of the same core.
    with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as z:
        info(d, 'supermodel', 'Sega - Model 3')
        bundle = Path(z) / 'info.zip'
        with zipfile.ZipFile(bundle, 'w') as zf:
            zf.writestr('supermodel_libretro.info', 'database = "Sega - Naomi"\n')
        ra = ra_with(d, bundle)
        check('local .info beats bundle', ra._info_cores_for_slug('naomi'), [])

    # File-type filter: a .chd skips a core whose .info doesn't list chd.
    with tempfile.TemporaryDirectory() as d:
        for core, exts in (('cartonly', 'bin|md'), ('cdcore', 'chd|cue'), ('anyfile', '')):
            (Path(d) / f'{core}_libretro.info').write_text(
                f'database = "Sega - Mega-CD - Sega CD"\nsupported_extensions = "{exts}"\n')
        ra = ra_with(d, core_map={'Sega CD': ['cartonly', 'cdcore']})
        exts = {}
        ra._info_core_index_cache = libretro_systems.build_index([d], None, exts)
        ra._info_core_exts_cache = exts
        both = {'cartonly': '/c/a.so', 'cdcore': '/c/b.so'}
        check('chd skips the core that cannot open it',
              ra._guess_core_for_platform('Sega CD', both, 'segacd', '/r/Game.chd')[0], 'cdcore')
        check('no path: order unchanged',
              ra._guess_core_for_platform('Sega CD', both, 'segacd')[0], 'cartonly')
        check('zip is never filtered',
              ra._guess_core_for_platform('Sega CD', both, 'segacd', '/r/Game.zip')[0], 'cartonly')
        check('nothing fits: unfiltered answer kept',
              ra._guess_core_for_platform('Sega CD', {'cartonly': '/c/a.so'}, 'segacd',
                                          '/r/Game.iso')[0], 'cartonly')
        check('core with no listed types accepts anything',
              ra._core_fits_file('anyfile', '/r/Game.iso'), True)

    # 'wii' inside "Wii U" must not offer Dolphin for Wii U games.
    ra = RetroArchInterface.__new__(RetroArchInterface)
    ra.platform_core_map = {}
    ra._info_core_index_cache = {}
    check('Wii U gets Cemu, not Dolphin', ra._candidate_cores_for_platform('Nintendo Wii U', 'wiiu'), ['cemu'])
    check('Wii still gets Dolphin', ra._candidate_cores_for_platform('Nintendo Wii', 'wii'), ['dolphin'])

    # Every platform folder Ludo knows is mapped or explicitly has no core.
    from romm_sync_engine.sync_core import ES_DE_FOLDER_BY_SLUG
    from romm_sync_engine.platform_extensions import EXTENSIONS
    known = set(ES_DE_FOLDER_BY_SLUG.values()) | set(EXTENSIONS)
    unaccounted = sorted(f for f in known
                         if f not in libretro_systems.LIBRETRO_DB_BY_FOLDER
                         and f not in libretro_systems.NO_LIBRETRO_DB)
    check('every known folder is in LIBRETRO_DB_BY_FOLDER or NO_LIBRETRO_DB',
          unaccounted, [])
    both_tables = sorted(set(libretro_systems.LIBRETRO_DB_BY_FOLDER)
                         & libretro_systems.NO_LIBRETRO_DB)
    check('no folder in both tables', both_tables, [])

    # No local .info names a core: the download offer fetches the bundle.
    import io
    import time as _time
    from romm_sync_engine import sync_core as SC
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as zf:
        zf.writestr('supermodel_libretro.info', 'database = "Sega - Model 3"\n')
    calls = []

    class Resp:
        content = buf.getvalue()

        def raise_for_status(self):
            pass

    with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as cache:
        real_get, real_cache = SC.requests.get, SC.machine_cache_dir
        SC.machine_cache_dir = lambda: Path(cache)
        try:
            SC.requests.get = lambda url, timeout=None: calls.append(url) or Resp()
            ra = RetroArchInterface.__new__(RetroArchInterface)
            ra.platform_core_map = {}
            ra._info_dirs = lambda: [Path(d)]
            ra.core_download_support = lambda: {'available': True}
            ra.get_available_cores = lambda: {}
            ra.list_downloadable_cores = lambda: {'supermodel': 1}
            check('bundle fetched and used for the offer',
                  ra.downloadable_cores_for_platform('Sega Model 3', 'model3'), ['supermodel'])
            check('fetched once', len(calls), 1)
            ra.downloadable_cores_for_platform('Sega Model 3', 'model3')
            check('fresh bundle is not fetched again', len(calls), 1)

            # A failed refresh keeps the old copy and backs off.
            old = _time.time() - 2 * 86400
            os.utime(Path(cache) / 'libretro_info.zip', (old, old))

            def boom(url, timeout=None):
                calls.append(url)
                raise OSError('offline')
            SC.requests.get = boom
            ra._info_core_index_cache = None
            ra._info_cores_for_slug = lambda slug: []
            check('failed fetch keeps the old bundle',
                  ra._info_bundle(fetch=True) is not None, True)
            ra._info_bundle(fetch=True)
            check('failed fetch backs off', len(calls), 2)
        finally:
            SC.requests.get, SC.machine_cache_dir = real_get, real_cache

    check('missing dir and bad zip never raise',
          libretro_systems.build_index(['/nonexistent'], '/nonexistent.zip'), {})

    # Every database name in the table is spelled like a real .info file.
    real = Path.home() / '.local/share/flatpak/app/org.libretro.RetroArch/current/active/files/share/libretro/info'
    if real.is_dir():
        idx = libretro_systems.build_index([real])
        missing = sorted({db for dbs in libretro_systems.LIBRETRO_DB_BY_FOLDER.values()
                          for db in dbs if db not in idx})
        # These .info files are newer than a RetroArch that hasn't updated its own.
        for core, name in (('rpcs3', 'Sony - PlayStation 3'),
                           ('vita3k', 'Sony - PlayStation Vita')):
            if not (real / f'{core}_libretro.info').is_file():
                missing = [db for db in missing if db != name]
        check('table names match the installed .info files', missing, [])

    if FAILURES:
        print(f'\n{len(FAILURES)} failed')
        sys.exit(1)
    print('\nall passed')


def test_core_info_lookup():
    main()


if __name__ == '__main__':
    main()
