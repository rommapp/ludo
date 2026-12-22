"""Arcade firmware lookup, Sega Model 2 and Windows 3.x (#158, #159, #160).

Run with `python3 engine/tests/test_arcade_and_win3x.py`.
"""

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from romm_sync_engine import sync_core as C  # noqa: E402
from romm_sync_engine.bios_manager import BiosManager  # noqa: E402

FAILURES = []


def check(name, got, want):
    ok = got == want
    print(f"{'ok  ' if ok else 'FAIL'} {name}: got={got!r} want={want!r}")
    if not ok:
        FAILURES.append(name)


def plat(slug, name, *files):
    return {'slug': slug, 'name': name,
            'firmware': [{'id': i, 'file_name': f} for i, f in enumerate(files)]}


def firmware(root):
    bios = BiosManager(type('RA', (), {
        'find_retroarch_config_dir': lambda self: None,
        'get_retroarch_config_setting': lambda self, *a: '',
    })(), log_callback=lambda m: None)
    bios.system_dir = root
    bios.installed_bios = {}

    def missing(server, platform):
        bios._fetch_platforms = lambda force=False: server
        return [m['file'] for m in bios.check_platform_bios(platform)[1]]

    # Names and slugs as RomM serves them, Naomi 2 first to catch nesting.
    full = [plat('naomi2', 'NAOMI 2', 'naomi2.zip'), plat('naomi', 'NAOMI', 'naomi.zip'),
            plat('naomigd', 'Sega Naomi GD-ROM', 'naomigd.zip'),
            plat('atomiswave', 'Atomiswave', 'awbios.zip'),
            plat('dc', 'Dreamcast', 'dc_boot.bin')]
    for names, want in ((('NAOMI', 'naomi', 'Sega Naomi'), 'naomi.zip'),
                        (('NAOMI 2', 'naomi2', 'Sega Naomi 2'), 'naomi2.zip'),
                        (('Sega Naomi GD-ROM', 'naomigd'), 'naomigd.zip'),
                        (('Atomiswave', 'atomiswave'), 'awbios.zip'),
                        (('Dreamcast', 'dc'), 'dc_boot.bin')):
        for n in names:
            check(f'{n} finds its own firmware', missing(full, n), [want])
            check(f'{n} still goes in dc/',
                  bios.bios_target_path(bios.normalize_platform_name(n), 'x').parent,
                  root / 'dc')
    # A platform renamed on the server is found by its slug.
    check('renamed platform', missing(
        [plat('naomi', 'My Arcade', 'naomi.zip')], 'Sega Naomi'), ['naomi.zip'])
    # Firmware kept under Dreamcast, the workaround so far, is still found.
    old = [plat('naomi', 'NAOMI'), plat('dc', 'Dreamcast', 'dc_boot.bin', 'naomi.zip')]
    check('files under Dreamcast still work', missing(old, 'NAOMI'),
          ['dc_boot.bin', 'naomi.zip'])


def archives():
    f = C.archive_launches_as_is
    check('model 2 romset stays zipped', f('model2', ['a.bin', 'dir/b.bin']), True)
    check('model 2 wrapper opens', f('model2', ['overrevb.zip']), False)
    game = ['WIN/', 'WIN/GAME.EXE', 'WIN/GAME.INI', 'DOSBOX.BAT']
    check('win3x bundle stays zipped', f('win3x', game), True)
    check('a zip among its files does not matter', f('win3x', game + ['X.ZIP']), True)
    check('win3x wrapper opens', f('win3x', ['Game.dosz', 'Game.m3u']), False)
    check('unreadable win3x archive', f('win3x', []), False)
    check('win9x is unchanged', f('win9x', game), False)
    check('consoles are unchanged', f('psx', ['a.bin', 'a.cue']), False)

    with tempfile.TemporaryDirectory() as d:
        free, C.free_bytes = C.free_bytes, lambda p: 150
        try:
            for slug, fits in (('win3x', True), ('model2', True), ('win9x', False)):
                got = C.download_space_shortfall(
                    {'platform_slug': slug, 'fs_size_bytes': 100}, [], d, 'g.zip')
                check(f'{slug} space check', got is None, fits)
        finally:
            C.free_bytes = free


def cores():
    ra = C.RetroArchInterface.__new__(C.RetroArchInterface)
    ra.platform_core_map = {}
    ra._info_core_index_cache = {}
    for name, slug, want in (
            ('Sega Model 2', 'model2', ['mame', 'fbneo']),
            ('Sega Model 3', 'model3', ['supermodel']),
            ('PC Win3.xx', 'win3x', ['dosbox_pure']),
            ('Windows 3.x', 'win3x', ['dosbox_pure']),
            ('PC Win9X', 'win9x', []),
            ('Windows', 'win', [])):
        check(f'{name} cores', ra._candidate_cores_for_platform(name, slug), want)
        have = {c: f'/c/{c}.so' for c in ('mame', 'fbneo', 'supermodel', 'dosbox_pure')}
        check(f'{name} auto core', ra._guess_core_for_platform(name, have, slug)[0],
              want[0] if want else None)
    check('only FBNeo installed', ra._guess_core_for_platform(
        'Sega Model 2', {'fbneo': '/c'}, 'model2')[0], 'fbneo')


def main():
    with tempfile.TemporaryDirectory() as d:
        firmware(Path(d))
    archives()
    cores()
    print(f'\n{len(FAILURES)} failure(s)')
    return 1 if FAILURES else 0


if __name__ == '__main__':
    sys.exit(main())
