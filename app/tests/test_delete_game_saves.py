"""Deleting a game never takes a save that isn't confirmed on RomM unasked."""
import time
from types import SimpleNamespace

import pytest

from ludo_app.backend import LudoBackend
from ludo_app.host import HostProfile


@pytest.fixture
def b(monkeypatch, tmp_path):
    monkeypatch.setenv('HOME', str(tmp_path))
    rom, save = tmp_path / 'G.nes', tmp_path / 'G.srm'
    rom.write_bytes(b'r' * 4096)
    save.write_bytes(b'progress')
    b = LudoBackend(host=HostProfile('1.0.0', '-x.AppImage', tmp_path / 'rt', 'desktop'))
    b._settings = SimpleNamespace(get=lambda s, k, d=None: str(tmp_path) if k == 'rom_directory' else d)
    b._forget_steam_shortcuts = lambda ids: None
    b._ps3_add_ons = SimpleNamespace(forget=lambda g: None)
    b._available_games = [{'rom_id': 7, 'name': 'G', 'file_name': rom.name, 'platform_slug': 'nes',
                           'is_downloaded': True, 'local_path': str(rom)}]
    b.asked, b.blocked = [], []
    b.answer = 'ok'

    def secured(ids):
        b.asked.append(list(ids))
        return b.answer
    b._auto_sync = SimpleNamespace(
        saves_secured=secured, block_save_downloads=b.blocked.append,
        save_paths_for_rom=lambda rid: [p for p in (save,) if rid == 7 and p.exists()])
    b._is_offline = lambda: False
    b.rom, b.save = rom, save
    return b


async def test_saves_on_romm_go_with_the_game(b):
    r = await b.delete_game(7)
    assert r['success'] and r['deleted_saves'] == 1
    assert not b.rom.exists() and not b.save.exists() and b.asked == [[7]]


@pytest.mark.parametrize('why', ['unsynced', 'unknown'])
async def test_otherwise_nothing_is_deleted_and_the_player_is_asked(b, why):
    b.answer = why
    r = await b.delete_game(7)
    assert r['ask'] == why and not r['success']
    assert b.rom.exists() and b.save.exists() and not b.blocked
    assert b._available_games[0]['is_downloaded'] is True


async def test_keep_saves(b):
    r = await b.delete_game(7, 'keep')
    assert r['success'] and not b.rom.exists() and b.save.exists()
    assert not b.asked and not b.blocked


async def test_delete_saves_anyway(b):
    r = await b.delete_game(7, 'delete')
    assert r['success'] and not b.rom.exists() and not b.save.exists() and not b.asked


async def test_offline_asks_without_trying(b):
    b._is_offline = lambda: True
    assert (await b.delete_game(7))['ask'] == 'unknown' and not b.asked
    b.save.unlink()
    assert (await b.delete_game(7))['success']


async def test_a_slow_server_ends_in_the_question(b):
    b._SECURE_SAVES_TIMEOUT = 0.05
    b._auto_sync.saves_secured = lambda ids: time.sleep(0.3) or 'ok'
    assert (await b.delete_game(7))['ask'] == 'unknown' and b.save.exists()


async def test_a_game_gone_from_romm_has_its_own_warning(b):
    b.answer = 'unsynced'
    b._available_games[0]['is_orphan'] = True
    assert (await b.delete_game(7))['success'] and not b.asked


async def test_count(b):
    assert await b.count_local_saves(7) == 1
    b._auto_sync = None
    assert await b.count_local_saves(7) == 0
