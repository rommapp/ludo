"""The in-game menu's bookkeeping around a launch."""
import threading
import time
from types import SimpleNamespace

import pytest

from ludo_app.ingame_menu import InGameMenu

GAME = {'rom_id': 40, 'name': 'Home Alone'}


def make(tmp_path, on=True):
    asked = []
    ra = SimpleNamespace(ingame_menu=on, ingame_combo=('l3', 'r3'), ingame_session=lambda *a: asked.append(a) or 'session')
    return InGameMenu(SimpleNamespace(_retroarch=ra, _auto_sync=None), tmp_path), asked


def test_a_failed_launch_leaves_the_game_before_it(tmp_path):
    m, _ = make(tmp_path)
    m.launched(GAME, '/a.sfc', 'snes9x', 'SNES')
    first = m._current()
    undo = m.launched({'rom_id': 41, 'name': 'Other'}, '/b.sfc', 'snes9x', 'SNES')
    assert m._session is None and m._game['rom_id'] == 41
    undo()
    assert m._session is first and m._game['rom_id'] == 40


def test_the_session_waits_until_it_is_needed(tmp_path):
    m, asked = make(tmp_path)
    m.launched(GAME, '/a.sfc', 'snes9x', 'SNES')
    assert not asked
    assert m._current() == 'session' == m._current()
    assert len(asked) == 1


@pytest.mark.asyncio
async def test_no_menu_where_the_host_has_none(tmp_path):
    m, asked = make(tmp_path, on=False)
    m.launched(GAME, '/a.sfc', 'snes9x', 'SNES')()
    assert (await m.open())['success'] is False
    assert (await m.running()) == {'running': False}
    assert not asked


def test_save_and_exit_is_continued_once(tmp_path):
    m, _ = make(tmp_path)
    m._set_resume(40, True)
    again, _ = make(tmp_path)          # after a restart of Ludo
    assert again.take_resume(41) is False
    assert again.take_resume(40) is True
    assert again.take_resume(40) is False


def test_the_launch_before_is_forgotten_until_the_new_one_is_there(tmp_path):
    m, _ = make(tmp_path)
    ra = m._plugin._retroarch
    ra.launched_emulator = ('eden', 5)
    undo = m.launched(GAME, '/a.nsp', '', 'Nintendo Switch')
    assert ra.launched_emulator is None
    undo()
    assert ra.launched_emulator == ('eden', 5)


def test_a_game_steam_starts_is_listened_to(tmp_path, monkeypatch):
    from romm_sync_engine import events, pad_combo
    made, told = [], []

    class Watch:
        def __init__(self, hold, alive, buttons):
            self.hold, self.alive, self.buttons, self.up = hold, alive, buttons, False
            made.append(self)

        def start(self):
            self.up = True
            return self

        def stop(self):
            self.up = False
    monkeypatch.setattr(pad_combo, 'ComboWatch', Watch)
    monkeypatch.setattr(events, 'publish', told.append)
    m, _ = make(tmp_path)
    ra = m._plugin._retroarch
    ra.emulator_process_running = lambda: True
    ra.ingame_session = lambda *a: SimpleNamespace(keeper=False)
    m.launched(GAME, '/a.sfc', 'snes9x', 'SNES')
    m.steam_starts('')
    assert ra.launched_emulator == ('', None) and made[0].up and made[0].alive()
    made[0].hold()
    assert told == ['ingame']
    assert m._current().keeper is True      # nobody else would un-pause it
    m.launched(GAME, '/b.sfc', 'snes9x', 'SNES')
    m.steam_starts('eden')
    assert not made[0].up and made[1].up
    m.stop()
    assert not made[1].up


def test_no_listening_without_a_menu(tmp_path):
    m, _ = make(tmp_path, on=False)
    m.launched(GAME, '/a.sfc', 'snes9x', 'SNES')
    m.steam_starts('')
    assert m._combo is None and m._plugin._retroarch.launched_emulator is None


@pytest.mark.asyncio
async def test_the_buttons_can_be_turned_off(tmp_path):
    m, _ = make(tmp_path)
    ra = m._plugin._retroarch
    ra.ingame_combo = []
    ra.emulator_process_running = lambda: True
    s = SimpleNamespace(keeper=False, answers=lambda: True, port=1)
    ra.ingame_session = lambda *a: s
    m._open = lambda session: {'success': True}
    undo = m.launched(GAME, '/a.sfc', 'snes9x', 'SNES')
    m.steam_starts('')
    assert m._combo is None                     # nobody listens for them
    assert (await m.open(True))['success'] is False
    # The other ways in still work, and a paused game is still looked after.
    assert (await m.open())['success'] is True
    assert s.keeper is True
    assert await m.running() == {'combo': [], 'running': True}
    ra.ingame_combo = ['select', 'r1']          # counts from the next game
    assert (await m.open(True))['success'] is False
    m.launched(GAME, '/a.sfc', 'snes9x', 'SNES')
    assert (await m.open(True))['success'] is True
    undo()
    assert (await m.open(True))['success'] is False


