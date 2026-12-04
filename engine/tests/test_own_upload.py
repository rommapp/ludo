"""A state this device just uploaded is not downloaded back over itself.

Run with `python3 engine/tests/test_own_upload.py`.

RomM stamps a state with the time it received it, later than the file's
mtime, so closing a game pulled back the .state.auto Ludo had uploaded a
minute before (and left an identical .backup). The upload fingerprint of an
unchanged file plus the server copy's size identify our own upload.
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
    check("own upload", is_own_upload(uploaded, f, {'file_size_bytes': 1000}), True)
    check("fingerprint saved as JSON list", is_own_upload(
        {str(f): [st.st_size, st.st_mtime]}, f, {'file_size_bytes': 1000}), True)
    check("other device, other size", is_own_upload(uploaded, f, {'file_size_bytes': 1200}), False)
    check("never uploaded", is_own_upload({}, f, {'file_size_bytes': 1000}), False)
    f.write_bytes(b'y' * 1000)
    os.utime(f, (st.st_mtime + 30, st.st_mtime + 30))
    check("changed since upload", is_own_upload(uploaded, f, {'file_size_bytes': 1000}), False)
    check("missing file", is_own_upload(uploaded, f.with_suffix('.x'), {'file_size_bytes': 1000}), False)

    print()
    print(f"{len(FAILURES)} failure(s)" if FAILURES else "all checks passed")
    return 1 if FAILURES else 0


if __name__ == '__main__':
    sys.exit(main())
