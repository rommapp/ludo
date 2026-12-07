"""A state this device just uploaded is not downloaded back over itself.

Run with `python3 engine/tests/test_own_upload.py`.

RomM stamps a state with the time it received it, later than the file's
mtime, so closing a game pulled back the .state.auto Ludo had uploaded a
minute before (and left an identical .backup). The server record the upload
produced (id + updated_at, untouched since) plus an unchanged local file
identify our own upload; size alone would mistake another device's newer
fixed-size state for ours.
"""

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from romm_sync_engine.sync_core import is_own_upload  # noqa: E402

FAILURES = []


def check(name, got, want):
    ok = got == want
    print(f"{'ok  ' if ok else 'FAIL'} {name}: got={got!r} want={want!r}")
    if not ok:
        FAILURES.append(name)


def main():
    f = Path(tempfile.mkdtemp(), 'Mario Power Tennis.state.auto')
    f.write_bytes(b'x' * 1000)
    st = f.stat()
    uploaded = {str(f): (st.st_size, st.st_mtime)}
    rows = {str(f): (42, '2026-12-07T10:00:05+00:00')}
    ours = {'id': 42, 'updated_at': '2026-12-07T10:00:05+00:00', 'file_size_bytes': 1000}
    check("own upload", is_own_upload(uploaded, rows, f, ours), True)
    # Measured on RomM 5.5: the upload reply has microseconds, a GET doesn't.
    check("upload reply microseconds vs GET whole seconds", is_own_upload(
        uploaded, {str(f): (42, '2026-12-07T10:00:05.720260+00:00')}, f, ours), True)
    check("fingerprint saved as JSON list", is_own_upload(
        {str(f): [st.st_size, st.st_mtime]}, rows, f, ours), True)
    # Fixed-size states: another device's newer state is often the same size.
    check("other device, same size, same record updated", is_own_upload(
        uploaded, rows, f, dict(ours, updated_at='2026-12-07T11:30:00+00:00')), False)
    check("other device, same size, new record", is_own_upload(
        uploaded, rows, f, dict(ours, id=43)), False)
    check("no upload record (restart, or last sync was a download)",
          is_own_upload(uploaded, {}, f, ours), False)
    check("never synced", is_own_upload({}, rows, f, ours), False)
    check("record without updated_at", is_own_upload(
        uploaded, {str(f): (42, None)}, f, dict(ours, updated_at=None)), False)
    f.write_bytes(b'y' * 1000)
    os.utime(f, (st.st_mtime + 30, st.st_mtime + 30))
    check("changed since upload", is_own_upload(uploaded, rows, f, ours), False)
    check("missing file", is_own_upload(uploaded, rows, f.with_suffix('.x'), ours), False)

    print()
    print(f"{len(FAILURES)} failure(s)" if FAILURES else "all checks passed")
    return 1 if FAILURES else 0


if __name__ == '__main__':
    sys.exit(main())