@pytest.mark.asyncio
async def test_the_choice_is_kept_and_on_at_first(monkeypatch):
    from ludo_app import backend as B
    kept = {}
    monkeypatch.setattr(B, 'load_decky_settings', lambda: dict(kept))
    monkeypatch.setattr(B, 'save_decky_settings', kept.update)
    p = B.LudoBackend.__new__(B.LudoBackend)
    assert await p.get_ingame_combo() == ['l3', 'r3']
    assert await p.set_ingame_combo([]) == []
    assert await p.get_ingame_combo() == []
    assert await p.set_ingame_combo(['select', 'r1']) == ['select', 'r1']
    for wrong in (['l3'], ['l3', 'home'], None, True):
        assert await p.set_ingame_combo(wrong) == ['select', 'r1']
    kept['ingame_combo'] = False                # as it was stored when a switch
    assert await p.get_ingame_combo() == []
    kept['ingame_combo'] = True
    assert await p.get_ingame_combo() == ['l3', 'r3']


def _retroarch(cfg, combo, gaming_mode=False):
    from romm_sync_engine.sync_core import RetroArchInterface as R
    ra = R.__new__(R)
    ra.ingame_menu, ra.ingame_combo = True, combo
    ra._retroarch_cfg_value = lambda k: cfg.get(k, '')
    ra._gamescope_running = lambda: gaming_mode
    ra.is_retrodeck_installation = lambda: False
    return ra


def test_the_emulator_keeps_what_the_menu_does_not_need():
    # RetroDECK's: its menu on L3 + R3, Quit on Select + Start.
    cfg = {'input_menu_toggle_gamepad_combo': '2', 'input_quit_gamepad_combo': '4',
           'input_enable_hotkey_btn': '4', 'input_exit_emulator_btn': '7'}
    menu, quits, hotkey = ('input_menu_toggle_gamepad_combo = "0"', 'input_quit_gamepad_combo = "0"',
                           'input_exit_emulator_btn = "nul"')
    for combo, off in ((['l3', 'r3'], {menu}), (['select', 'start'], {quits, hotkey}),
                       (['select', 'start', 'r1'], {quits, hotkey}), (['l3', 'r1'], set()), ([], set())):
        lines = _retroarch(cfg, combo)._ingame_menu_lines()
        assert lines and {x for x in lines if 'combo' in x or 'exit_emulator' in x} == off, combo


def test_retroarchs_menu_on_the_sticks_in_gaming_mode_unless_they_open_ludos():
    for combo, given in ((['l3', 'r3'], ''), (['select', 'start'], '2'), ([], '2')):
        assert _retroarch({}, combo, gaming_mode=True)._menu_toggle_combo() == given
    ra = _retroarch({}, ['l3', 'r3'], gaming_mode=True)
    ra.ingame_menu = False
    assert ra._menu_toggle_combo() == '2'


@pytest.mark.asyncio
async def test_retroarchs_own_menu(tmp_path):
    asked = []
    m, _ = make(tmp_path)
    s = SimpleNamespace(own_menu=lambda: asked.append(1) or True)
    m._plugin._retroarch.ingame_session = lambda *a: s
    m.launched(GAME, '/a.sfc', 'snes9x', 'SNES')
    assert await m.own_menu() == {'success': True} and asked
    m._session = SimpleNamespace()              # an emulator without one
    assert await m.own_menu() == {'success': False}


def test_a_states_picture_gets_the_games_shape(tmp_path):
    import base64
    import io
    from PIL import Image
    pic = tmp_path / 'x.state.png'
    Image.new('RGB', (256, 224)).save(pic)
    m, _ = make(tmp_path)
    state = {'slot': 0, 'time': 1, 'before_loading': False, 'other_core': False, 'picture': str(pic)}
    s = SimpleNamespace(states=lambda: [state], read_picture=lambda p: pic.read_bytes(),
                        game_shape=lambda: 4 / 3)

    def size():
        url = m._states(s)['states'][0]['picture']
        return Image.open(io.BytesIO(base64.b64decode(url.split(',')[1]))).size
    assert size() == (299, 224)
    del s.game_shape                    # an emulator of its own: as it is
    assert size() == (256, 224)


def test_a_launch_continues_once_the_emulator_answers(tmp_path):
    m, _ = make(tmp_path)
    answers = [False, False, True]
    asked = threading.Event()

    def load():
        got = answers.pop(0)
        if not answers:
            asked.set()
        return got
    m._plugin._retroarch.ingame_session = lambda *a: SimpleNamespace(load_newest=load)
    m.launched(GAME, '/a.iso', '', 'PS2')
    m._plugin._retroarch.launched_emulator = ('pcsx2', 5)
    m.continue_there()
    assert asked.wait(5)
    assert not [t for t in threading.enumerate() if t.name == 'ludo-menu-continue' and t.join(2)]


