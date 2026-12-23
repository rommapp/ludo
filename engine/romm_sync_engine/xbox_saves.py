"""Original Xbox saves: the hard-disk image xemu keeps, and where it is.

Every game's saves sit on one drive image, so a game's save is the part of it
Sigil reads and writes (layout ``xemu``): a zip of ``UDATA/<title id>/`` and
``TDATA/<title id>/``. On the server a save is ``<title id>/``, the UDATA
folder alone: Argosy uploads that and refuses any other root. This module
converts between the two, and holds what Sigil leaves to its caller: which
image an emulator uses, a first image for a device that has never run the
core, and whether a unit holds a save at all rather than the icons a game
files the first time it starts.

The hakuX-lr core has no image: its drive is a folder in RetroArch's save
folder, with each partition's files as they are. Those are read and written
here directly, as the same unit.
"""
import io
import mmap
import os
import re
import shutil
import struct
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from . import xbox_sign

EMULATOR = 'xemu'
LAYOUT = 'xemu'

# The hakuX-lr core: its library name, the name RetroArch files its settings
# and per-core saves under, and its drive's folder below the save folder.
HAKUX_CORE = 'hakux-lr'
HAKUX_NAME = 'hakuX-lr'
HAKUX_HDD = 'hdd'
# The console's E:, where games save.
_SAVE_PARTITION = 'Partition1'

# Where the libretro core keeps its drive, below RetroArch's system directory.
CORE_HDD = ('xemu', 'xbox_hdd.qcow2')

# Standalone xemu's settings, in the flatpaks that run it. RetroDECK starts
# Xbox games with its own xemu unless another emulator is picked.
_XEMU_TOMLS = (
    ('.var', 'app', 'net.retrodeck.retrodeck', 'config', 'xemu', 'xemu.toml'),
    ('.var', 'app', 'net.retrodeck.retrodeck', 'data', 'xemu', 'xemu', 'xemu.toml'),
    ('.var', 'app', 'net.retrodeck.retrodeck', 'data', 'xemu', 'xemu.toml'),
    ('.var', 'app', 'app.xemu.xemu', 'data', 'xemu', 'xemu', 'xemu.toml'),
)

_PATH_RE = re.compile(r'''^\s*(\w+_path)\s*=\s*(?:'([^']*)'|"([^"]*)")''', re.M)

# The console's identity: beside the core's drive, and in hakuX-lr's.
CORE_EEPROM = 'xbox_eeprom.bin'
HAKUX_EEPROM = 'eeprom.bin'

# Files the console writes into UDATA/<id>/ on a game's first start, before
# the player has saved anything.
_TITLE_FILES = frozenset(['titlemeta.xbx', 'titleimage.xbx', 'saveimage.xbx'])


def core_hdd(system_dir):
    """The drive image the libretro core opens (it may not exist yet).

    Its own folder first, then one the user put beside the BIOS files, which is
    where RetroDECK's standalone xemu keeps the drive. Making one in its own
    folder when only the other exists would hide every save on that one.
    """
    own = Path(system_dir).joinpath(*CORE_HDD)
    beside = Path(system_dir) / CORE_HDD[-1]
    return beside if beside.is_file() and not own.is_file() else own


def _standalone_settings(home=None):
    """The paths in each standalone xemu's settings: one dict per file."""
    home = Path(home) if home else Path.home()
    for parts in _XEMU_TOMLS:
        try:
            text = home.joinpath(*parts).read_text(encoding='utf-8', errors='replace')
        except OSError:
            continue
        yield {k: a or b for k, a, b in _PATH_RE.findall(text) if a or b}


def standalone_hdds(home=None):
    """The drive images standalone xemu is set to use, those that exist."""
    out = []
    for paths in _standalone_settings(home):
        value = paths.get('hdd_path')
        if value and Path(value).is_file() and Path(value) not in out:
            out.append(Path(value))
    return out


