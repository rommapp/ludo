"""No "changed on RomM" while Ludo is already fetching the change.

At a start the page could ask between the login and the connect's own update:
the banner then named what was there a second later, and stayed.
"""
from types import SimpleNamespace

import pytest

from ludo_app.backend import LudoBackend


@pytest.fixture
def backend():
    b = LudoBackend.__new__(LudoBackend)
    b._library_busy, b._library_progress = False, None
    b._library_platform_totals = {1: 5}
    b._library_auto_update, b._defer_library_fetch = lambda: True, False
    b._disabled_platforms = lambda: set()
    b._platform_row_disabled = lambda p, disabled: False
    b.during = lambda: None

    def platforms():
        b.during()
        return [{'id': 1, 'display_name': 'Nintendo DS', 'rom_count': 14}]
    b._romm_client = SimpleNamespace(authenticated=True, get_platforms=platforms)
    return b


async def test_a_change_is_told(backend):
    res = await backend.check_library_stale()
    assert (res['stale'], res['added'], res['platforms']) == (True, 9, ['Nintendo DS'])
    assert 'busy' not in res


async def test_by_itself_only_when_it_may(backend):
    assert (await backend.check_library_stale())['auto']
    backend._defer_library_fetch = True         # the wizard isn't done choosing
    assert not (await backend.check_library_stale())['auto']
    backend._defer_library_fetch, backend._library_auto_update = False, lambda: False
    assert not (await backend.check_library_stale())['auto']


async def test_not_while_connecting(backend):
    with backend._connect_lock:
        res = await backend.check_library_stale()
    assert res['busy'] and not res['stale']


async def test_not_when_the_update_ran_meanwhile(backend):
    def updated():
        backend._library_platform_totals = {1: 14}
    backend.during = updated
    res = await backend.check_library_stale()
    assert res['busy'] and not res['stale']


async def test_not_when_an_update_began_meanwhile(backend):
    def began():
        backend._library_busy = True
    backend.during = began
    res = await backend.check_library_stale()
    assert res['busy'] and not res['stale']
