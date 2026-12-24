"""Wii U on RetroDECK's own Cemu, when the user has no other.

Run with `python3 engine/tests/test_retrodeck_cemu.py`.
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from romm_sync_engine import cemu_saves, retrodeck_cemu as rc, sync_core  # noqa: E402

FILES = ('.local/share/flatpak/app/net.retrodeck.retrodeck/current/active/files'
         '/retrodeck/components/cemu/bin')


class RetroDeckCemu(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = home = Path(tmp.name)
        env = {k: v for k, v in os.environ.items() if not k.startswith('XDG_')}
        env.update(HOME=str(home), PATH=str(home / 'bin'))
        for p in (mock.patch.dict(os.environ, env, clear=True),
                  mock.patch.object(sync_core, 'flatpak_app_installed', lambda *a, **k: False)):
            p.start()
            self.addCleanup(p.stop)
        self.mlc = home / 'retrodeck/bios/cemu'
        self.program = home / FILES / rc.BINARY
        self.settings = home / '.var/app/net.retrodeck.retrodeck/config/Cemu/settings.xml'
        for f, text in ((self.program, 'x'), (self.settings,
                        f'<content><mlc_path>{self.mlc}</mlc_path></content>')):
            f.parent.mkdir(parents=True)
            f.write_text(text)

    def find(self):
        return sync_core.find_standalone_executable('cemu', sync_core.STANDALONE_EMULATORS['cemu'])

    def ra(self):
        ra = sync_core.RetroArchInterface.__new__(sync_core.RetroArchInterface)
        ra.retroarch_executable = 'flatpak run net.retrodeck.retrodeck'
        ra.settings = None
        ra.get_available_cores = lambda: {}
        ra.get_core_override = lambda slug: ''
        ra.core_download_support = lambda: {'available': False}
        return ra

    def test_found_once_retrodeck_has_been_opened(self):
        self.assertEqual(self.find(), rc.EXECUTABLE)
        self.settings.unlink()
        self.assertEqual(self.find(), '')

    def test_not_found_in_a_retrodeck_without_it(self):
        self.program.unlink()
        self.assertEqual(self.find(), '')

    def test_the_users_own_cemu_comes_first(self):
        own = self.home / 'Applications/Cemu-2.6-x86_64.AppImage'
        own.parent.mkdir()
        own.write_text('x')
        self.assertEqual(self.find(), str(own))
        builds = sync_core.find_standalone_builds('cemu', sync_core.STANDALONE_EMULATORS['cemu'])
        self.assertEqual([(b['label'], b['current']) for b in builds][-1],
                         ('Cemu (RetroDECK)', False))

    def test_launch(self):
        rom = self.home / 'retrodeck/roms/wiiu/Game (Europe).wua'
        rom.parent.mkdir(parents=True)
        rom.write_text('x')
        cmd, err = self.ra().build_launch_command(str(rom), 'Wii U', platform_slug='wiiu')
        self.assertIsNone(err)
        self.assertEqual(cmd[:2], ['flatpak', 'run'])
        app = cmd.index('net.retrodeck.retrodeck')
        self.assertIn(f'--command=/app/retrodeck/components/cemu/bin/{rc.BINARY}', cmd[:app])
        self.assertIn(f'--filesystem={rom.parent}:ro', cmd[:app])
        self.assertEqual(cmd[app + 1:], ['-f', '-g', str(rom)])

    def test_saves_are_read_through_retrodecks_link(self):
        saves = self.home / 'retrodeck/saves/wiiu/cemu'
        user = saves / '00050000/10198f00/user/80000001'
        user.mkdir(parents=True)
        (user / 'players.sav').write_text('x')
        (self.mlc / 'usr').mkdir(parents=True)
        (self.mlc / 'usr/save').symlink_to(saves)
        inst = cemu_saves.installs(self.find())[0]
        self.assertEqual(inst.mlc, self.mlc)
        self.assertEqual(list(cemu_saves.units(inst.mlc, 0x80000001)), ['0005000010198F00'])
        # and never offered as RetroArch's: the files in them have its suffixes
        dirs = sync_core.RetroArchInterface._save_scan_dirs(self.home / 'retrodeck/saves')
        self.assertEqual([d.name for d in dirs], ['saves', 'wiiu'])


if __name__ == '__main__':
    unittest.main()