def test_the_next_launch_ends_the_wait(tmp_path):
    m, _ = make(tmp_path)
    m._plugin._retroarch.ingame_session = lambda *a: SimpleNamespace(load_newest=lambda: False)
    m.launched(GAME, '/a.iso', '', 'PS2')
    m._plugin._retroarch.launched_emulator = ('pcsx2', 5)
    m.continue_there()
    m.launched({'rom_id': 41, 'name': 'Other'}, '/b.iso', '', 'PS2')
    end = time.time() + 5
    while time.time() < end and any(t.name == 'ludo-menu-continue' for t in threading.enumerate()):
        time.sleep(0.02)
    assert not any(t.name == 'ludo-menu-continue' for t in threading.enumerate())


@pytest.mark.asyncio
async def test_states_of_an_emulator_of_its_own_are_not_uploaded(tmp_path):
    m, _ = make(tmp_path)
    sent = []
    m._plugin._auto_sync = SimpleNamespace(
        upload_enabled=True, process_save_upload=lambda p: sent.append(p),
        _record_synced=lambda p: sent.append(p), _save_upload_fingerprints=lambda: None)
    made = tmp_path / 'x.p2s'
    made.write_bytes(b'x')
    s = SimpleNamespace(synced=False, save=lambda: made, load=lambda n: True, quit=lambda: True,
                        states=lambda: [{'before_loading': True, 'path': str(made)}])
    m._plugin._retroarch.ingame_session = lambda *a: s
    m.launched(GAME, '/a.iso', '', 'PS2')
    assert (await m.save())['success'] and (await m.load(1))['success']
    assert (await m.exit(True)) == {'success': True, 'saved': True}
    time.sleep(0.1)
    assert sent == [] and m.take_resume(40) is True


def test_retroarch_was_told_at_launch_where_to_continue(tmp_path):
    """And its session isn't made early: its folders may not be known yet."""
    m, asked = make(tmp_path)
    m.launched(GAME, '/a.sfc', 'snes9x', 'SNES')
    m._plugin._retroarch.launched_emulator = ('', 5)
    m.continue_there()
    for t in threading.enumerate():
        if t.name == 'ludo-menu-continue':
            t.join(2)
    assert not asked and not any(t.name == 'ludo-menu-continue' for t in threading.enumerate())


@pytest.mark.asyncio
async def test_how_to_open_it_is_shown_once_and_only_where_there_is_one(monkeypatch):
    from ludo_app import backend as B
    kept = {}
    monkeypatch.setattr(B, 'load_decky_settings', lambda: dict(kept))
    monkeypatch.setattr(B, 'save_decky_settings', lambda s: kept.update(s) or True)
    own, core, gamescope = {}, ['snes9x'], [False]
    p = B.LudoBackend.__new__(B.LudoBackend)
    p._host = SimpleNamespace(ingame_menu=True, in_steam=False)
    p._games_index = lambda: {40: {'rom_id': 40, 'is_downloaded': True}, 41: {'rom_id': 41, 'is_downloaded': False}}
    p._variant_game = lambda *a: None
    p._platform_name_for = lambda g: 'SNES'
    p._retroarch = SimpleNamespace(
        _gamescope_running=lambda: gamescope[0], standalone_emulator_status=lambda *a: own,
        suggest_core_for_platform=lambda *a, **k: (core[0], ''), _core_saves_states=lambda c: c != 'dosbox')

    async def shown(rom=40):
        return (await p.ingame_intro(rom))['show']
    assert await p.ingame_intro(40) == {
        'show': True, 'buttons': ['l3', 'r3'], 'can_save': True, 'can_restart': True}
    await p.set_ingame_combo(['select', 'start'])
    assert (await p.ingame_intro(40))['buttons'] == ['select', 'start']
    core[0] = 'dosbox'
    assert (await p.ingame_intro(40))['can_save'] is False
    core[0] = None                              # the picker comes first
    assert not await shown()
    core[0] = 'snes9x'
    assert not await shown(41)                  # not downloaded
    own.update(key='eden', installed=True, executable='/eden')
    out = await p.ingame_intro(40)
    assert out['show'] and not out['can_save'] and not out['can_restart']
    own['installed'] = False
    assert not await shown()
    own.clear()
    gamescope[0] = True                         # the desktop app in Gaming Mode
    assert not await shown()
    p._host.in_steam = True                     # the plugin there
    assert await shown()
    gamescope[0] = p._host.in_steam = False
    await p.set_ingame_combo([])
    assert not await shown()
    await p.set_ingame_combo(['l3', 'r3'])
    p._host.ingame_menu = False
    assert not await shown()
    p._host.ingame_menu = True
    assert await shown()
    assert (await p.ingame_intro_seen())['success'] is True
    assert not await shown()
