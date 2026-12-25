"""A folder game's own archive is unpacked, its updates' archives are not.

Run with `python3 engine/tests/test_folder_game_archives.py`.

A PS3 game kept with its updates is a folder on RomM, and its disc may still
be a .7z in there. It stayed packed: Ludo could not tell which game it was,
installed none of the updates, and Play blamed RPCS3 (Dec 2026).
"""

import io
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from romm_sync_engine import cemu_saves, ps3_games, xenia  # noqa: E402
from romm_sync_engine.sync_core import RomMClient, resolve_wiiu_rom  # noqa: E402
from test_folder_unpack_progress import Body, Details, Session  # noqa: E402

FAILURES = []


def check(name, got, want):
    ok = got == want
    print(f"{'ok  ' if ok else 'FAIL'} {name}: got={got!r} want={want!r}")
    if not ok:
        FAILURES.append(name)


def zipped(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        for name, data in files.items():
            z.writestr(name, data)
    return buf.getvalue()


def download(root, slug, game, file_ids=None):
    """Download a folder with the game, an update in it and a DLC beside it."""
    members = {'Game.zip': game, 'Extra.zip': zipped({'dlc.pkg': b'dlc'}),
               'update/Update.zip': zipped({'update.pkg': b'update'}),
               'Game.m3u': b'Game.zip'}
    rom = {'id': 5, 'name': 'Game', 'fs_name': 'Game', 'fs_extension': '',
           'fs_size_bytes': sum(map(len, members.values())), 'has_multiple_files': True,
           'platform_slug': slug,
           'files': [{'id': 1, 'file_name': 'Game.zip', 'category': 'game'},
                     {'id': 2, 'file_name': 'Extra.zip', 'category': 'dlc'},
                     {'id': 3, 'file_name': 'Update.zip', 'category': 'update'}]}
    c = RomMClient.__new__(RomMClient)
    c.base_url = 'https://romm.example'
    c.ensure_authenticated = lambda: True
    c.session = Session([Details(rom), Body(zipped(members))])
    dest = Path(root) / slug / 'Game'
    ok, why = c.download_rom(5, 'Game', dest)
    return dest, ok, why


def main():
    for slug, resolve in (('ps3', ps3_games.resolve_rom), ('xbox360', xenia.resolve_rom)):
        with tempfile.TemporaryDirectory() as d:
            dest, ok, why = download(d, slug, zipped({'Game.iso': b'disc' * 100}))
            check(f"{slug}: downloaded", (ok, why.startswith('Downloaded') if not ok else ''), (True, ''))
            found = resolve(dest)
            check(f"{slug}: the disc is what starts", found and found.name, 'Game.iso')
            check(f"{slug}: its archive is gone", (dest / 'Game.zip').exists(), False)
            check(f"{slug}: the DLC's archive is left", (dest / 'Extra.zip').is_file(), True)
            check(f"{slug}: the update's archive is left",
                  (dest / 'update' / 'Update.zip').is_file(), True)

    def meta(title):
        return f'<menu><title_id type="hexBinary">{title}</title_id></menu>'.encode()

    # Wii U: the emulator gets a file from the folder the archive went into.
    game, update = '0005000010101D00', '0005000E10101D00'
    layouts = {
        'image': ({'Game.wux': b'disc'}, 'Game/Game.wux', None),
        'title': ({'code/Main.rpx': b'x', 'meta/meta.xml': meta(game)},
                  'Game/code/Main.rpx', game),
        'wrapped': ({'Disc/code/Main.rpx': b'x', 'Disc/meta/meta.xml': meta(game)},
                    'Game/Disc/code/Main.rpx', game),
    }
    for name, (files, launch, title) in layouts.items():
        with tempfile.TemporaryDirectory() as d:
            dest, ok, _ = download(d, 'wiiu', zipped(files))
            # Unpacked updates, one in RomM's folder and one named to sort first.
            for folder in ('update/v32', 'A patch'):
                for member, data in (('code/Main.rpx', b'newer'), ('meta/meta.xml', meta(update))):
                    (dest / folder / member).parent.mkdir(parents=True, exist_ok=True)
                    (dest / folder / member).write_bytes(data)
            root = (dest / launch).parent
            root = root.parent if root.name == 'code' else root
            check(f"wiiu {name}: the game starts, not its update",
                  (ok, resolve_wiiu_rom(dest)), (True, (dest / launch, root)))
            check(f"wiiu {name}: saves find its title", cemu_saves.title_id_from_rom(dest), title)
            check(f"wiiu {name}: the update's archive is left",
                  (dest / 'update' / 'Update.zip').is_file(), True)

    with tempfile.TemporaryDirectory() as d:
        dest, ok, _ = download(d, 'switch', zipped({'Game.iso': b'disc'}))
        check("another platform's archive is left", (ok, (dest / 'Game.zip').is_file()), (True, True))

    with tempfile.TemporaryDirectory() as d:
        dest, ok, why = download(d, 'ps3', b'not a zip')
        check("a broken archive is reported", (ok, 'could not unpack' in str(why)), (False, True))
        check("a broken archive is kept", (dest / 'Game.zip').is_file(), True)

    print()
    print(f"{len(FAILURES)} failure(s)" if FAILURES else "all checks passed")
    return 1 if FAILURES else 0


if __name__ == '__main__':
    sys.exit(main())
