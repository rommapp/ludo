"""A save or state newer here than on RomM is never replaced by the older one.

Run with `python3 engine/tests/test_newer_local_save.py`.

After a game closes, Ludo looks for a newer copy on RomM. A local file had to
be a full minute newer to be kept, so a save written on exit was overwritten
by the copy uploaded mid-game seconds earlier.
"""

import datetime
import os
import sys
import tempfile
import time
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from romm_sync_engine import sync_core  # noqa: E402

FAILURES = []
LOCAL, SERVER = b'written on exit', b'uploaded mid-game'


def check(name, got, want):
    ok = got == want
    print(f"{'ok  ' if ok else 'FAIL'} {name}: got={got!r} want={want!r}")
    if not ok:
        FAILURES.append(name)


def after_close(kind, newer_by):
    """What the local file holds once the check ran, the local file being
    `newer_by` seconds newer than RomM's."""
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp, kind)
        folder.mkdir()
        name = 'Game.srm' if kind == 'saves' else 'Game.state'
        local = folder / name
        local.write_bytes(LOCAL)
        now = int(time.time())
        os.utime(local, (now, now))
        stamp = datetime.datetime.fromtimestamp(now - newer_by, datetime.timezone.utc)
        row = {'id': 5, 'file_name': name, 'emulator': 'snes9x',
               'updated_at': stamp.isoformat()}

        def fetch(*args, **kwargs):
            target = next(a for a in args if isinstance(a, Path))
            target.write_bytes(SERVER)
            return True

        m = sync_core.AutoSyncManager.__new__(sync_core.AutoSyncManager)
        errors = []
        m.log = lambda text: errors.append(text) if 'Error' in text else None
        m.parent_window = None
        m.download_enabled = True
        m.settings = mock.Mock(get=lambda section, key, default='': default)
        m.upload_debounce, m.last_uploaded = {}, {}
        m._save_upload_fingerprints = lambda: None
        m._content_dir_for_game = lambda game: None
        m._core_for_game = lambda game: None
        m._local_save_name = lambda *args: None
        m._download_dir = lambda *args: folder
        m.retroarch = mock.Mock(save_dirs={kind: folder})
        m.retroarch.convert_to_retroarch_filename = lambda name, *a, **k: name
        details = {'user_saves': [], 'user_states': [], f'user_{kind}': [row]}
        m.romm_client = mock.Mock(base_url='http://romm', server_features={}, uploaded_rows={},
                                  download_save=fetch, download_save_by_id=fetch)
        m.romm_client.session.get.return_value = mock.Mock(
            status_code=200, json=lambda: details)
        m.download_saves_for_specific_game(
            {'rom_id': 1, 'name': 'Game', 'platform_slug': 'snes', 'file_name': 'Game.sfc'})
        return errors or local.read_bytes()


def main():
    for kind in ('saves', 'states'):
        for newer_by, want in ((3600, LOCAL), (50, LOCAL), (11, LOCAL), (5, LOCAL),
                               (-5, LOCAL), (-50, SERVER), (-3600, SERVER)):
            check(f"{kind}: local {newer_by:+d}s", after_close(kind, newer_by), want)

    print()
    print(f"{len(FAILURES)} failure(s)" if FAILURES else "all checks passed")
    return 1 if FAILURES else 0


if __name__ == '__main__':
    sys.exit(main())
