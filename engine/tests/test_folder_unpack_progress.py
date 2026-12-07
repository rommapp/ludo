"""A folder ROM's unpacking shows on the bar.

Run with `python3 engine/tests/test_folder_unpack_progress.py`.

A folder ROM arrives as one zip, and the bar reaches 100% when the zip has
landed. Its members are then written out with no word to the UI: Mario Kart 8
Deluxe (a 7.3 GB base .nsp and its 4.9 GB update) spent minutes unpacking onto
an SD card behind a tile that said the download was done, while the game
would not start. The extraction now reports the 'extracting' state the UI
already shows for Wii U archives, by the growth of the destination folder.
"""

import io
import sys
import tempfile
import threading
import time
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from romm_sync_engine import sync_core  # noqa: E402
from romm_sync_engine.sync_core import RomMClient, _unpack_progress  # noqa: E402

FAILURES = []


def check(name, got, want):
    ok = got == want
    print(f"{'ok  ' if ok else 'FAIL'} {name}: got={got!r} want={want!r}")
    if not ok:
        FAILURES.append(name)


FILES = {
    'Mario Kart 8 Deluxe [0100152000022800][v0].nsp': b'base' * 4096,
    'Mario Kart 8 Deluxe [0100152000022800][v1441792].nsp': b'upd!' * 2048,
    'Mario Kart 8 Deluxe.m3u': b'playlist\n',
}


def folder_zip():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        for name, data in FILES.items():
            z.writestr(name, data)
    return buf.getvalue()


class Details:
    status_code = 200

    def __init__(self, rom):
        self.rom = rom

    def json(self):
        return self.rom


class Body:
    status_code = 200

    def __init__(self, data):
        self.data = data
        self.headers = {'content-length': str(len(data)), 'content-type': 'application/zip'}

    def iter_content(self, chunk_size=8192):
        for i in range(0, len(self.data), chunk_size):
            yield self.data[i:i + chunk_size]

    def close(self):
        pass


class Session:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, url, params=None, stream=None, timeout=None, headers=None):
        self.calls.append((url, params))
        return self.responses.pop(0)


def main():
    data = folder_zip()
    rom = {'id': 8385, 'name': 'Mario Kart 8 Deluxe', 'fs_name': 'Mario Kart 8 Deluxe',
           'fs_extension': '', 'fs_size_bytes': sum(len(d) for d in FILES.values()),
           'has_multiple_files': True, 'platform_slug': 'switch',
           'files': [{'id': 1, 'file_name': n, 'category': 'game'} for n in FILES]}
    c = RomMClient.__new__(RomMClient)
    c.base_url = 'https://romm.example'
    c.ensure_authenticated = lambda: True
    c.session = Session([Details(rom), Body(data)])
    c._DOWNLOAD_CHUNK = 1024
    seen = []

    with tempfile.TemporaryDirectory() as d:
        dest = Path(d) / 'switch' / 'Mario Kart 8 Deluxe'
        ok, msg = c.download_rom(8385, 'Mario Kart 8 Deluxe', dest, seen.append)
        check("folder downloaded", ok, True)
        check("whole folder asked for as one zip", c.session.calls[1][1], None)
        for name, want in FILES.items():
            check(f"extracted {name}", (dest / name).read_bytes() == want if (dest / name).exists() else None, True)

    transfer = [p for p in seen if 'progress' in p and not p.get('completed')]
    unpack = [p['extracting'] for p in seen if 'extracting' in p]
    check("the transfer was measured against the folder's size",
          transfer[-1]['total'], rom['fs_size_bytes'])
    check("unpacking reported once the transfer was whole",
          seen.index({'extracting': unpack[0]}) > seen.index(transfer[-1]), True)
    check("unpacking starts at 0 and ends at 100", (unpack[0], unpack[-1]), (0, 100))
    check("unpacking never goes backwards", unpack, sorted(unpack))
    check("the final report comes after unpacking", seen[-1].get('completed'), True)

    # The watcher: a member being written shows as the folder growing.
    pcts = []
    with tempfile.TemporaryDirectory() as d:
        Path(d, 'already-here.bin').write_bytes(b'x' * 1000)
        with _unpack_progress(d, 1000, pcts.append):
            for i in range(4):
                Path(d, f'member{i}.nsp').write_bytes(b'y' * 250)
                time.sleep(0.3)
    check("progress by growth: starts at 0, ends at 100", (pcts[0], pcts[-1]), (0, 100))
    middle = [p for p in pcts if 0 < p < 100]
    check("progress by growth: partial values on the way", len(middle) >= 2, True)
    check("progress by growth: never past 99 before the end", max(pcts[:-1]) <= 99, True)
    check("progress by growth: what the folder already held does not count",
          all(p <= 100 for p in pcts) and middle[0] <= 75, True)
    check("the watcher thread is gone",
          any(t.name == 'unpack-progress' and t.is_alive() for t in threading.enumerate()), False)

    print()
    print(f"{len(FAILURES)} failure(s)" if FAILURES else "all checks passed")
    return 1 if FAILURES else 0


if __name__ == '__main__':
    sys.exit(main())
