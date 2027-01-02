"""Before a game is deleted, its saves are put on RomM, or the delete asks.

Run with `python3 engine/tests/test_saves_secured.py`.
"""

import contextlib
import os
import sys
import tempfile
import threading
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from romm_sync_engine.sync_core import AutoSyncManager  # noqa: E402

FAILURES = []


def check(name, got, want):
    ok = got == want
    print(f"{'ok  ' if ok else 'FAIL'} {name}: got={got!r} want={want!r}")
    if not ok:
        FAILURES.append(name)


CLEAN = {'session_id': 1, 'errors': 0, 'conflicts': [], 'no_op': 1}


def manager(files, summary=CLEAN, on_server=(), covered=None, uploads=True, enabled=True):
    m = AutoSyncManager.__new__(AutoSyncManager)
    m.enabled = enabled
    m.last_uploaded = {}
    m._session_sync_lock = threading.Lock()
    m.calls = []
    m.save_paths_for_rom = lambda rid: list(files) if rid == 7 else []
    m._tile_scope = lambda rid: {rid}
    m._state_in_channel = lambda rid, p: False

    def sync(trigger='', only_rom_id=None):
        m.calls.append(('sync', only_rom_id))
        return dict(summary)
    m.run_negotiated_save_sync = sync
    m.build_sync_inventory = lambda scope: [
        {'_path': str(p)} for p in (covered if covered is not None else
                                    [f for f in files if '.state' not in f.name])]

    def upload(p):
        m.calls.append(('state', p.name))
        if uploads:
            m.last_uploaded[str(p)] = (p.stat().st_size, p.stat().st_mtime)
    m.process_save_upload = upload
    resp = SimpleNamespace(raise_for_status=lambda: None, json=lambda: list(on_server))
    m.romm_client = SimpleNamespace(authenticated=True, base_url='http://romm.invalid',
                                    session=SimpleNamespace(get=lambda *a, **k: resp))
    return m


def real_sync(ops, upload_result=True):
    """The real negotiate and inventory, against a stand-in server."""
    from romm_sync_engine import sync_core
    sync_core._record_activity = lambda *a, **k: None
    d = Path(tempfile.mkdtemp())
    os.environ['HOME'] = str(d)
    save = d / 'G.srm'
    save.write_bytes(b'progress' * 20)
    sent = []
    m = AutoSyncManager.__new__(AutoSyncManager)
    m.enabled, m.last_uploaded, m.save_download_blocked = True, {}, set()
    m._session_sync_lock = threading.Lock()
    m.settings = SimpleNamespace(get=lambda *a: 'dev-1')
    m.get_games = lambda: [{'rom_id': 7, 'name': 'G', 'platform_slug': 'nes', 'is_downloaded': True}]
    m.save_paths_for_rom = lambda rid: [save]
    m.rom_id_for_save = lambda p: 7
    m.refresh_save_dirs = lambda: None
    m._save_upload_fingerprints = m._notify_sync_result = lambda *a, **k: None
    m._activity_upload = lambda *a: contextlib.nullcontext()
    m._saves_elsewhere = lambda ids: set()
    m._upload_name = lambda rid, p, slot: p.name
    m.log = lambda *a, **k: None
    m.retroarch = SimpleNamespace(
        save_dirs={}, get_save_subdir_mode=lambda k: 'none',
        get_emulator_info_from_path=lambda p: {'romm_emulator': 'nestopia'},
        get_save_files=lambda: {'saves': [{'path': str(save), 'name': save.name}]})
    m.romm_client = SimpleNamespace(
        authenticated=True, base_url='http://romm.invalid',
        negotiate_sync=lambda dev, inv: (1, ops) if ops is not None else (None, None),
        upload_save=lambda *a, **k: sent.append(a[2]) or upload_result,
        complete_sync_session=lambda *a, **k: None)
    return m.saves_secured([7]), len(sent)


def main():
    up = [{'action': 'upload', 'rom_id': 7, 'slot': 'autosave'}]
    check('real sync: already there', real_sync([{**up[0], 'action': 'no_op'}]), ('ok', 0))
    check('real sync: sent now', real_sync(up), ('ok', 1))
    check('real sync: refused', real_sync(up, 'rejected'), ('unsynced', 1))
    check('real sync: upload fails', real_sync(up, False), ('unsynced', 1))
    check('real sync: not mentioned by the server', real_sync([]), ('unsynced', 0))
    check('real sync: no answer', real_sync(None), ('unknown', 0))

    d = Path(tempfile.mkdtemp())
    save, state, blank = d / 'G.srm', d / 'G.state1', d / 'B.srm'
    save.write_bytes(b'progress' * 20)
    state.write_bytes(b'state' * 40)
    blank.write_bytes(b'\0' * 4096)
    fp = (state.stat().st_size, state.stat().st_mtime)
    row = {'file_name': 'G [2026-01-01 10-00-00-000].state1', 'file_size_bytes': fp[0]}

    m = manager([blank])
    check('no save with data: nothing to ask', (m.saves_secured([7]), m.calls), ('ok', []))
    m = manager([save])
    check('a clean sync covers the save', m.saves_secured([7, 8]), 'ok')
    check('only the game with saves is synced', m.calls, [('sync', 7)])
    check('the lock is free again', m._session_sync_lock.locked(), False)

    for k, v in (('errors', 1), ('conflicts', [{}]), ('rejected', 1),
                 ('channel_held', 1), ('rom_gone', 1)):
        check(f'{k} is not safe', manager([save], {**CLEAN, k: v}).saves_secured([7]), 'unsynced')
    m = manager([save], {**CLEAN, 'session_id': None})
    m.last_uploaded[str(save)] = (save.stat().st_size, save.stat().st_mtime)
    check('marked as synced but the server never answered', m.saves_secured([7]), 'unknown')
    check('sync switched off: nothing is sent', manager([save], enabled=False).saves_secured([7]), 'unknown')
    m = manager([save])

    def boom(**k):
        raise OSError('network')
    m.run_negotiated_save_sync = boom
    check('a failing sync is not safe', m.saves_secured([7]), 'unsynced')
    check('and frees the lock', m._session_sync_lock.locked(), False)

    old = d / 'old'
    old.mkdir()
    (old / 'G.srm').write_bytes(b'other' * 9)
    check('a second, different copy is not on RomM',
          manager([save, old / 'G.srm'], covered=[save]).saves_secured([7]), 'unsynced')
    (old / 'G.srm').write_bytes(save.read_bytes())
    check('an identical copy is', manager([save, old / 'G.srm'], covered=[save]).saves_secured([7]), 'ok')

    m = manager([state], on_server=[row])
    m.last_uploaded[str(state)] = fp
    check('a state already there is not sent again', (m.saves_secured([7]), m.calls),
          ('ok', [('sync', 7)]))
    m = manager([state])
    m.last_uploaded[str(state)] = fp
    check('a state marked synced but not there is sent', (m.saves_secured([7]), m.calls),
          ('ok', [('sync', 7), ('state', 'G.state1')]))
    check('a state that cannot be sent is not safe',
          manager([state], uploads=False).saves_secured([7]), 'unsynced')

    print()
    print(f"{len(FAILURES)} failure(s)" if FAILURES else "all checks passed")
    return 1 if FAILURES else 0


if __name__ == '__main__':
    sys.exit(main())