def _hakux_console(hdd):
    """hakuX-lr's console. Without an EEPROM yet it makes one with the shared
    key, since a drive with saves on it is not a new one."""
    try:
        rom = (Path(hdd) / HAKUX_EEPROM).read_bytes()
    except OSError:
        return xbox_sign.SHARED
    key = xbox_sign.hd_key(rom) or (rom[0x36:0x46] if len(rom) == 256 else None)
    return xbox_sign.Console(xbox_sign.SHARED.title_key, key) if key else None


def _xemu_machines(image, system_dir, home=None):
    """(EEPROM, boot ROM, flash) paths of every xemu that uses this drive, the
    one a game starts in first: RetroDECK's standalone shares the core's."""
    out = []
    for paths in _standalone_settings(home):
        try:
            same = os.path.samefile(paths.get('hdd_path', ''), image)
        except OSError:
            continue
        trio = tuple(paths.get(k) for k in ('eeprom_path', 'bootrom_path', 'flashrom_path'))
        if same and all(trio) and trio not in out:
            out.append(trio)
    if system_dir and core_hdd(system_dir) == Path(image):
        system = Path(system_dir)
        # Like the drive: its own folder first, then beside the BIOS files.
        own, beside = system / CORE_HDD[0] / CORE_EEPROM, system / CORE_EEPROM
        flash = next((system / n for n in ('Complex_4627.bin', 'Complex_4627v1.03.bin')
                      if (system / n).is_file()), system / 'Complex_4627.bin')
        out.append((beside if beside.is_file() and not own.is_file() else own,
                    system / 'mcpx_1.0.bin', flash))
    return [tuple(Path(p) for p in trio) for trio in out]


_cert_keys = {}


def _certificate_key(boot, flash):
    try:
        mark = (str(boot), str(flash), boot.stat().st_mtime_ns, flash.stat().st_mtime_ns)
        if mark not in _cert_keys:
            _cert_keys[mark] = xbox_sign.certificate_key(boot.read_bytes(), flash.read_bytes())
        return _cert_keys[mark]
    except OSError:
        return None


def consoles(drive, system_dir, disc, title_id, home=None, create=False):
    """The consoles that sign this game's saves on ``drive``, the one that
    reads them first; none when its keys can't be read.

    ``create``: give an xemu that has never run its EEPROM now.
    """
    if Path(drive).is_dir():
        found = _hakux_console(drive)
        return [found] if found else []
    game_key = xbox_sign.disc_signature_key(disc, title_id)
    out = []
    for eeprom, boot, flash in _xemu_machines(drive, system_dir, home) if game_key else ():
        cert = _certificate_key(boot, flash)
        try:
            if create and cert and not out and not eeprom.exists():
                eeprom.parent.mkdir(parents=True, exist_ok=True)
                tmp = eeprom.with_name(eeprom.name + '.part')
                tmp.write_bytes(xbox_sign.make_eeprom())
                os.replace(tmp, eeprom)
            hd = xbox_sign.hd_key(eeprom.read_bytes())
        except OSError:
            continue
        if cert and hd:
            out.append(xbox_sign.Console(xbox_sign.title_key(cert, game_key), hd))
    return out


def has_save(unit):
    """Does this unit (Sigil's zip, as bytes) hold a save, not just title icons?"""
    with zipfile.ZipFile(io.BytesIO(unit)) as z:
        return holds_save(i.filename for i in z.infolist() if not i.is_dir())


def holds_save(names):
    """has_save, from the names of a unit's files."""
    for name in names:
        parts = name.lower().split('/')
        if parts[0] == 'udata' and not (len(parts) == 3 and parts[2] in _TITLE_FILES):
            return True
    return False


