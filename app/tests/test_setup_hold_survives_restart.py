"""The wizard's library-fetch hold must survive a plugin restart.

Pairing inside the wizard holds the library walk until the platform switches
are set, but the hold lived only in memory: a restart mid-wizard (a reboot, a
plugin update) connected as if setup were done and walked every platform
before the user had chosen any (found on the RG556). It is persisted now, with
an expiry so a setup abandoned after pairing can't hold the library forever.

Run with:  pytest app/tests
"""
import time
from pathlib import Path

import pytest

from ludo_app import backend as backend_mod
from ludo_app.backend import LudoBackend
from ludo_app.host import HostProfile

DESKTOP = HostProfile("1.0.0", "-x86_64.AppImage", Path("/tmp/desk-rt"), "desktop")


@pytest.fixture
def backend(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    ds = backend_mod.load_decky_settings()
    ds.pop('setup_hold_until', None)
    ds.pop('needs_onboarding', None)
    backend_mod.save_decky_settings(ds)
    b = LudoBackend(host=DESKTOP)
    monkeypatch.setattr(b, '_stop_sync', lambda *a, **k: None)
    monkeypatch.setattr(b, '_start_sync', lambda *a, **k: None)
    monkeypatch.setattr(backend_mod, '_record_activity', lambda *a, **k: None)
    return b


async def test_first_pairing_persists_the_hold(backend):
    await backend._apply_pairing('https://romm.invalid', 'tok-1')
    assert backend_mod._setup_hold_active()


async def test_pairing_again_persists_nothing(backend):
    s = backend._require_settings()
    s.set('RomM', 'url', 'https://romm.invalid')
    s.set('RomM', 'client_token', 'tok-old')
    await backend._apply_pairing('https://romm.invalid', 'tok-new')
    assert not backend_mod._setup_hold_active()


async def test_finishing_the_wizard_clears_it(backend, monkeypatch):
    await backend._apply_pairing('https://romm.invalid', 'tok-1')
    monkeypatch.setattr(backend, '_connect_to_romm', lambda *a, **k: True, raising=False)
    await backend.finish_onboarding()
    assert not backend_mod._setup_hold_active()


def test_the_hold_expires():
    ds = backend_mod.load_decky_settings()
    ds['setup_hold_until'] = time.time() - 1
    backend_mod.save_decky_settings(ds)
    assert not backend_mod._setup_hold_active()
