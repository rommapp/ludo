"""A launch checks the saves of its own game: packing and hashing everyone
else's (every Switch save, for a SNES game) only keeps the player waiting."""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from romm_sync_engine import emulator_saves, sync_core  # noqa: E402
from romm_sync_engine.sync_core import AutoSyncManager  # noqa: E402

FAILURES = []


def check(name, got, want):
    ok = got == want
    print(f"{'ok  ' if ok else 'FAIL'} {name}" + ('' if ok else f": got {got!r}, want {want!r}"))
    if not ok:
        FAILURES.append(name)


GAMES = {1: 'snes', 2: 'snes', 3: 'switch', 4: 'wii-u', 5: 'psp', 6: None}


def manager(tmp):
    m = AutoSyncManager.__new__(AutoSyncManager)
    files = {1: tmp / 'Home Alone.srm', 2: tmp / 'Other.srm'}
    for n, p in files.items():
        p.write_bytes(b'save %d' % n)
    m.log = lambda *a, **k: None
    m.settings = type('S', (), {'get': lambda self, *a: 'device'})()
    m.get_games = lambda: [{'rom_id': i, 'platform_slug': s, 'is_downloaded': True} for i, s in GAMES.items()]
    m.refresh_save_dirs = lambda: None
    m.rom_id_for_save = lambda p: next(i for i, f in files.items() if f == Path(p))
    m._game_for_rom = lambda i: next((g for g in m.get_games() if g['rom_id'] == i), None)
    m._upload_name = lambda *a: 'x'
    m.retroarch = type('R', (), {
        'get_save_files': lambda self: {'saves': [{'path': str(p), 'name': p.name} for p in files.values()]},
        'get_save_subdir_mode': lambda self, kind: 'flat',
        'get_emulator_info_from_path': lambda self, p: {}})()
    asked = []

    def entries(kind, rom_id):
        def run():
            asked.append(kind)
            return [{'rom_id': rom_id, 'slot': 'autosave', 'updated_at': '1', '_path': kind}]
        return run
    m._eden_inventory_entries = entries('switch', 3)
    m._cemu_inventory_entries = entries('wiiu', 4)
    m._folder_inventory_entries = entries('folder', 5)
    m.ensure_switch_keys = lambda: asked.append('keys')
    return m, asked


def main():
    real, hashed = sync_core.RomMClient.compute_content_hash, []
    dirs, emulator_saves.switch_data_dirs = emulator_saves.switch_data_dirs, lambda *a: ['/eden']
    sync_core.RomMClient.compute_content_hash = staticmethod(lambda p: hashed.append(Path(p).name) or real(p))
    try:
        with tempfile.TemporaryDirectory() as d:
            m, asked = manager(Path(d))

            def look(*scope):
                asked.clear(), hashed.clear()
                got = m.build_sync_inventory(*scope)
                return sorted(e['rom_id'] for e in got), sorted(asked), sorted(hashed)
            check('everything, as before', look(),
                  ([1, 2, 3, 4, 5], ['folder', 'keys', 'switch', 'wiiu'], ['Home Alone.srm', 'Other.srm']))
            check('a SNES game: its own', look({1}), ([1], [], ['Home Alone.srm']))
            check('a Switch game', look({3}), ([3], ['keys', 'switch'], []))
            check('a Wii U game', look({4}), ([4], ['wiiu'], []))
            check('a PSP game', look({5}), ([5], ['folder'], []))
            check('platform not known: looked for everywhere', look({6})[1],
                  ['folder', 'keys', 'switch', 'wiiu'])
            m.build_sync_inventory = lambda rom_ids=None: asked.append(rom_ids) or []
            m.TILE_SAVE_PLATFORMS = ()
            m.romm_client = type('C', (), {'authenticated': True, 'server_features': {},
                                           'negotiate_sync': lambda self, d, inv: (None, [])})()
            asked.clear()
            m.run_negotiated_save_sync(trigger='launch', only_rom_id=1)
            check('the check before a launch asks for its game', asked, [{1}])
    finally:
        sync_core.RomMClient.compute_content_hash = staticmethod(real)
        emulator_saves.switch_data_dirs = dirs
    print(f'{len(FAILURES)} FAILED: {FAILURES}' if FAILURES else 'all passed')
    return 1 if FAILURES else 0


def test_launch_inventory():
    assert main() == 0


if __name__ == '__main__':
    sys.exit(main())
