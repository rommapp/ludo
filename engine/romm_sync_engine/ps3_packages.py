"""PS3 updates, DLC and PSN games: what a game's .pkg files are.

A package's header says all of it without a key: which title it is for, whether
it is an update, a DLC or a game, and which version an update goes over. They
come loose or in archives, with the licence (.rap, .edat) some of them need.
ps3_install installs them.
"""
import contextlib
import logging
import os
import re
import shutil
import struct
import tempfile
import zipfile
import zlib
from dataclasses import dataclass, replace
from pathlib import Path

log = logging.getLogger(__name__)

ARCHIVES = ('.zip', '.7z')
LICENCES = ('.rap', '.edat')
SUFFIXES = ('.pkg', *LICENCES, *ARCHIVES)
_RAP_SIZE = 16
# A disc's own folders, and an installed title's. Some games carry packages of
# their own there (Gran Turismo 5's INSDIR/DATA000.PKG), which are not add-ons.
_NOT_ADD_ONS = re.compile(r'PS3_[A-Z0-9]+|USRDIR|INSDIR|TROPDIR|LICDIR', re.I)
_VERSION = re.compile(r'(?<![\d.])(\d\d\.\d\d)(?![\d.])')
_HEADER = 0x10000
# What a damaged archive makes zipfile raise, besides OSError.
DAMAGED = (zipfile.BadZipFile, zlib.error, EOFError, RuntimeError)


class PackageError(Exception):
    """Why a package or an install is refused. ``why`` is a key for the UI."""

    def __init__(self, why, message, **details):
        super().__init__(message)
        self.why, self.details = why, details


@dataclass(frozen=True)
class Package:
    path: Path              # the .pkg, or the archive it is in
    member: str             # its name in that archive, or ''
    content_id: str
    title_id: str
    kind: str               # 'update', 'dlc' or 'game'
    version: str            # what an update makes of the game: '02.17'
    needs: str              # the version an update goes over, or ''
    size: int
    licensed: bool          # does it run only with a licence (.rap, .edat)?
    licence: str = ''       # that file, or its name in the archive

    @property
    def file_name(self):
        return self.path.name if not self.member else self.member.rsplit('/', 1)[-1]


def _bcd_version(raw):
    text = raw[:2].hex()
    return f'{text[:2]}.{text[2:]}' if text.isdigit() and text != '0000' else ''


def parse_header(head, size, path, member=''):
    """The Package whose first bytes are ``head``. Raises PackageError."""
    name = (member or str(path)).rsplit('/', 1)[-1]
    if not size:
        raise PackageError('empty', f'{name} is empty.')
    if len(head) < 0x80 or head[:4] != b'\x7fPKG':
        raise PackageError('invalid', f'{name} is not a PS3 package.')
    _revision, platform, meta_at, meta_count = struct.unpack_from('>HHII', head, 4)
    total, = struct.unpack_from('>Q', head, 0x18)
    if platform != 1:
        raise PackageError('platform', f'{name} is for another console.')
    if size < total:
        raise PackageError('truncated', f'{name} is incomplete.')
    meta = {}
    try:
        for _ in range(meta_count):
            key, length = struct.unpack_from('>II', head, meta_at)
            meta[key] = head[meta_at + 8:meta_at + 8 + length]
            meta_at += 8 + length
        content_id = head[0x30:0x54].split(b'\0')[0].decode('ascii')
    except (struct.error, UnicodeDecodeError):
        content_id = ''
    title_id = content_id[7:16]
    if not re.fullmatch(r'[A-Z]{4}\d{5}', title_id):
        raise PackageError('invalid', f'{name} is not a PS3 package.')
    number = lambda key: int.from_bytes(meta.get(key, b'')[:4], 'big')  # noqa: E731
    patch = bool(number(3) & 0x10)
    return Package(
        path=Path(path), member=member, content_id=content_id, title_id=title_id,
        kind='update' if patch else 'game' if number(2) == 5 else 'dlc',
        version=_bcd_version(meta.get(8, b'')[6:8]) if patch else '',
        needs=_bcd_version(meta.get(11, b'')) if patch else '',
        size=size, licensed=number(1) in (1, 2))


def read_package(path):
    """The Package in the file at ``path``. Raises PackageError or OSError."""
    with Path(path).open('rb') as f:
        return parse_header(f.read(_HEADER), os.fstat(f.fileno()).st_size, path)


def _pair(packages, licences, shared=False):
    """The packages, each with its licence. ``licences``: {name: size}, the
    files beside them. One goes by the package's name or its content id; one
    alone with one package is that package's, unless other games share the
    folder."""
    good = [n for n, size in licences.items()
            if n.lower().endswith('.edat') and size
            or n.lower().endswith('.rap') and size == _RAP_SIZE]
    stem = lambda n: Path(n).stem.lower()       # noqa: E731
    out = []
    for p in packages:
        own = next((n for n in good
                    if stem(n) in (Path(p.file_name).stem.lower(), p.content_id.lower())), '')
        if not own and not shared and len(good) == len(packages) == 1:
            own = good[0]
        out.append(replace(p, licence=own))
    return out


def _folder_of(name):
    return name.rsplit('/', 1)[0] if '/' in name else ''


def _add_on_files(root):
    """Files below ``root`` that can be add-ons, not the game's own."""
    for top, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if not _NOT_ADD_ONS.fullmatch(d))
        for f in sorted(files):
            if Path(f).suffix.lower() in SUFFIXES:
                yield Path(top) / f


