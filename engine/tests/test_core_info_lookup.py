"""Cores no hand-tuned list names are found through their .info files.

Run with `python3 engine/tests/test_core_info_lookup.py`.

Sega Model 3's Supermodel core needed a code change before it could launch.
With the .info index, a core is found from its `database` field instead, and
the hand-tuned lists only decide the order.
"""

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

        ra = ra_with(d)
        check('model3 slug finds supermodel',
              ra._info_cores_for_slug('model3'), ['supermodel'])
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

    check('missing dir and bad zip never raise',
          libretro_systems.build_index(['/nonexistent'], '/nonexistent.zip'), {})

    # Every database name in the table is spelled like a real .info file.
    real = Path.home() / '.local/share/flatpak/app/org.libretro.RetroArch/current/active/files/share/libretro/info'
    if real.is_dir():
        idx = libretro_systems.build_index([real])
        missing = sorted({db for dbs in libretro_systems.LIBRETRO_DB_BY_FOLDER.values()
                          for db in dbs if db not in idx})
        check('table names match the installed .info files', missing, [])

    if FAILURES:
        print(f'\n{len(FAILURES)} failed')
        sys.exit(1)
    print('\nall passed')


def test_core_info_lookup():
    main()


if __name__ == '__main__':
    main()
