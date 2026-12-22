"""Xbox saves signed by one console open on another.

Run with `python3 engine/tests/test_xbox_sign.py`.

Games sign saves with a key each emulator install makes up, and call one signed
by another console damaged. Asserted here:

  * a console's EEPROM gives its key, and one Ludo makes holds the shared key;
  * the title key's part comes out of the disc and out of a bare XBE;
  * signatures are found where games put them, and .sig files come last;
  * an unsigned file, or an unknown console's, is not touched;
  * a save goes xemu -> server -> another xemu, and hakuX-lr -> server -> xemu,
    signed for each, and reads back as the server's own bytes;
  * a drive whose keys can't be read still gets the save as it is.
"""
import io
import os
import struct
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from romm_sync_engine import sigil_saves  # noqa: E402
from romm_sync_engine import sync_core  # noqa: E402
from romm_sync_engine import xbox_saves  # noqa: E402
from romm_sync_engine import xbox_sign as sign  # noqa: E402
import test_wii_saves as wii  # noqa: E402
import test_xbox_saves as xbox  # noqa: E402

check, write, FAILURES = wii.check, wii.write, wii.FAILURES
GAME = xbox.GAME
CERT, GAME_KEY = b'certificate key!', b'signature key 16'
DATA = bytes(range(1, 200)) * 9


def eeprom(hd_key):
    """An EEPROM with this hard disk key."""
    shared, sign.SHARED_HD_KEY = sign.SHARED_HD_KEY, hd_key
    try:
        return sign.make_eeprom()
    finally:
        sign.SHARED_HD_KEY = shared


def zipped(files):
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w') as z:
        for name, data in files.items():
            z.writestr(zipfile.ZipInfo(name, (2026, 1, 2, 3, 4, 6)), data)
    return out.getvalue()


def unzipped(data):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return {n: z.read(n) for n in z.namelist()}


def console(hd_key):
    return sign.Console(sign.title_key(CERT, GAME_KEY), hd_key)


A, B = console(b'A' * 16), console(b'B' * 16)


