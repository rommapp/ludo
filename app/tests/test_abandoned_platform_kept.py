"""A platform whose walk stopped before any of its rows landed keeps the
entries it had, instead of vanishing from the library.

The per-platform reconcile already leaves such a platform untouched; the
cold connect and the full refresh rebuild the library from the walk's rows
and used to install the absence. The helper here is what both now call on
an incomplete walk.
"""

import logging

from ludo_app.backend import LudoBackend


def entry(rom_id, pid, platform='Linux', downloaded=False):
    return {
        'rom_id': rom_id, 'name': f'game {rom_id}', 'platform': platform,
        'platform_slug': platform.lower(), 'is_downloaded': downloaded,
        'romm_data': {'id': rom_id, 'platform_id': pid},
    }


def test_abandoned_platform_without_rows_is_carried(caplog):
    previous = [entry(1, 7), entry(2, 7, downloaded=True), entry(3, 9, 'SNES')]
    new = [entry(3, 9, 'SNES'), entry(4, 9, 'SNES')]
    with caplog.at_level(logging.INFO):
        kept = LudoBackend._keep_abandoned_platforms(new, previous, {7})
    assert kept == 2
    assert [g['rom_id'] for g in new] == [3, 4, 1, 2]
    assert new[3]['is_downloaded'] is True
    assert new[2] is not previous[0]
    assert 'Linux: kept 2 game(s) from the last complete walk' in caplog.text


def test_platform_with_some_rows_landed_is_not_mixed():
    previous = [entry(1, 7), entry(2, 7)]
    new = [entry(1, 7)]
    assert LudoBackend._keep_abandoned_platforms(new, previous, {7}) == 0
    assert [g['rom_id'] for g in new] == [1]


def test_nothing_to_carry():
    assert LudoBackend._keep_abandoned_platforms([], [entry(1, 7)], set()) == 0
    assert LudoBackend._keep_abandoned_platforms([], [], {7}) == 0
    new = []
    assert LudoBackend._keep_abandoned_platforms(new, [entry(1, 9)], {7}) == 0
    assert new == []


def test_no_baseline_is_adopted_for_a_platform_the_last_walk_abandoned(monkeypatch, tmp_path, caplog):
    """The first reconcile adopts the server's counts as baselines. A platform
    the last walk abandoned must not get one: its rows in memory are not the
    server's, and a baseline would pin that until a cold connect. Without one
    it reads as changed and is re-walked."""
    from pathlib import Path
    from types import SimpleNamespace
    from ludo_app.host import HostProfile
    monkeypatch.setenv("HOME", str(tmp_path))
    b = LudoBackend(host=HostProfile("1.0.0", "-x86_64.AppImage", Path("/tmp/desk-rt"), "desktop"))
    b._romm_client = SimpleNamespace(
        authenticated=True, last_fetch_abandoned={7},
        get_platforms=lambda: [{'id': 7, 'name': 'Linux', 'rom_count': 6},
                               {'id': 9, 'name': 'SNES', 'rom_count': 40}])
    monkeypatch.setattr(b, "_disabled_platforms", lambda: set())
    probed = []
    monkeypatch.setattr(b, "_probe_platform_marks", lambda ids: probed.append(list(ids)) or {})
    b._library_platform_totals = None
    with caplog.at_level(logging.INFO):
        stats = b._reconcile_platforms()
    assert stats['checked'] == 2
    assert b._library_platform_totals == {9: 40}
    assert probed == [[9]]
    assert 'none for Linux, abandoned by the last walk' in caplog.text
    # A client without the attribute, or with nothing abandoned: every platform.
    b._romm_client.last_fetch_abandoned = set()
    b._library_platform_totals = None
    b._reconcile_platforms()
    assert b._library_platform_totals == {7: 6, 9: 40}
