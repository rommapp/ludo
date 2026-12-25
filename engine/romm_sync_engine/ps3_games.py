"""PlayStation 3 games: what to start, and where RPCS3 keeps their saves.

A PS3 game is a disc image, or a folder: a disc dump (``PS3_DISC.SFB`` beside
``PS3_GAME/``) or an installed title (``PARAM.SFO`` beside ``USRDIR/``). RPCS3
keeps a game's saves as folders named after its title id (or another serial, see
save_id), below the one user it creates, in the libretro core's tree and in standalone RPCS3's alike. Sigil's
``rpcs3`` layout packs them as one zip with those folders at its root, which is
what Argosy uploads.
"""
import hashlib
import io
import os
import re
import struct
import zipfile
from pathlib import Path

from . import proc_watch, retrodeck_rpcs3, rpcs3_common

SLUGS = ('ps3', 'playstation-3', 'playstation3', 'sony-playstation-3')
EMULATOR = 'rpcs3'
LAYOUT = 'rpcs3'
CORE = 'rpcs3'
# RPCS3's only user unless the player adds another in standalone RPCS3.
USER = '00000001'
# The libretro core's tree, below RetroArch's system directory.
CORE_DIR = 'rpcs3'

PKG_MESSAGE = 'PS3 .pkg games are installed by RPCS3, which is not here or is too old'


def is_ps3(slug):
    return str(slug or '').strip().lower() in SLUGS


def _walk(folder):
    """Every file below ``folder``, the shallowest first."""
    found = []
    for root, dirs, files in os.walk(folder):
        dirs.sort()
        depth = len(Path(root).relative_to(folder).parts)
        found.extend((depth, Path(root) / f) for f in sorted(files))
    found.sort(key=lambda x: x[0])
    return [p for _, p in found]


def resolve_rom(rom_path):
    """The file to start for a PS3 game, or None.

    A file is returned as it is. In a folder: the disc image, else the file
    that marks a dump, else a .pkg, so the caller can say why it won't start.
    """
    path = Path(rom_path)
    if not path.is_dir():
        return path
    files = _walk(path)

    def largest_iso(candidates):
        isos = [f for f in candidates if f.suffix.lower() == '.iso']
        return max(isos, key=lambda f: f.stat().st_size, default=None)

    top = largest_iso(f for f in files if f.parent == path)
    if top:
        return top
    for f in files:
        if f.name.upper() == 'PS3_DISC.SFB':
            return f
    for f in files:
        # An update or DLC inside the dump has its own PARAM.SFO, but deeper.
        if f.name.upper() == 'PARAM.SFO' and (f.parent.name.upper() == 'PS3_GAME'
                                              or (f.parent / 'USRDIR').is_dir()):
            return f
    for f in files:
        if f.name.upper() == 'EBOOT.BIN':
            return f
    return (largest_iso(files)
            or next((f for f in files if f.suffix.lower() == '.pkg'), None))


def read_sfo(path):
    """The text values of a PARAM.SFO; {} when it can't be read."""
    try:
        return parse_sfo(Path(path).read_bytes())
    except OSError:
        return {}


def parse_sfo(raw):
    try:
        magic, _version, keys, data, count = struct.unpack_from('<4sIIII', raw)
        if magic != b'\0PSF':
            return {}
        out = {}
        for i in range(count):
            key_at, kind, length, _room, at = struct.unpack_from('<HHIII', raw, 20 + i * 16)
            if kind in (0x0204, 0x0004):
                key = raw[keys + key_at:raw.index(b'\0', keys + key_at)].decode('ascii')
                out[key] = raw[data + at:data + at + length].split(b'\0')[0].decode('utf-8', 'replace')
        return out
    except (ValueError, struct.error):
        return {}


