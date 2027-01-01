"""search_games_local: what search shows before RomM answers."""
import threading

import pytest

from ludo_app.backend import LudoBackend

pytestmark = pytest.mark.asyncio


def game(rid, name, display=None, down=False):
    return {'rom_id': rid, 'name': name, 'display_name': display, 'platform': 'P', 'is_downloaded': down}


@pytest.fixture
def library():
    backend = LudoBackend.__new__(LudoBackend)
    backend._games_lock = threading.RLock()
    backend._disabled_platforms = lambda: set()
    backend._screenshot_mode = lambda: False
    backend._platform_name_for = lambda g: g['platform']
    backend._available_games = [
        game(1, 'pkmn_red', 'Pokémon Red', True), game(2, 'Zelda II'),
        game(3, 'zelda_oot', 'Zelda: Ocarina of Time'), game(4, 'Pokemon Blue')]
    return backend


async def ids(b, q):
    r = await b.search_games_local(q)
    assert r['success'], r
    return [g['rom_id'] for g in r['games']]


async def test_matches_titles_file_names_accents_and_words(library, monkeypatch):
    monkeypatch.setattr(library, '_is_offline', lambda: False)
    assert await ids(library, 'POKEMON') == [4, 1]
    assert await ids(library, 'pokémon') == [4, 1]
    assert await ids(library, 'pkmn') == [1]
    assert await ids(library, 'ocarina zelda') == [3]
    assert await ids(library, 'zelda mario') == []
    assert await ids(library, '  ') == []


async def test_offline_only_what_is_downloaded(library, monkeypatch):
    monkeypatch.setattr(library, '_is_offline', lambda: True)
    assert await ids(library, 'pokemon') == [1]