def check_keys(tmp):
    check('the shared key is hakuX\'s', sign.SHARED_HD_KEY.hex(), '30303030303030303031' '0050f2000001')
    check('a made EEPROM holds it', sign.hd_key(sign.make_eeprom()), sign.SHARED_HD_KEY)
    check('another key reads back', sign.hd_key(eeprom(b'K' * 16)), b'K' * 16)
    broken = bytearray(eeprom(b'K' * 16))
    broken[30] ^= 1
    check('a broken one has none', sign.hd_key(bytes(broken)), None)
    check('nor a short one', sign.hd_key(b'x'), None)
    disc = xbox.xbe(tmp / 'default.xbe', GAME)
    with open(disc, 'r+b') as f:
        f.seek(0x200 + 0xC0)
        f.write(GAME_KEY)
    check('the key in an XBE', sign.disc_signature_key(disc, GAME), GAME_KEY)
    check('not for another game', sign.disc_signature_key(disc, xbox.OTHER), None)
    # The same XBE in a disc image: a directory whose root entry points right.
    def entry(name, sector, right=0):
        raw = struct.pack('<HHIIBB', 0, right, sector, 0x1000, 0, len(name)) + name
        return raw.ljust((len(raw) + 3) & ~3, b'\xff')
    first = entry(b'a.bin', 60)
    table = entry(b'a.bin', 60, len(first) // 4) + entry(b'Default.xbe', 50)
    for start in (0, 0x18300000):
        iso = tmp / f'{start}.iso'
        with open(iso, 'wb') as f:
            f.seek(start + 0x10000)
            f.write(b'MICROSOFT*XBOX*MEDIA' + struct.pack('<II', 40, len(table)))
            f.seek(start + 40 * 2048)
            f.write(table)
            f.seek(start + 50 * 2048)
            f.write(disc.read_bytes())
        check(f'and on a disc that starts at {start:#x}',
              sign.disc_signature_key(iso, GAME), GAME_KEY)


def check_places():
    def layouts(c):
        sig = c.sign(DATA, True)
        return {
            'at the end': {'x/s': DATA + sig},
            'at the start': {'x/s': sig + DATA},
            'before padding': {'x/s': DATA + sig + bytes(300)},
            'roamable': {'x/s': DATA + c.sign(DATA, False)},
            'in a file beside it': {'x/s': DATA, 'x/s.sig': b'head' + sig},
        }
    for (place, files), want in zip(layouts(A).items(), layouts(B).values()):
        got = unzipped(sign.resign(zipped(files), [A], B))
        check(f'signature {place}', got == want, True)

    sigs = b'hdr!' + A.sign(DATA, True)
    self_signed = {'x/all.sig': sigs + A.sign(sigs, True), 'x/s': DATA}
    want = b'hdr!' + B.sign(DATA, True)
    check('a signature file is signed after what it holds',
          unzipped(sign.resign(zipped(self_signed), [A], B))['x/all.sig'],
          want + B.sign(want, True))
    for what, files in (('an unsigned file', {'x/s': DATA}),
                        ('an unknown console\'s', {'x/s': DATA + console(b'?' * 16).sign(DATA, True)}),
                        ('an empty file', {'x/s': b''}),
                        ('one already right', {'x/s': DATA + B.sign(DATA, True)})):
        raw = zipped(files)
        check(f'{what} is left alone', sign.resign(raw, [A], B) is raw, True)


def check_sync(tmp):
    sync_core.cache_dir = lambda: tmp / 'cache'
    xbox_saves._XEMU_TOMLS = ()
    xbox_saves.is_running = lambda: False
    sign.certificate_key = lambda mcpx, flash: CERT if mcpx and flash else None
    disc = xbox.xbe(tmp / 'roms' / 'xbox' / 'default.xbe', GAME)
    with open(disc, 'r+b') as f:
        f.seek(0x200 + 0xC0)
        f.write(GAME_KEY)

    def xemu(name, hd_key=None, bios=True):
        system = tmp / name / 'system'
        xbox.drive(xbox_saves.core_hdd(system))
        if bios:
            write(system / 'mcpx_1.0.bin', b'm')
            write(system / 'Complex_4627.bin', b'c')
        if hd_key:
            write(system / 'xemu' / 'xbox_eeprom.bin', eeprom(hd_key))
        return xbox.manager(tmp / name, system, disc), xbox_saves.core_hdd(system)

    def on_drive(image):
        return xbox.files(image, GAME).get('AB/save')

    def signed(c):
        return DATA + c.sign(DATA, True)

    first, image = xemu('first', b'A' * 16)
    xbox.put(image, GAME, xbox.unit(GAME, {'AB/save': signed(A)}))
    row = first._folder_inventory_entries()[0]
    server = tmp / 'server.zip'
    server.write_bytes(Path(row['_path']).read_bytes())
    check('the server gets the shared signature',
          unzipped(server.read_bytes())[f'{GAME}/AB/save'], signed(sign.SHARED))
    check('the drive it came from is not changed', on_drive(image), signed(A))

    second, image = xemu('second', b'B' * 16)
    check('downloaded elsewhere', wii.run_download(second, 7, server).get('downloaded'), 1)
    check('signed for that console', on_drive(image), signed(B))
    check('and it is the server\'s save, not a change',
          second._folder_inventory_entries()[0]['content_hash'], row['content_hash'])

    new, image = xemu('new')
    wii.run_download(new, 7, server)
    made = image.parent / 'xbox_eeprom.bin'
    check('an xemu that never ran is given a console',
          sign.hd_key(made.read_bytes()) if made.exists() else None, sign.SHARED_HD_KEY)
    check('and a save signed for it', on_drive(image), signed(console(sign.SHARED_HD_KEY)))

    bare, image = xemu('bare', bios=False)
    check('without the BIOS files it is still restored',
          wii.run_download(bare, 7, server).get('downloaded'), 1)
    check('as it is', on_drive(image), signed(sign.SHARED))
    check('and no console is made', (image.parent / 'xbox_eeprom.bin').exists(), False)

    haku = xbox.manager(tmp / 'haku', tmp / 'none', disc, {'hakux-lr': '/c/h.so'})
    haku.retroarch.mode = 'content'
    hdd = haku._xbox_folder_drive(7)
    own = sign.Console(bytes(16), b'H' * 16)
    write(hdd / 'eeprom.bin', eeprom(b'H' * 16))
    wii.run_download(haku, 7, server)
    save = hdd / 'Partition1' / 'UDATA' / GAME / 'AB' / 'save'
    check('hakuX-lr with a key of its own', save.read_bytes(), signed(own))
    check('goes up as the same save',
          haku._folder_inventory_entries()[0]['content_hash'], row['content_hash'])


def main():
    with tempfile.TemporaryDirectory() as td:
        check_keys(Path(td))
    check_places()
    if sigil_saves.available():
        with tempfile.TemporaryDirectory() as td:
            check_sync(Path(td))
    else:
        print("SKIP: sigil library not loaded")
    print()
    if FAILURES:
        print(f"{len(FAILURES)} FAILED: {', '.join(FAILURES)}")
        return 1
    print("all Xbox signature checks passed")
    return 0


if __name__ == '__main__':
    sys.exit(main())