def _sfo_of_image(path):
    """The bytes of PS3_GAME/PARAM.SFO in a disc image (ISO 9660), or b''."""
    try:
        with open(path, 'rb') as f:
            def entry(at, size, name):
                f.seek(at * 2048)
                raw, i = f.read(min(size, 1 << 20)), 0
                while i < len(raw):
                    if not raw[i]:      # the rest of this sector is empty
                        i = (i // 2048 + 1) * 2048
                        continue
                    if raw[i + 33:i + 33 + raw[i + 32]].split(b';')[0] == name:
                        return struct.unpack_from('<I4xI', raw, i + 2)
                    i += raw[i]
                raise ValueError(name)
            f.seek(16 * 2048)
            volume = f.read(2048)
            if volume[1:6] != b'CD001':
                return b''
            at, size = entry(*entry(*struct.unpack_from('<I4xI', volume, 158), b'PS3_GAME'),
                             b'PARAM.SFO')
            f.seek(at * 2048)
            return f.read(min(size, 1 << 20))
    except (OSError, ValueError, IndexError, struct.error):
        return b''


def _plain(title):
    """A title to compare: "Need for Speed(TM) Carbon" is "Need for Speed™ Carbon"."""
    return re.sub(r'\((?:tm|r|c)\)|[\W_]|[™®©]', '', title.casefold())


def titles(root):
    """What the game at ``root`` (see game_root) is called, in each language it has."""
    root = Path(root)
    sfo = (parse_sfo(_sfo_of_image(root)) if root.is_file()
           else read_sfo(root / 'PS3_GAME' / 'PARAM.SFO') or read_sfo(root / 'PARAM.SFO'))
    return {_plain(v) for k, v in sfo.items() if re.fullmatch(r'TITLE(_\d\d)?', k)} - {''}


def save_id(title_id, names, saves):
    """The serial this game's save folders start with, or '' when none is its own.

    It is the title id, but some games use another edition's: the European NFS
    Carbon (BLES00020) saves as SLES54322, its PS2 one. Then the title in the
    save's own PARAM.SFO tells. Not for the serial of another PS3 edition (B... on
    disc, N... from the store): that save is that edition's, here or not.
    ``names``: the game's titles. ``saves``: the PARAM.SFO values of each save
    folder, by its name.
    """
    title_id = title_id.upper()
    if any(folder.upper().startswith(title_id) for folder in saves):
        return title_id
    found = {m.group() for folder, sfo in saves.items()
             if (m := re.match(r'[AC-MO-Z][A-Z]{3}\d{5}', folder.upper()))
             and _plain(sfo.get('TITLE', '')) in names}
    return found.pop() if len(found) == 1 else ''


def game_root(rom_path):
    """What identifies the game: its disc image, or the folder of its dump."""
    target = resolve_rom(rom_path)
    if target is None:
        return None
    name, parent = target.name.upper(), target.parent
    if name == 'PS3_DISC.SFB':
        return parent
    if name == 'EBOOT.BIN' and parent.name.upper() == 'USRDIR':
        parent = parent.parent
    elif name != 'PARAM.SFO':
        return target
    return parent.parent if parent.name.upper() == 'PS3_GAME' else parent


def unreadable_dump(root):
    """Is the program of an unpacked disc no PS3 program? So it is when the
    disc was copied without being decrypted, and no emulator starts it."""
    try:
        with (Path(root) / 'PS3_GAME' / 'USRDIR' / 'EBOOT.BIN').open('rb') as f:
            return f.read(4) not in (b'SCE\0', b'\x7fELF')
    except OSError:
        return False


def core_drive(system_dir):
    """The dev_hdd0 of the libretro core, existing or not."""
    return rpcs3_common.drive(Path(system_dir) / CORE_DIR, 'dev_hdd0')


def save_bases(system_dir, has_core, home=None, standalone=None, in_use=False, links=None):
    """The folders holding a ``dev_hdd0`` here, one per real drive: the core's,
    standalone RPCS3's, then RetroDECK's.

    ``standalone`` is the drive of the standalone RPCS3, if one is installed.
    ``in_use`` puts it first, so a drive it shares with the core counts as its
    own; until then it only counts once RPCS3 has made it. ``links``: see
    base_of.
    """
    bases = []
    if system_dir:
        core = core_drive(system_dir)
        if has_core or core.is_dir():
            bases.append(base_of(core, links))
    if standalone and (in_use or Path(standalone).is_dir()):
        bases.insert(0 if in_use else len(bases), base_of(Path(standalone), links))
    if retrodeck_rpcs3.installed(home):
        data = retrodeck_rpcs3.data_dir(home)
        if data:
            bases.append(data)
    seen = {}
    for base in bases:
        seen.setdefault(os.path.realpath(base / 'dev_hdd0'), base)
    return list(seen.values())


def base_of(drive, links):
    """The folder a ``dev_hdd0`` is in, which is what Sigil asks for.

    vfs.yml may give the drive another name: then a folder of Ludo's own,
    under ``links``, holding a dev_hdd0 that links to it. The drive is made if
    need be, but not the folder it is in: that may be a disk that is away.
    """
    if drive.name == 'dev_hdd0':
        return drive.parent
    base = Path(links) / hashlib.sha1(str(drive).encode()).hexdigest()[:12]
    link = base / 'dev_hdd0'
    if drive.parent.is_dir():
        drive.mkdir(exist_ok=True)
    if not link.is_symlink():
        base.mkdir(parents=True, exist_ok=True)
        link.symlink_to(drive, target_is_directory=True)
    return base


def save_folders(base, serial=''):
    """The save folders under one base whose name starts with ``serial``."""
    savedata = Path(base) / 'dev_hdd0' / 'home' / USER / 'savedata'
    try:
        return sorted(p for p in savedata.iterdir()
                      if p.is_dir() and p.name.upper().startswith(serial.upper()))
    except OSError:
        return []


def saves_under(base):
    """{folder: its PARAM.SFO values} of every save under one base."""
    return {p.name: read_sfo(p / 'PARAM.SFO') for p in save_folders(base)}


def saves_in(unit):
    """The same for the save folders packed in a unit."""
    try:
        with zipfile.ZipFile(io.BytesIO(unit)) as z:
            out = {n.split('/', 1)[0]: {} for n in z.namelist() if '/' in n}
            for folder in out:
                if f'{folder}/PARAM.SFO' in z.namelist():
                    out[folder] = parse_sfo(z.read(f'{folder}/PARAM.SFO'))
            return out
    except (zipfile.BadZipFile, OSError):
        return {}


def is_running():
    """Is a standalone RPCS3 running a game, or showing its window?"""
    try:
        import psutil
    except ImportError:
        return False
    for proc in psutil.process_iter(['pid', 'name', 'cmdline', 'status']):
        try:
            info = proc.info
            if info['status'] not in ('zombie', 'dead') and proc_watch.is_rpcs3(
                    info['name'] or '', info['cmdline'] or [],
                    proc_watch.read_exe(info['pid'])):
                return True
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue
    return False
