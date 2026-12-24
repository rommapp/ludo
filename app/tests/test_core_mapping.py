"""The Emulator Cores row for a platform a standalone emulator and a core share."""
import asyncio
from pathlib import Path
from unittest import mock

import pytest

from ludo_app.backend import LudoBackend
from ludo_app.host import HostProfile

DESKTOP = HostProfile("1.0.0", "-x86_64.AppImage", Path("/tmp/desk-rt"), "desktop")
CEMU = {'name': 'Cemu', 'installed': True}


@pytest.fixture
def b(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    b = LudoBackend(host=DESKTOP)
    ra = b._retroarch = mock.MagicMock()
    b._available_games = [{'platform_slug': 'wiiu', 'platform': 'Nintendo Wii U'}]
    pin = {'core': ''}
    ra.set_core_override.side_effect = lambda slug, core: pin.update(core=core)
    # As the engine does: the core once pinned, else nothing of RetroArch's.
    ra.describe_core_resolution.side_effect = lambda *a, **k: {
        'resolved_core': pin['core'] or None, 'override': pin['core'],
        'source': 'override' if pin['core'] else 'none', 'standalone_default': 'Cemu'}
    ra.standalone_emulator_status.side_effect = lambda *a: {} if pin['core'] else CEMU
    return b


def pick(b, core):
    return asyncio.run(b.set_core_override('wiiu', core))['mapping']


def test_going_back_to_auto_shows_the_standalone_again(b):
    pinned = pick(b, 'cemu')
    assert (pinned['source'], pinned['resolved_core']) == ('override', 'cemu')
    assert 'standalone' not in pinned
    auto = pick(b, '')
    assert (auto['source'], auto['resolved_core'], auto['standalone']) == ('standalone', 'Cemu', CEMU)


def test_an_optional_standalone_does_not_own_the_row(b):
    b._retroarch.standalone_emulator_status.side_effect = lambda *a: {**CEMU, 'optional': True}
    assert 'standalone' not in pick(b, '')
