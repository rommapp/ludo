"""Xbox 360 games in Xenia Canary: what to start, and its saves.

A game is a disc image, a .zar, an unpacked folder with a default.xex, or a
package as the console stores it ("Games on Demand", Xbox Live Arcade): a file
with no extension, often beside a folder of the same name ending in ``.data``.

Xenia keeps a save as a folder, with what the game calls it in a header file::

    content/<profile>/<title id>/00000001/<save>/...
    content/<profile>/<title id>/Headers/00000001/<save>.header

Argosy uploads the ``00000001`` folder alone, and would unpack anything around
it into the wrong place. So Ludo's zip has that same shape, and carries the
headers in the zip's comment, which other clients ignore.

A header is the 0x148 bytes older builds write, or the console's whole package
header in newer ones. The older builds misread the long form and the newer ones
read both, so what Ludo writes is always the short one.
"""
import os
import re
import shutil
import struct
import time
import zipfile
import zlib
from pathlib import Path

from . import folder_saves, title_ids

SLUGS = ('xbox360', 'xbox-360', 'x360', 'microsoft-xbox-360')
KEY = 'xenia'
EMULATOR = 'xenia'
SAVES = '00000001'
CONFIG = 'xenia-canary.config.toml'

_IMAGES = ('.iso', '.zar')
_MAGICS = (b'CON ', b'LIVE', b'PIRS')
# What a package holds, at 0x344: the ones that start. Not updates and DLC.
_GAME_PACKAGES = (0x4000, 0x5000, 0x7000, 0x80000, 0xD0000)
_XUID = re.compile(r'[0-9A-F]{16}$')
_TITLE = re.compile(r'[0-9A-Fa-f]{8}$')
_SHARED = '0' * 16

_HEADER_SIZE = 0x148
_LONG_HEADER = 0x971A
_COMMENT = b'ludo-xbox360-headers:'


def is_xbox360(slug):
    return str(slug or '').strip().lower() in SLUGS


# ── games ───────────────────────────────────────────────────────────────────

def package_info(path):
    """(content type, title id) of a console package, or None."""
    try:
        with open(path, 'rb') as f:
            head = f.read(0x364)
    except OSError:
        return None
    if len(head) < 0x364 or head[:4] not in _MAGICS:
        return None
    kind, title = struct.unpack('>I', head[0x344:0x348])[0], head[0x360:0x364]
    return kind, title.hex().upper()


def images(folder):
    """The disc images of a folder game, by name: a game can span discs."""
    return sorted((p for p in Path(folder).rglob('*')
                   if p.is_file() and p.suffix.lower() in _IMAGES),
                  key=lambda p: p.name.lower())


def resolve_rom(rom_path):
    """The file to start for an Xbox 360 game, or None."""
    path = Path(rom_path)
    if not path.is_dir():
        return path
    # GOD data parts sit in "<package>.data": hundreds of files, none a game.
    files = []
    for root, dirs, names in os.walk(path):
        dirs[:] = sorted(d for d in dirs if not d.lower().endswith('.data'))
        files.extend(Path(root) / n for n in sorted(names))
    files.sort(key=lambda p: len(p.parts))
    for f in sorted(files, key=lambda p: p.name.lower()):
        if f.suffix.lower() in _IMAGES:
            return f
    programs = [f for f in files if f.suffix.lower() == '.xex']
    for f in programs:
        if f.name.lower() == 'default.xex':
            return f
    if programs:
        return programs[0]
    for f in files:
        info = package_info(f)
        if info and info[0] in _GAME_PACKAGES:
            return f
    return None


def title_id(rom_path):
    """The game's title id, as Xenia names its save folder, or None."""
    target = resolve_rom(rom_path)
    if target is None or not target.is_file():
        return None
    info = package_info(target)
    if info:
        return info[1]
    found = title_ids.identify(target, platform='xbox360')
    return found['title_id'].upper() if found else None


# ── Xenia's folders ─────────────────────────────────────────────────────────

def data_dir(executable):
    """Where Xenia keeps its settings and saves (it may not exist yet)."""
    if executable:
        beside = Path(executable).parent
        if (beside / 'portable.txt').is_file():
            return beside
    base = os.environ.get('XDG_DATA_HOME') or Path.home() / '.local' / 'share'
    return Path(base) / 'Xenia'


def _setting(base, name):
    try:
        text = (Path(base) / CONFIG).read_text(encoding='utf-8', errors='replace')
    except OSError:
        return ''
    found = re.search(rf'^\s*{name}\s*=\s*(["\'])(.*?)\1', text, re.M)
    return found.group(2).strip() if found else ''


def content_dir(base):
    custom = _setting(base, 'content_root')
    return Path(custom) if custom else Path(base) / 'content'


def profiles(base):
    """The profiles that can sign in, the last used first."""
    found = []
    try:
        folders = [d for d in content_dir(base).iterdir()
                   if d.is_dir() and _XUID.match(d.name) and d.name != _SHARED]
    except OSError:
        return []
    for d in folders:
        if (d / 'FFFE07D1' / '00010000' / d.name / 'Account').is_file():
            times = [p.stat().st_mtime for p in d.rglob('*') if p.is_file()]
            found.append((max(times), d.name))
    return [name for _, name in sorted(found, reverse=True)]


def signed_in(base):
    """The profile Xenia signs in when it starts, or '' for none."""
    return _setting(base, 'logged_profile_slot_0_xuid').upper()


def profile(base):
    """The profile games are played with here, or None before one is made."""
    known = profiles(base)
    chosen = signed_in(base)
    return chosen if chosen in known else (known[0] if known else None)


