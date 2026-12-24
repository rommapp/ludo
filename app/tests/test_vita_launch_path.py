"""Play on a downloaded PS Vita game: the core opens its .zip itself."""
import zipfile
from pathlib import Path

import pytest

from ludo_app.backend import LudoBackend
from ludo_app.host import HostProfile


@pytest.fixture
def backend(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    return LudoBackend(host=HostProfile("1.0.0", "-x86_64.AppImage", Path("/tmp/desk-rt"), "desktop"))


def archive(path, *names):
    with zipfile.ZipFile(path, 'w') as z:
        for n in names:
            z.writestr(n, b'x')
    return path


def test_the_games_zip_is_kept(backend, tmp_path):
    game = archive(tmp_path / 'G.zip', 'PCSG00163/eboot.bin', 'PCSG00163/data/movie.bin',
                   'PCSG00163/settings.ini')
    assert backend._maybe_unzip_download(game, None, 'psvita') == game
    assert backend._resolve_launch_path(str(game), None, 'psvita') == str(game)


def test_a_zip_around_a_package_is_opened(backend, tmp_path):
    wrapper = archive(tmp_path / 'W.zip', 'Game.vpk')
    out = backend._maybe_unzip_download(wrapper, None, 'psvita')
    assert backend._resolve_launch_path(str(out), None, 'psvita') == str(tmp_path / 'W' / 'Game.vpk')


def test_an_unpacked_game_starts_its_program(backend, tmp_path):
    program = tmp_path / 'F' / 'PCSG00163' / 'eboot.bin'
    program.parent.mkdir(parents=True)
    program.write_bytes(b'x')
    (program.parent / 'data.bin').write_bytes(b'x' * 99)
    assert backend._resolve_launch_path(str(tmp_path / 'F'), None, 'psvita') == str(program)