def _rezip(unit, rename):
    """``unit`` with each file under ``rename(name)``; None leaves it out."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(unit)) as src, zipfile.ZipFile(out, 'w') as dst:
        for info in src.infolist():
            name = None if info.is_dir() else rename(info.filename)
            if name:
                new = zipfile.ZipInfo(name, info.date_time)
                new.compress_type = zipfile.ZIP_DEFLATED
                new.external_attr = info.external_attr
                dst.writestr(new, src.read(info))
    return out.getvalue()


def to_server(unit):
    """Sigil's unit as the server's: ``<title id>/``, without TDATA."""
    return _rezip(unit, lambda n: n[6:] if n.lower().startswith('udata/') else None)


def from_server(data, title_id):
    """A server save as Sigil's unit. One already rooted at UDATA/ is kept.

    Raises ValueError when it holds nothing of ``title_id``: Sigil only refuses
    a zip with no file of the game at all, and the TDATA added to this one
    would pass for one while the game's save was cleared.
    """
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = [n.lower() for n in z.namelist()]
    if not {n.split('/', 1)[0] for n in names} & {'udata', 'tdata'}:
        data = _rezip(data, lambda n: f'UDATA/{n}')
        names = [f'udata/{n}' for n in names]
    if not any(n.startswith(f'udata/{title_id.lower()}/') and not n.endswith('/')
               for n in names):
        raise ValueError(f'the save on the server is not for game {title_id}')
    return data


def keep_title_data(unit, here):
    """``unit`` with the TDATA files of ``here``, this drive's own unit, unless
    it brings some itself."""
    with zipfile.ZipFile(io.BytesIO(unit)) as z:
        if any(n.lower().startswith('tdata/') for n in z.namelist()):
            return unit
    out = io.BytesIO(unit)
    with zipfile.ZipFile(io.BytesIO(here)) as src, zipfile.ZipFile(out, 'a') as dst:
        for info in src.infolist():
            if not info.is_dir() and info.filename.lower().startswith('tdata/'):
                dst.writestr(info, src.read(info))
    return out.getvalue()


def bundled_hdd(core_path):
    """The empty, formatted drive the core carries, as bytes, or None.

    The core writes this same image when it starts without one. A save that
    arrives before the first start needs a drive to go on, and only the core
    has one. Found by its qcow2 header; its length is what its own reference
    counts cover.
    """
    try:
        with open(core_path, 'rb') as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as m:
            at = m.find(b'QFI\xfb\0\0\0\x03')
            while at >= 0:
                size = _qcow2_length(m, at)
                if size:
                    return m[at:at + size]
                at = m.find(b'QFI\xfb\0\0\0\x03', at + 4)
    except (OSError, ValueError):
        pass
    return None


def _qcow2_length(m, at):
    """Bytes of the qcow2 v3 image starting at ``at``, or 0 if it isn't one."""
    end = len(m)
    if at + 104 > end:
        return 0
    cluster_bits = struct.unpack_from('>I', m, at + 20)[0]
    table, table_clusters = struct.unpack_from('>QI', m, at + 48)
    order = struct.unpack_from('>I', m, at + 96)[0]
    if not 9 <= cluster_bits <= 21 or order != 4 or not 0 < table_clusters <= 1024:
        return 0
    cluster = 1 << cluster_bits
    if table % cluster or at + table + table_clusters * cluster > end:
        return 0
    per_block = cluster // 2
    last = 0
    for i in range(table_clusters * cluster // 8):
        block = struct.unpack_from('>Q', m, at + table + i * 8)[0] & ~0x1ff
        if not block:
            continue
        if block % cluster or at + block + cluster > end:
            return 0
        counts = struct.unpack_from(f'>{per_block}H', m, at + block)
        used = max((n for n, c in enumerate(counts) if c), default=-1)
        if used >= 0:
            last = max(last, i * per_block + used + 1)
    size = last * cluster
    # The last cluster may be cut short in the file qemu wrote.
    return size if size and at + size <= end else 0


def create_core_hdd(image, core_path):
    """Write the core's own empty drive at ``image``. False when it has none."""
    data = bundled_hdd(core_path)
    if not data:
        return False
    image = Path(image)
    image.parent.mkdir(parents=True, exist_ok=True)
    tmp = image.with_name(image.name + '.part')
    tmp.write_bytes(data)
    os.replace(tmp, image)
    return True


def saved_at(unit, image):
    """When a unit's newest file was written, as a timestamp.

    Sigil gives each member the time the console stamped on it. The console's
    clock can be wrong, but never by writing to the image after its last
    change, so that bounds it.
    """
    changed = Path(image).stat().st_mtime
    with zipfile.ZipFile(io.BytesIO(unit)) as z:
        times = [i.date_time for i in z.infolist() if not i.is_dir()]
    try:
        stamped = datetime(*max(times), tzinfo=timezone.utc).timestamp()
    except ValueError:
        return float(changed)
    return float(min(stamped, changed))


def is_folder_drive(path):
    """Is this folder a drive hakuX-lr keeps?"""
    path = Path(path)
    return path.name == HAKUX_HDD and (path / _SAVE_PARTITION).is_dir()


def _child(folder, name):
    """``folder``'s entry called ``name`` in any case, as the console sees it."""
    exact = Path(folder) / name
    if exact.exists():
        return exact
    try:
        return next((p for p in sorted(Path(folder).iterdir())
                     if p.name.lower() == name.lower()), exact)
    except OSError:
        return exact


def _title_folder(hdd, title_id):
    # The Xbox names these with lower-case hex digits.
    udata = _child(Path(hdd) / _SAVE_PARTITION, 'UDATA')
    return _child(udata, title_id.lower())


def collect_folder(hdd, title_id):
    """A game's UDATA on a folder drive, as Sigil's unit, or None.

    TDATA stays out: it never goes to the server, and downloaded content is
    large.
    """
    root = _title_folder(hdd, title_id)
    files = sorted(p for p in root.rglob('*') if p.is_file()) if root.is_dir() else []
    if not files:
        return None
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w') as z:
        for f in files:
            when = datetime.fromtimestamp(f.stat().st_mtime, timezone.utc)
            stamp = max(when.timetuple()[:6], (1980, 1, 1, 0, 0, 0))
            info = zipfile.ZipInfo(
                f'UDATA/{title_id.lower()}/{f.relative_to(root).as_posix()}', stamp)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            z.writestr(info, f.read_bytes())
    return out.getvalue()


def folder_saved_at(unit):
    """When a folder drive's save was written, as a timestamp. The icons don't
    count: a first start writes those."""
    with zipfile.ZipFile(io.BytesIO(unit)) as z:
        times = [i.date_time for i in z.infolist()
                 if i.filename.lower().split('/')[-1] not in _TITLE_FILES]
    return datetime(*max(times), tzinfo=timezone.utc).timestamp()


def restore_folder(unit, hdd, title_id):
    """Replace a game's UDATA on a folder drive with the unit's.

    Written beside it first and swapped in, so a failure leaves the old save.
    """
    prefix = f'udata/{title_id.lower()}/'
    target = _title_folder(hdd, title_id)
    new, old = Path(hdd) / '.ludo-new', Path(hdd) / '.ludo-old'
    for leftover in (new, old):
        shutil.rmtree(leftover, ignore_errors=True)
    try:
        new.mkdir(parents=True)
        with zipfile.ZipFile(io.BytesIO(unit)) as z:
            for info in z.infolist():
                if info.is_dir() or not info.filename.lower().startswith(prefix):
                    continue
                parts = info.filename[len(prefix):].split('/')
                if any(p in ('', '.', '..') for p in parts):
                    raise ValueError(f'unsafe name in the save: {info.filename}')
                dest = new.joinpath(*parts)
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(z.read(info))
                when = datetime(*info.date_time, tzinfo=timezone.utc).timestamp()
                os.utime(dest, (when, when))
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            os.replace(target, old)
        try:
            os.replace(new, target)
        except OSError:
            if old.exists():
                os.replace(old, target)
            raise
    finally:
        shutil.rmtree(new, ignore_errors=True)
    shutil.rmtree(old, ignore_errors=True)


def is_running():
    """Is a standalone xemu running?"""
    try:
        import psutil
    except ImportError:
        return False
    for proc in psutil.process_iter(['name', 'cmdline']):
        try:
            cmd = proc.info['cmdline'] or []
            exe = Path(cmd[0]).name.lower() if cmd else ''
            if exe == 'xemu' or (proc.info['name'] or '').lower() == 'xemu':
                return True
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue
    return False
