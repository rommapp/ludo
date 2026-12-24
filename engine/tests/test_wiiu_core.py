"""Wii U on RetroArch's Cemu core: when it is used, and where its saves are.

Run with `python3 engine/tests/test_wiiu_core.py`.
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from romm_sync_engine import cemu_saves as C, emulator_saves as E, sync_core  # noqa: E402
from romm_sync_engine.sync_core import AutoSyncManager, RetroArchInterface  # noqa: E402

TID = '0005000010198F00'
SAVE = 'usr/save/00050000/10198f00/user/80000001/save.dat'
CEMU = 'flatpak:info.cemu.Cemu'


def write(path, data=b'x'):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.standalone, self.pin, self.downloads = '', '', True
        for p in (patch.dict(os.environ, {'HOME': tmp.name}),
                  patch.object(E, 'cemu_is_running', return_value=False),
                  patch.object(sync_core, 'cache_dir', return_value=self.home / 'cache'),
                  patch.object(sync_core, 'find_standalone_executable',
                               side_effect=lambda key, *a: self.standalone if key == 'cemu' else '')):
            p.start()
            self.addCleanup(p.stop)
        self.cores = self.home / 'cores'
        self.cores.mkdir()
        self.mode = 'content'
        ra = self.ra = RetroArchInterface.__new__(RetroArchInterface)
        ra.cores_dir, ra.retroarch_executable = self.cores, '/usr/bin/retroarch'
        ra.settings = type('S', (), {'get': lambda _, s, k, d='': (
            self.pin if (s, k) == ('CoreOverrides', 'wiiu') else d)})()
        ra.save_dirs = {'saves': str(self.home / 'saves')}
        ra.get_core_override = lambda slug: self.pin if slug == 'wiiu' else ''
        ra.core_download_support = lambda: {'available': self.downloads}
        ra.get_save_subdir_mode = lambda kind: self.mode
        ra.find_retroarch_config_dir = lambda: self.home / 'ra'
        ra.get_retroarch_config_setting = lambda key, default='': default
        ra.ensure_content_save_sorting = lambda: None
        ra._retrodeck_core_map_cache = {}

    def core(self):
        write(self.cores / 'cemu_libretro.so')


class WhichRuns(Base):
    def key(self):
        entry = next(e for e in self.ra.standalone_emulators_status() if e['key'] == 'cemu')
        status = self.ra.standalone_emulator_status('Nintendo Wii U', 'wiiu')
        # What the interface blocks Play on always says the same.
        self.assertEqual(entry['active'], bool(status))
        self.assertEqual(bool(entry['platforms']), bool(status))
        return status and ('cemu' if status['installed'] else 'missing')

    def test_standalone_first_then_the_core(self):
        self.assertFalse(self.key())             # neither: the core is offered
        self.assertFalse(self.ra.wiiu_on_core())
        self.downloads = False
        self.assertEqual(self.key(), 'missing')  # RetroDECK, which has no such core
        self.core()
        self.assertFalse(self.key())
        self.assertTrue(self.ra.wiiu_on_core())
        self.standalone = CEMU
        self.assertEqual(self.key(), 'cemu')
        self.assertFalse(self.ra.wiiu_on_core())
        self.pin = 'cemu'
        self.assertFalse(self.key())
        self.assertTrue(self.ra.wiiu_on_core())
        (self.cores / 'cemu_libretro.so').unlink()   # picked, then removed
        self.assertEqual(self.key(), 'cemu')

    def test_the_picker_knows_what_auto_means(self):
        ra = self.ra
        ra._retrodeck_core_map = lambda: {}
        ra._guess_core_for_platform = lambda *a: (None, None)
        ra.installed_cores_for_platform = lambda name, slug, cores: list(cores)
        ra.downloadable_cores_for_platform = lambda *a: []
        default = lambda: ra.describe_core_resolution('Nintendo Wii U', 'wiiu')['standalone_default']
        self.assertEqual(default(), '')          # no Cemu: an ordinary core row
        self.standalone = CEMU
        self.assertEqual(default(), 'Cemu')      # the core can be downloaded
        self.downloads = False
        self.assertEqual(default(), '')          # nothing to pick
        self.core()
        self.pin = 'cemu'
        self.assertEqual(default(), 'Cemu')
        self.assertEqual(ra.describe_core_resolution('Nintendo Switch', 'switch')['standalone_default'], '')

    def test_no_retroarch(self):
        self.core()
        self.ra.retroarch_executable = None
        self.downloads = False
        self.assertEqual(self.key(), 'missing')

    def test_an_unpacked_title_is_launched_by_its_file(self):
        self.core()
        rpx = write(self.home / 'roms/wiiu/Game/code/game.rpx')
        cmd, err = self.ra.build_launch_command(
            str(self.home / 'roms/wiiu/Game'), 'Nintendo Wii U', 'cemu', platform_slug='wiiu')
        self.assertIsNone(err)
        self.assertIn(str(rpx), cmd)
        self.assertIn(str(self.cores / 'cemu_libretro.so'), cmd)


class Saves(Base):
    def setUp(self):
        super().setUp()
        self.core()
        self.rom = write(self.home / 'roms/wiiu/Game.wua')
        self.game = {'rom_id': 7, 'platform_slug': 'wiiu', 'is_downloaded': True,
                     'local_path': str(self.rom), 'name': 'Game', 'file_name': 'Game.wua',
                     'romm_data': {'save_target': '00050000/10198f00'}}
        m = self.m = AutoSyncManager.__new__(AutoSyncManager)
        m.retroarch, m.settings = self.ra, self.ra.settings
        m.get_games = lambda: [self.game]
        m.log = lambda *a, **k: None
        self.running = False
        m.is_retroarch_running = lambda: self.running
        self.saves = self.home / 'saves'

    def mlc(self):
        return self.m._cemu_target(create=True, rom_id=7)[0].mlc

    def test_the_drive_follows_the_game_s_folder(self):
        self.assertEqual(self.mlc(), self.saves / 'wiiu/Cemu/mlc01')
        self.game['local_path'] = str(self.home / 'roms/wiiu/Folder')
        write(self.home / 'roms/wiiu/Folder/code/game.rpx')
        self.assertEqual(self.mlc(), self.saves / 'code/Cemu/mlc01')
        disc = write(self.home / 'roms/wiiu/Cemu/disc.wux')
        self.game['_variant_downloads'] = {'7': {'local_path': str(disc)}}
        self.assertEqual(self.mlc(), self.saves / 'Cemu/mlc01')   # not doubled
        for self.mode in ('core', 'flat'):
            self.assertEqual(self.mlc(), self.saves / 'Cemu/mlc01')

    def test_the_account_is_the_core_s(self):
        mlc = self.saves / 'wiiu/Cemu/mlc01'
        pid = lambda: self.m._cemu_target(create=True, rom_id=7)[1]
        self.assertIsNone(self.m._cemu_target(rom_id=7))
        self.assertEqual(pid(), 0x80000001)
        C.ensure_default_account(mlc)
        C.add_account(mlc, 'Mia')
        opt = self.home / 'ra/config/Cemu/Cemu.opt'
        write(opt, b'cemu_account = "80000002"\n')
        self.assertEqual(pid(), 0x80000002)
        write(opt, b'cemu_account = "80000009"\n')      # no such account
        self.assertEqual(pid(), 0x80000001)

    def test_inventory(self):
        self.assertEqual(self.m._cemu_inventory_entries(), [])
        write(self.saves / 'wiiu/Cemu/mlc01' / SAVE)
        [row] = self.m._cemu_inventory_entries()
        self.assertEqual(row['rom_id'], 7)
        self.running = True
        self.assertEqual(self.m._cemu_inventory_entries(), [])
        self.assertFalse(self.m._restore_cemu_save({'rom_id': 7, 'file_name': 'a.zip'}, 'd', None))

    def test_a_save_made_under_another_sorting_moves(self):
        old = write(self.saves / 'Cemu/mlc01' / SAVE, b'progress')
        own = self.saves / 'wiiu/Cemu/mlc01' / SAVE
        self.assertTrue(self.m.settle_folder_save(self.game))
        self.assertEqual(own.read_bytes(), b'progress')
        self.assertFalse(old.exists())
        write(old, b'other')                             # it has one: left alone
        self.assertIsNone(self.m.settle_folder_save(self.game))
        self.assertEqual((own.read_bytes(), old.read_bytes()), (b'progress', b'other'))

    def test_standalone_cemu_s_save_is_not_moved(self):
        self.standalone = CEMU
        write(self.saves / 'Cemu/mlc01' / SAVE)
        self.assertIsNone(self.m.settle_folder_save(self.game))


if __name__ == '__main__':
    unittest.main(verbosity=1)