@contextlib.contextmanager
def opened(archive, tmp):
    """{name: (size, open)} of an archive's packages and licences. A .7z is
    unpacked under ``tmp`` for the time of it."""
    def wanted(name):
        *folders, file = name.split('/')
        return (file.lower().endswith(('.pkg', *LICENCES))
                and not any(_NOT_ADD_ONS.fullmatch(f) for f in folders))
    if archive.suffix.lower() == '.zip':
        with zipfile.ZipFile(archive) as z:
            yield {i.filename: (i.file_size, lambda i=i: z.open(i)) for i in z.infolist()
                   if not i.is_dir() and wanted(i.filename)}
        return
    from .sync_core import _extract_archive
    out = Path(tempfile.mkdtemp(prefix='unpacked-', dir=tmp))
    try:
        if not _extract_archive(archive, out):
            raise PackageError('archive', f'{archive.name} could not be unpacked.',
                               file_name=archive.name)
        found = {}
        for f in sorted(out.rglob('*')):
            # Links are left out: one could lead outside the folder.
            name = f.relative_to(out).as_posix()
            if f.is_file() and not f.is_symlink() and wanted(name):
                found[name] = (f.stat().st_size, lambda f=f: f.open('rb'))
        yield found
    finally:
        shutil.rmtree(out, ignore_errors=True)


def _read_archive(archive, tmp):
    """(packages, problems) of an archive. Raises PackageError, and OSError or
    one of DAMAGED, when it can't be opened."""
    packages, problems = [], []
    with opened(archive, tmp) as members:
        folders = {}
        for name, (size, _open) in members.items():
            folders.setdefault(_folder_of(name), {})[name] = size
        for names in folders.values():
            found = []
            for name, size in names.items():
                if not name.lower().endswith('.pkg'):
                    continue
                try:
                    with members[name][1]() as f:
                        found.append(parse_header(f.read(_HEADER), size, archive, name))
                except PackageError as e:
                    problems.append({'file_name': name.rsplit('/', 1)[-1], 'why': e.why})
            packages += _pair(found, names)
    return packages, problems


# (archive, mtime, size) -> what _read_archive found: a .7z is unpacked to look.
_archives = {}


def scan(game, title_id, tmp):
    """The packages that came with a game.

    ``game`` is its folder or file, ``title_id`` its disc's, or '' for a game
    that is itself a package. Returns {'title_id', 'game', 'updates' (oldest
    first), 'dlc', 'problems': [{'file_name', 'why'}]}.
    """
    game = Path(game)
    files = list(_add_on_files(game)) if game.is_dir() else [game]
    packages, problems, folders = [], [], {}
    for f in files:
        try:
            if f.suffix.lower() in ARCHIVES:
                key = (str(f), f.stat().st_mtime_ns, f.stat().st_size)
                if key not in _archives:
                    _archives[key] = _read_archive(f, tmp)
                packages += _archives[key][0]
                problems += _archives[key][1]
            elif f.suffix.lower() == '.pkg':
                folders.setdefault(f.parent, []).append(read_package(f))
        except PackageError as e:
            problems.append({'file_name': f.name, 'why': e.why})
        except (OSError, *DAMAGED) as e:
            # Not remembered: a full disk, say, is no fault of the file.
            log.warning("PS3: could not read %s: %s", f, e)
            problems.append({'file_name': f.name, 'why': 'archive' if f.suffix.lower() in ARCHIVES
                             else 'invalid'})
    for folder, found in folders.items():
        beside = {str(p): p.stat().st_size for p in folder.iterdir()
                  if p.suffix.lower() in LICENCES and p.is_file()}
        packages += _pair(found, beside, shared=not game.is_dir())
    itself = None
    if not title_id:
        itself = next((p for p in packages if p.kind == 'game'), None)
        title_id = itself.title_id if itself else ''
    out = {'title_id': title_id, 'game': itself, 'updates': [], 'dlc': [], 'problems': problems}
    seen = {itself.content_id} if itself else set()
    for p in sorted(packages, key=lambda p: (p.version, p.file_name.lower())):
        if p.title_id != title_id:
            problems.append({'file_name': p.file_name, 'why': 'other-game'})
        elif p.kind == 'update':
            if p.version and all(u.version != p.version for u in out['updates']):
                out['updates'].append(p)
        elif p.content_id not in seen:
            seen.add(p.content_id)
            out['dlc'].append(p)        # with a disc, a 'game' package is content for it
    return out


def version_in_name(name):
    """The version a file name gives an update that isn't here yet, or ''."""
    # As Sony names them: UP4433-BLUS31426_00-MINECRAFTPS30363-A0184-V0100-PE.pkg
    sony = re.search(r'-A(\d\d)(\d\d)-V\d{4}(?!\d)', Path(str(name)).name, re.IGNORECASE)
    if sony:
        return '.'.join(sony.groups())
    found = _VERSION.findall(Path(str(name)).stem)
    return found[-1] if found else ''


def chain(updates, version):
    """The updates to install, in order, for the game to be at ``version``.
    Raises PackageError when one in between is not here."""
    if not version:
        return []
    at = {u.version: u for u in updates}
    out, want = [], version
    while want:
        update = at.get(want)
        if update is None:
            raise PackageError('missing', f'Update {want} is needed first.', version=want)
        out.insert(0, update)
        if update.needs >= want:
            raise PackageError('invalid', f'{update.file_name} is not a valid update.')
        want = update.needs
    return out


def has_chain(updates, version):
    try:
        chain(updates, version)
        return True
    except PackageError:
        return False


def newest(updates):
    """The newest version whose whole chain is here, or ''."""
    return next((u.version for u in reversed(updates) if has_chain(updates, u.version)), '')