def launch_args(base):
    """Sign the profile in when Xenia wouldn't: it only remembers who was
    after a clean exit, and without a profile a game can't save."""
    chosen = profile(base)
    if not chosen or signed_in(base) == chosen:
        return []
    return [f'--logged_profile_slot_0_xuid={chosen}']


def save_folder(base, title):
    """Where this game's saves are, or None without a profile."""
    who = profile(base)
    return content_dir(base) / who / title / SAVES if who else None


def _headers_of(saves):
    return saves.parent / 'Headers' / SAVES


# ── headers ─────────────────────────────────────────────────────────────────

def _text(raw):
    return raw.decode('utf-16-be', 'replace').split('\0', 1)[0]


def make_header(save, title, display=''):
    """The short header for one save folder."""
    shown = (display or save).encode('utf-16-be')[:254]
    name = save.encode('utf-8')[:42]
    return (struct.pack('>II', 1, int(SAVES, 16)) + shown.ljust(256, b'\0')
            + name.ljust(42, b'\0') + bytes(14) + bytes.fromhex(title)
            + bytes(4))


def short_header(raw, save, title):
    """``raw``, in either form, as the short one; None when it is neither."""
    if len(raw) >= _LONG_HEADER and raw[:4] in _MAGICS:
        return make_header(save, title, _text(raw[0x411:0x511]))
    if len(raw) == _HEADER_SIZE:
        return make_header(save, title, _text(raw[8:0x108]))
    return None


# ── saves ───────────────────────────────────────────────────────────────────

def has_save(saves):
    return bool(saves) and saves.is_dir() and any(
        p.is_file() for p in saves.rglob('*'))


def pack(saves, title, destination):
    """This game's saves as the zip that goes to the server, or None."""
    out = folder_saves.pack_roots([(SAVES, saves)], destination)
    if not out:
        return None
    kept = b''
    for d in sorted(p for p in saves.iterdir() if p.is_dir()):
        try:
            raw = (_headers_of(saves) / f'{d.name}.header').read_bytes()
        except OSError:
            continue
        kept += short_header(raw, d.name, title) or b''
    comment = _COMMENT + zlib.compress(kept, 9)
    if kept and len(comment) <= zipfile.ZIP_MAX_COMMENT:
        with zipfile.ZipFile(out, 'a') as z:
            z.comment = comment
    return out


def _read(zip_path, title):
    """({path below 00000001: bytes}, {save: header}) from a server zip.

    Argosy's shape and Ludo's, Sigil's ("<title id>/00000001/..."), and Xenia's
    content folder zipped whole ("<profile>/<title id>/...").
    """
    files, headers = {}, {}
    with zipfile.ZipFile(zip_path) as z:
        if z.comment.startswith(_COMMENT):
            try:
                kept = zlib.decompress(z.comment[len(_COMMENT):])
            except zlib.error:
                kept = b''
            for i in range(0, len(kept) - _HEADER_SIZE + 1, _HEADER_SIZE):
                raw = kept[i:i + _HEADER_SIZE]
                name = raw[0x108:0x132].rstrip(b'\0').decode('utf-8', 'replace')
                headers[name] = raw
        owner = None
        for info in z.infolist():
            if info.is_dir():
                continue
            parts = info.filename.replace('\\', '/').split('/')
            if any(p in ('', '.', '..') for p in parts):
                raise ValueError(f'{info.filename}: not a path in a save')
            if parts[0] == 'content':
                parts = parts[1:]
            if parts and _XUID.match(parts[0]):
                if parts[0] == _SHARED or len(parts) < 3 or parts[1].upper() != title:
                    continue
                owner = owner or parts[0]
                if parts[0] != owner:
                    continue
                parts = parts[1:]
            if len(parts) > 1 and _TITLE.match(parts[0]) and parts[0] != SAVES:
                if parts[0].upper() != title:
                    raise ValueError(f'the save is for another game ({parts[0]})')
                parts = parts[1:]
            if len(parts) > 1 and parts[0] == SAVES:
                files['/'.join(parts[1:])] = z.read(info)
            elif parts[:2] == ['Headers', SAVES] and len(parts) == 3:
                headers[parts[2].removesuffix('.header')] = z.read(info)
    if not files:
        raise ValueError('no Xbox 360 save in it')
    return files, headers


def restore(zip_path, saves, title, backup_dir=None):
    """Replace this game's saves with the ones in a server zip.

    The new ones are written beside the old and swapped in, so a full disk
    leaves the old save as it was. Returns how many saves there are now.
    """
    files, headers = _read(zip_path, title)
    where = _headers_of(saves)
    part = saves.with_name(SAVES + '.part')
    shutil.rmtree(part, ignore_errors=True)
    try:
        for rel, data in files.items():
            out = part / rel
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(data)
    except OSError:
        shutil.rmtree(part, ignore_errors=True)
        raise
    names = sorted(p.name for p in part.iterdir() if p.is_dir())
    where.mkdir(parents=True, exist_ok=True)
    for name in names:
        header = short_header(headers.get(name, b''), name, title)
        target = where / f'{name}.header'
        # A save from a client that sends no header keeps the one here. A
        # newer Xenia doesn't list a save without any.
        if header or not target.is_file():
            target.write_bytes(header or make_header(name, title))
    if saves.exists():
        if backup_dir:
            kept = Path(backup_dir) / f'{title}-{time.strftime("%Y%m%d-%H%M%S")}'
            shutil.rmtree(kept, ignore_errors=True)
            kept.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(saves), str(kept))
        else:
            shutil.rmtree(saves)
    os.replace(part, saves)
    for old in where.glob('*.header'):
        if old.name.removesuffix('.header') not in names:
            old.unlink()
    return len(names)


def is_running():
    """Is Xenia running?"""
    from . import emulator_saves
    return bool(emulator_saves._pids_named('xenia'))
