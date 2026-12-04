"""Nothing is pulled while a game runs; the pull happens when it closes.

Run with `python3 engine/tests/test_no_pull_during_play.py`.

RetroArch loading a game used to trigger a download of its saves and states
right away, under a core that had already read its save, and it replaced a
Mario Power Tennis quick save mid-session on an ARM handheld (2026-10-21). Now the
detection only notes the game, and the close session sync pulls it after
negotiating; uploads are untouched.
"""

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

os.environ['HOME'] = tempfile.mkdtemp()

from romm_sync_engine.sync_core import AutoSyncManager  # noqa: E402

FAILURES = []


def check(name, got, want):
    ok = got == want
    print(f"{'ok  ' if ok else 'FAIL'} {name}: got={got!r} want={want!r}")
    if not ok:
        FAILURES.append(name)


def main():
    mgr = AutoSyncManager.__new__(AutoSyncManager)
    mgr.log = lambda msg: None
    pulled = []
    mgr.sync_saves_for_rom_file = lambda content: pulled.append(content)

    game = '/roms/gc/Mario Power Tennis.rvz'
    mgr._defer_content_sync(game)
    mgr._defer_content_sync(game)
    check("nothing pulled during play", pulled, [])

    mgr._run_deferred_content_syncs()
    check("pulled once at close", pulled, [game])
    mgr._run_deferred_content_syncs()
    check("not pulled again", pulled, [game])

    print()
    print(f"{len(FAILURES)} failure(s)" if FAILURES else "all checks passed")
    return 1 if FAILURES else 0


if __name__ == '__main__':
    sys.exit(main())
