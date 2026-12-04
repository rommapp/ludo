"""A ROM download reads its stream in chunks big enough to leave the GIL alone.
`python3 engine/tests/test_download_chunk.py`.

Every chunk is a turn of Python on the download thread. With 8 KiB chunks a
20 MB/s Switch download on an ARM handheld (plugin Python under FEX) was 2,500 turns a
second, and the plugin's event loop starved: get_download_progress answers came
minutes late, the bar froze and Stop never got through. A second of that
transfer must stay well under a hundred turns, and Stop must still land within
one chunk.
"""

import io
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from romm_sync_engine.sync_core import DownloadCancelledException, RomMClient  # noqa: E402

FAILURES = []
SECOND = 20 * 1024 * 1024          # one second of the transfer that froze the UI


def check(name, got, want):
    ok = got == want
    if not ok:
        FAILURES.append(name)
    print(f"{'ok  ' if ok else 'FAIL'} {name}: got={got!r} want={want!r}")


class FakeResponse:
    headers = {}

    def iter_content(self, chunk_size=None):
        for i in range(0, SECOND, chunk_size):
            yield b'\0' * min(chunk_size, SECOND - i)

    def close(self):
        pass


def main():
    c = RomMClient.__new__(RomMClient)
    turns = []
    written = c._stream_download(FakeResponse(), io.BytesIO(), 'u', None, SECOND,
                                 on_chunk=turns.append, rom_name='Ace Attorney')
    check('the whole second arrives', written, SECOND)
    check('in under a hundred turns', len(turns) < 100, True)

    seen = []
    try:
        c._stream_download(FakeResponse(), io.BytesIO(), 'u', None, SECOND,
                           on_chunk=seen.append,
                           cancellation_checker=lambda: len(seen) >= 1,
                           rom_name='Ace Attorney')
        check('Stop raises', 'finished', 'cancelled')
    except DownloadCancelledException:
        check('Stop lands on the next chunk', len(seen), 1)

    print()
    print(f"{len(FAILURES)} failure(s)" if FAILURES else "all checks passed")
    return 1 if FAILURES else 0


if __name__ == '__main__':
    sys.exit(main())
