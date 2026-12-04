"""The Installed collection: what is on this machine, listed as a collection.

There was no way to see the downloaded games as one list; Home's Recently
Downloaded row stops at 15. Ludo adds one collection of its own, computed from
the library on every look: a game whose file is here. Nothing is stored,
nothing goes to RomM.
"""
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'engine'))

from ludo_app.backend import LudoBackend, INSTALLED_KEY  # noqa: E402
from ludo_app.host import HostProfile  # noqa: E402

DESKTOP = HostProfile(version='0', asset_suffix='.zip', download_dir=Path('/tmp'), name='desktop')


@pytest.fixture
def backend(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    b = LudoBackend(host=DESKTOP)
    b._settings = SimpleNamespace(get=lambda *a, **k: '')
    (tmp_path / 'mario.sfc').write_bytes(b'x')
    (tmp_path / 'kirby.sfc').write_bytes(b'x')
    b._available_games = [
        {'rom_id': 1, 'name': 'Mario', 'platform_slug': 'snes', 'platform': 'SNES',
         'is_downloaded': True, 'local_path': str(tmp_path / 'mario.sfc'), 'cover_path': '/c/mario.png'},
        {'rom_id': 2, 'name': 'Kirby', 'platform_slug': 'snes', 'platform': 'SNES',
         'is_downloaded': True, 'local_path': str(tmp_path / 'kirby.sfc'), 'cover_path': '/c/kirby.png'},
        {'rom_id': 3, 'name': 'Zelda', 'platform_slug': 'snes', 'platform': 'SNES',
         'is_downloaded': False, 'cover_path': '/c/zelda.png'},
    ]
    b._romm_collections = []
    b._romm_smart_collections = []
    b._romm_virtual_collections = [{'id': 'YWJj', 'name': 'Action', 'rom_count': 3}]
    monkeypatch.setattr(b, '_is_offline', lambda: False)
    return b


@pytest.mark.asyncio
async def test_installed_is_listed_first_among_the_virtual_collections(backend):
    r = await backend.get_library_groups('collection')
    assert r['success']
    keys = [g['key'] for g in r['groups']]
    assert keys == [INSTALLED_KEY, 'YWJj']
    g = r['groups'][0]
    assert g['label'] == 'Installed' and g['virtual'] and g['kind'] == 'virtual' and g['local']
    assert g['count'] == 2 and g['downloaded'] == 2
    # The mosaic: the downloaded games' covers, nothing from the one that is not here.
    assert sorted(g['covers']) == ['/c/kirby.png', '/c/mario.png']


@pytest.mark.asyncio
async def test_installed_holds_the_downloaded_games(backend):
    r = await backend.get_library_games('collection', INSTALLED_KEY)
    assert r['success']
    assert sorted(g['rom_id'] for g in r['games']) == [1, 2]
    assert all(g['is_downloaded'] for g in r['games'])


@pytest.mark.asyncio
async def test_installed_follows_the_machine(backend):
    # A game deleted leaves it; nothing is stored.
    backend._available_games[0]['is_downloaded'] = False
    backend._available_games[1]['is_downloaded'] = False
    r = await backend.get_library_games('collection', INSTALLED_KEY)
    assert r['games'] == []
    g = (await backend.get_library_groups('collection'))['groups'][0]
    assert g['count'] == 0 and g['covers'] == []


@pytest.mark.asyncio
async def test_installed_is_the_collection_that_works_offline(backend, monkeypatch):
    monkeypatch.setattr(backend, '_is_offline', lambda: True)
    r = await backend.get_library_groups('collection')
    assert [g['key'] for g in r['groups']] == [INSTALLED_KEY]
    r = await backend.get_library_games('collection', INSTALLED_KEY)
    assert sorted(g['rom_id'] for g in r['games']) == [1, 2]


@pytest.mark.asyncio
async def test_installed_games_are_not_removed_together(backend, tmp_path):
    assert await backend.delete_collection_roms(INSTALLED_KEY, 'collection') is False
    assert (tmp_path / 'mario.sfc').exists()
