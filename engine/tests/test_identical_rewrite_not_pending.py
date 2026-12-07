"""A save rewritten with identical content is not announced as uploading.

Run with `python3 engine/tests/test_identical_rewrite_not_pending.py`.

Dolphin rewrites every GCI of its card when a game boots and closes; only the
mtime moves. Ludo showed "Uploading save" for each, then negotiated "0 up".
A small save is now compared by content to what was last synced.
"""

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from romm_sync_engine.sync_core import AutoSyncManager  # noqa: E402

FAILURES = []


def check(name, got, want):
    ok = got == want
    print(f"{'ok  ' if ok else 'FAIL'} {name}: got={got!r} want={want!r}")
    if not ok:
        FAILURES.append(name)


def main():
    mgr = AutoSyncManager.__new__(AutoSyncManager)
    mgr.last_uploaded = {}
    gci = Path(tempfile.mkdtemp(), '01-GOME-T040906.gci')
    gci.write_bytes(b'card data' * 100)
    mgr._record_synced(gci)
    check("synced file not pending", mgr._activity_pending(gci), False)

    st = gci.stat()
    os.utime(gci, (st.st_mtime + 60, st.st_mtime + 60))
    check("identical rewrite not pending", mgr._activity_pending(gci), False)
    check("fingerprint refreshed", mgr.last_uploaded[str(gci)][1], gci.stat().st_mtime)

    gci.write_bytes(b'new save!' * 100)
    os.utime(gci, (st.st_mtime + 120, st.st_mtime + 120))
    check("changed content is pending", mgr._activity_pending(gci), True)

    print()
    print(f"{len(FAILURES)} failure(s)" if FAILURES else "all checks passed")
    return 1 if FAILURES else 0


if __name__ == '__main__':
    sys.exit(main())
