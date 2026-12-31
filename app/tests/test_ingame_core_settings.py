"""The in-game menu's core settings: when they are written, and what is started."""
import time
from types import SimpleNamespace

import pytest

from ludo_app.ingame_menu import InGameMenu
from romm_sync_engine import core_settings

FOUND = {'core': 'Snes9x', 'hidden': [], 'categories': {}, 'options': [
    {'key': 'region', 'name': 'Region', 'info': '', 'category': '', 'default': 'auto',
     'values': [['auto', 'Auto'], ['pal', 'PAL']]},
    {'key': 'pcsx2_bios', 'name': 'BIOS', 'info': '', 'category': '', 'default': 'a',
     'values': [['a', 'a'], ['b', 'b']]}]}
AGAIN = {'rom_id': 40, 'disc': None, 'sibling_rom_id': None}


class Session:
    core, content, port, synced, can_save = 'snes9x', '/roms/a.sfc', 55355, False, True

    def __init__(self, folder):
        self.did, self.quits, self.saves, self.ended = [], True, folder / 'a.state', False
        self.saves.write_text('x')

    def save(self):
        self.did.append('save')
        return self.saves

    def quit(self):
        self.did.append('quit')
        return self.quits

    def wait_gone(self):
        return self.quits

    def watch_end(self):
        while not self.ended:
            time.sleep(0.01)
        return True


@pytest.fixture
def menu(tmp_path):
    opt = tmp_path / 'Snes9x.opt'
    s = Session(tmp_path)
    ra = SimpleNamespace(
        ingame_menu=True, ingame_combo=(), alive=True,
        ingame_session=lambda *a: s, get_available_cores=lambda: {'snes9x': '/c.so'},
        read_core_settings=lambda core, language='en': FOUND,
        core_settings_files=lambda core, content='': core_settings.Files(opt, opt, content=content))
    ra.emulator_process_running = lambda: ra.alive
    m = InGameMenu(SimpleNamespace(_retroarch=ra, _auto_sync=None), tmp_path / 'ingame')
    m.launched({'rom_id': 40, 'name': 'A'}, '/roms/a.sfc', 'snes9x', 'SNES', AGAIN)
    return SimpleNamespace(m=m, s=s, ra=ra, opt=opt)


def until(what):
    end = time.monotonic() + 5
    while not what() and time.monotonic() < end:
        time.sleep(0.01)
    return what()


@pytest.mark.asyncio
async def test_the_list_leaves_out_what_ludo_sets(menu):
    r = await menu.m.core_settings()
    assert r['success'] and r['core'] == 'Snes9x'
    assert [o['key'] for s in r['sections'] for o in s['options']] == ['region']


@pytest.mark.asyncio
async def test_save_and_restart(menu):
    r = await menu.m.set_core_settings({'region': 'pal', 'pcsx2_bios': 'b', 'made_up': '1'}, 'save')
    assert r == {'success': True, 'saved': True, 'start': AGAIN}
    assert menu.s.did == ['save', 'quit']
    assert core_settings.values_in(menu.opt) == {'region': 'pal'}
    assert menu.m.take_resume(40) is True


@pytest.mark.asyncio
async def test_restart_without_saving_starts_over(menu):
    r = await menu.m.set_core_settings({'region': 'pal'}, 'restart')
    assert r['start'] == AGAIN and menu.s.did == ['quit']
    assert menu.m.take_resume(40) is False


@pytest.mark.asyncio
async def test_a_save_that_fails_closes_nothing(menu):
    menu.s.save = lambda: None
    r = await menu.m.set_core_settings({'region': 'pal'}, 'save')
    assert r == {'success': False, 'saved': False}
    assert menu.s.did == [] and not menu.opt.exists() and not menu.m._pending


@pytest.mark.asyncio
async def test_a_game_that_stays_keeps_its_file_until_it_goes(menu):
    menu.s.quits = False
    r = await menu.m.set_core_settings({'region': 'pal'}, 'restart')
    assert not r['success'] and not menu.opt.exists()
    menu.s.ended = True
    assert until(menu.opt.exists)


@pytest.mark.asyncio
async def test_not_now_waits_for_the_end(menu):
    assert await menu.m.set_core_settings({'region': 'pal'}, 'later') == {'success': True}
    time.sleep(0.1)
    assert menu.s.did == [] and not menu.opt.exists()
    row = (await menu.m.core_settings())['sections'][0]['options'][0]
    assert (row['was'], row['value']) == ('auto', 'pal')
    menu.s.ended = True
    assert until(menu.opt.exists)
    assert until(lambda: not menu.m._pending)


@pytest.mark.asyncio
async def test_put_back_before_the_end_writes_nothing(menu):
    await menu.m.set_core_settings({'region': 'pal'}, 'later')
    await menu.m.set_core_settings({}, 'later')
    menu.s.ended = True
    time.sleep(0.1)
    assert not menu.opt.exists()


def test_the_next_launch_writes_what_is_left(menu):
    menu.m._pending.keep('Snes9x', {'region': 'pal'}, {'region': 'auto'}, '/roms/a.sfc')
    menu.m.before_launch()              # a RetroArch is still there
    assert not menu.opt.exists()
    menu.ra.alive = False
    menu.m.before_launch()
    assert core_settings.values_in(menu.opt) == {'region': 'pal'}


def test_offered_only_where_it_can_be_used(menu):
    s = menu.s
    assert menu.m._has_core_settings(s)
    menu.ra.get_available_cores = lambda: {}
    assert not menu.m._has_core_settings(s)
    menu.ra.get_available_cores = lambda: {'snes9x': '/c.so'}
    menu.m._again = None
    assert not menu.m._has_core_settings(s)
