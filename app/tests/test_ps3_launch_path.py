"""Play on a downloaded PS3 game: a folder holding an image, or a dump."""
import asyncio
import zipfile
from pathlib import Path

import pytest

from ludo_app.backend import LudoBackend
from ludo_app.host import HostProfile


@pytest.fixture
def backend(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    return LudoBackend(host=HostProfile("1.0.0", "-x86_64.AppImage", Path("/tmp/desk-rt"), "desktop"))


def make(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b'x')
    return path


def test_boots_the_image_or_the_dump(backend, tmp_path):
    iso = make(tmp_path / 'A' / 'A.dec.iso')
    make(tmp_path / 'A' / "Vimm's Lair.txt")
    assert backend._resolve_launch_path(str(iso.parent), None, 'ps3') == str(iso)
    sfb = make(tmp_path / 'B' / 'PS3_DISC.SFB')
    make(tmp_path / 'B' / 'PS3_GAME' / 'USRDIR' / 'movie.bin')
    assert backend._resolve_launch_path(str(sfb.parent), None, 'ps3') == str(sfb)
    make(tmp_path / 'C' / 'readme.txt')
    assert backend._resolve_launch_path(str(tmp_path / 'C'), None, 'ps3') is None


def test_an_archive_is_never_left_zipped(backend, tmp_path):
    arc = tmp_path / 'G.zip'
    with zipfile.ZipFile(arc, 'w') as z:
        z.writestr('PS3_GAME/PARAM.SFO', b'x')
    assert backend._archive_stays_zipped(arc, 'ps3') is False


def test_a_large_firmware_gets_the_time_it_needs(backend):
    backend._server_firmware_cache = {'ps3': {'files': [
        {'file_name': 'PS3UPDAT.PUP', 'size': 206_197_916}]}}
    gap = {'platform_slug': 'ps3', 'missing_bios': ['PS3UPDAT.PUP']}
    assert 100 < backend._bios_fetch_timeout(gap) <= 180
    assert backend._bios_fetch_timeout({'platform_slug': 'psx', 'missing_bios': ['a']}) == 25


def two_drives(backend, tmp_path):
    """RetroArch's core and RPCS3, both with a save of the same game."""
    from romm_sync_engine import ps3_link
    core, own = tmp_path / 'core/dev_hdd0', tmp_path / 'own/dev_hdd0'
    save = 'home/00000001/savedata/BCUS98281-S'
    for drive, data in ((core, b'core'), (own, b'own')):
        make(drive / save / 'DATA').write_bytes(data)
    link = ps3_link.Link(core, own, tmp_path / 'link.json', lambda: False, tmp_path / 'lock')
    backend._retroarch = type('RA', (), {
        'ps3_link': lambda self: link,
        'set_core_override': lambda self, slug, core: None,
        'standalone_emulator_status': lambda self, label, slug: {},
        'describe_core_resolution': lambda self, label, system_slug=None: {}})()
    backend._available_games = []
    return core, own, save


def test_a_ps3_launch_asks_before_joining_two_folders(backend, tmp_path):
    core, own, save = two_drives(backend, tmp_path)
    ps3, ps2 = {'platform_slug': 'ps3'}, {'platform_slug': 'ps2'}
    assert asyncio.run(backend._ps3_link_question(ps2)) == {}
    asked = asyncio.run(backend._ps3_link_question(ps3))
    assert [c['id'] for c in asked['ps3_link']['conflicts']] == [save]
    # A save left undecided is refused, and nothing moves.
    assert asyncio.run(backend.answer_ps3_link(True))['success'] is False
    assert not core.is_symlink()
    assert asyncio.run(backend.answer_ps3_link(True, {save: 'core'})) == {'success': True}
    assert core.is_symlink() and (own / save / 'DATA').read_bytes() == b'core'
    assert asyncio.run(backend._ps3_link_question(ps3)) == {}


def test_a_no_is_kept_until_rpcs3_is_picked_again(backend, tmp_path):
    core, _own, _save = two_drives(backend, tmp_path)
    assert asyncio.run(backend.answer_ps3_link(False)) == {'success': True}
    assert asyncio.run(backend._ps3_link_question({'platform_slug': 'ps3'})) == {}
    assert 'ps3_link' not in asyncio.run(backend.set_core_override('ps3', 'rpcs3'))
    assert 'ps3_link' in asyncio.run(backend.set_core_override('ps3', 'standalone:rpcs3'))
    assert not core.is_symlink()
