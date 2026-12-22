"""Play on a downloaded Xbox 360 game: an image, a package, or several discs."""
import asyncio
from pathlib import Path

import pytest

from ludo_app.backend import LudoBackend
from ludo_app.host import HostProfile


@pytest.fixture
def backend(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    return LudoBackend(host=HostProfile("1.0.0", "-x86_64.AppImage", Path("/tmp/desk-rt"), "desktop"))


def make(path, data=b'x'):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def discs(backend, folder):
    backend._games_index = lambda: {7: {
        'rom_id': 7, 'is_downloaded': True, 'platform_slug': 'xbox360',
        'local_path': str(folder)}}
    return [d['name'] for d in asyncio.run(backend.get_local_discs(7))['discs']]


def test_one_game_has_nothing_to_pick(backend, tmp_path):
    iso = make(tmp_path / 'A' / 'A.iso')
    make(tmp_path / 'A' / 'A.m3u')
    assert backend._resolve_launch_path(str(iso.parent), None, 'xbox360') == str(iso)
    assert discs(backend, iso.parent) == []
    head = bytearray(0x400)
    head[:4], head[0x346] = b'LIVE', 0x70
    god = make(tmp_path / 'B' / '555307E5' / '00007000' / 'ABCD', bytes(head))
    make(god.with_name('ABCD.data') / 'Data0000')
    assert backend._resolve_launch_path(str(tmp_path / 'B'), None, 'xbox360') == str(god)
    assert discs(backend, tmp_path / 'B') == []


def test_a_game_on_two_discs_offers_them(backend, tmp_path):
    first = make(tmp_path / 'C' / 'C (Disc 1).iso')
    second = make(tmp_path / 'C' / 'C (Disc 2).iso')
    make(tmp_path / 'C' / 'C.m3u')
    # Not the playlist: Xenia cannot open one.
    assert discs(backend, tmp_path / 'C') == [first.name, second.name]
    assert backend._resolve_launch_path(str(tmp_path / 'C'), None, 'xbox360') == str(first)
    assert backend._resolve_launch_path(
        str(tmp_path / 'C'), second.name, 'xbox360') == str(second)
