"""What the in-game menu is told about the emulator that plays the game.

Run with `python3 engine/tests/test_ingame_session.py`.
"""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from romm_sync_engine import retrodeck_rpcs3, retrodeck_vita3k, sync_core, xbox_saves  # noqa: E402


def retroarch(folder, cfg=None, infos=None, bundle=''):
    cls = type('RA', (sync_core.RetroArchInterface,), {'port': 55355})
    ra = cls.__new__(cls)
    ra.settings = type('S', (), {'get': lambda self, s, k, d='': d})()
    ra.retroarch_executable = 'retroarch'
    ra.save_dirs = {'states': str(folder / 'states')}
    ra._retroarch_cfg_value = lambda key: (cfg or {}).get(key, '')
    ra.get_retroarch_config_setting = lambda key, default='': default
    ra.get_save_subdir_mode = lambda kind: 'flat'
    ra.find_retroarch_config_dir = lambda: folder
    ra._core_info_text = lambda name, fetch=False: bundle
    (folder / 'info').mkdir()
    for core, text in (infos or {}).items():
        (folder / 'info' / f'{core}_libretro.info').write_text(text)
    return ra


def test_no_save_with_a_core_that_has_no_states():
    no, yes = 'systemid = "x"\nsavestate = "false"\n', 'systemid = "x"\nsavestate = "true"\n'
    # (RetroArch's own file, the buildbot's, its config) -> is Save offered?
    for own, bundle, cfg, want in (
            (no, '', {}, False), (yes, '', {}, True), ('systemid = "x"', '', {}, True),
            # An older RetroArch goes by its own file, whatever is newer.
            (no, yes, {}, False),
            # One without a systemid isn't read (see _info_dir_override).
            (None, no, {}, False), ('savestate = "true"', no, {}, False), (None, '', {}, True),
            (no, '', {'core_info_savestate_bypass': 'true'}, True)):
        with tempfile.TemporaryDirectory() as d:
            ra = retroarch(Path(d), cfg, {'cemu': own} if own else {}, bundle)
            ra.launched_emulator = ('', 5)
            assert ra.ingame_session('/roms/a.wua', 'cemu').can_save is want, (own, bundle, cfg)


def test_every_emulators_saves_are_waited_for():
    """Without them, Exit could close one that is still writing."""
    with tempfile.TemporaryDirectory() as d:
        home = Path(d)
        ra = retroarch(home)
        ra.rpcs3_drive = lambda: (None, False)     # what it says on RetroDECK
        image = home / 'xbox_hdd.qcow2'
        image.write_bytes(b'x')
        was = xbox_saves.standalone_hdds, retrodeck_vita3k.data_dir, retrodeck_rpcs3.data_dir
        xbox_saves.standalone_hdds = lambda home=None: [image]
        retrodeck_vita3k.data_dir = retrodeck_rpcs3.data_dir = lambda h=None: home
        try:
            for key, want in (('xemu', image), ('vita3k', home / 'ux0/user'),
                              ('rpcs3', home / 'dev_hdd0/home')):
                ra.launched_emulator = (key, os.getpid())
                session = ra.ingame_session('/roms/a.iso')
                assert ra._standalone_save_roots(key) == [want], key
                assert not session.can_save and not session.can_restart, key
        finally:
            (xbox_saves.standalone_hdds, retrodeck_vita3k.data_dir,
             retrodeck_rpcs3.data_dir) = was


def test_an_emulators_settings_are_for_the_one_that_plays():
    with tempfile.TemporaryDirectory() as d:
        ra = retroarch(Path(d))
        ra.standalone_emulator_status = lambda *a: {
            'key': 'rpcs3', 'name': 'RPCS3', 'executable': '/x/rpcs3', 'installed': True}
        asked, was = [], sync_core.title_ids.title_id_from_rom
        sync_core.title_ids.title_id_from_rom = lambda path, platform=None: \
            asked.append((path, platform)) or 'BLUS31426'
        try:
            ra.launched_emulator = ('rpcs3', 1)
            s = ra.emulator_settings('PlayStation 3', 'ps3', '', '/roms/a.iso')
            assert (s.key, s.name, s.game) == ('rpcs3', 'RPCS3', 'BLUS31426')
            assert asked == [('/roms/a.iso', 'ps3')]
            assert ra.emulator_settings('PlayStation 3', 'ps3', 'X', '/roms/a.iso').game == 'X'
            for other in (None, ('', 1), ('dolphin', 1)):   # a core, or another one
                ra.launched_emulator = other
                assert ra.emulator_settings('PlayStation 3', 'ps3') is None
        finally:
            sync_core.title_ids.title_id_from_rom = was


if __name__ == '__main__':
    for name, fn in list(globals().items()):
        if name.startswith('test_') and callable(fn):
            fn()
            print('ok', name)
    print('all passed')
