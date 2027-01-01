"""Save discovery for standalone emulators that keep their own save trees.

RetroArch is the assumption baked into sync_core's discovery: one save root, a
flat layer of per-core folders, files named after the content and recognised by
extension (RetroArchInterface.get_save_files). Everything in STANDALONE_EMULATORS
sits outside that. The comment there says as much — "no cores, no save dirs, no
config" — which was true while those emulators only had to launch a game.

Eden breaks all three of that assumption's parts at once, and it is worth being
precise about why, because it decides the shape of this module:

  * The save root is Eden's own data directory, not RetroArch's.
  * A save is a DIRECTORY, not a file. Nothing about "one save file per game"
    survives.
  * That directory is named after the game's title ID, not the ROM's filename,
    so discovery hands back an identity the name-matching tiers cannot use —
    see title_ids for the other half.

So this module answers one question, "what saves exist on disk and which game
does each belong to", and leaves every decision about syncing them to the
caller. It writes nothing inside an emulator's directories.
"""

import hashlib
import json
import logging
import os
import re
import shutil
import signal
import time
import zipfile
from pathlib import Path

from . import folder_saves, ryujinx, switch_bios, switch_emulators, title_ids
from .paths import machine_cache_dir

log = logging.getLogger(__name__)

# Eden's save tree, relative to its data directory. Only the leaf is uncertain:
# savedata_factory resolves account saves under either
# "save/<device id>/<user id>/<title id>" or "save/account/<user id>", and a
# device save drops the user level entirely. Rather than encode a depth that is
# right for one of those and silently wrong for the others, the walk below
# searches for the title-ID-shaped component at any depth within _MAX_DEPTH.
_EDEN_SAVE_ROOT = ('nand', 'user', 'save')

# A Switch game keeps a save per user (its account save), one the whole console
# shares (its device save), or both. Eden files the second under this user.
_DEVICE_USER = '0' * 32

# Eden's and its forks' own note of a save's size, in the save folder. It says
# nothing about the save, so it never travels and is left where it is.
_SIZE_FILES = frozenset(('.yuzu_save_size', '.citron_save_size', '.sudachi_save_size',
                         '.suyu_save_size'))

# Games that keep only a device save (Argosy's list): a pack of one from before
# packs told the two apart has the save under the bare title id.
_DEVICE_SAVE_TITLES = frozenset((
    '01006F8002326000', '0100D2F00D5C0000', '01000320000CC000', '01002FF008C24000',
    '0100C4B0034B2000', '01009AB0034E0000', '01001E9003502000', '0100165003504000',
    '0100C1800A9B6000'))

# Installed system firmware. Flat: a live install holds 229 .nca files here and
# no subdirectories at all.
_EDEN_FIRMWARE_DIR = ('system', 'Contents', 'registered')     # in its NAND

# Key files that ride along in a firmware archive, written into Eden's keys/
# directory rather than the firmware directory. Every Switch firmware
# generation introduces a new master key, and prod.keys is what carries it --
# so firmware and keys are one versioned set, not two independent ones, and
# shipping them apart invites the one skew that cannot boot a game.
_EDEN_KEYS_DIR = ('keys',)
_KEY_FILES = ('prod.keys', 'title.keys')

# A key file is small and a firmware set is not: the real uploads are ~14 KB
# of keys against ~340 MB of NCAs, five orders of magnitude apart. The cutoff
# only has to land somewhere in that gap, and it is what lets an entry be
# identified by CONTENT -- fetching a candidate this size to look inside costs
# nothing, while fetching a firmware archive to look inside would not.
KEYS_MAX_BYTES = 4 * 1024 * 1024

# prod.keys is text: "name = hex", one per line. Matching several lines rather
# than one keeps a stray config file from passing as keys.
_KEY_LINE_RE = re.compile(rb'^[a-z0-9_]+\s*=\s*[0-9a-fA-F]{16,}\s*$')
_KEY_LINES_REQUIRED = 4

# "master_key_15 = ..." -- the index is HEX, and master_key_source is not an
# index at all, which is why this matches the digits rather than the prefix.
_MASTER_KEY_RE = re.compile(rb'^master_key_([0-9a-f]{2})\s*=', re.IGNORECASE)

# "Firmware.22.5.0.zip", "Firmware_17.0.1.zip". The version lives in the
# filename and nowhere else we can cheaply reach: the authoritative copy is
# inside a system NCA that cannot be read without the very keys whose adequacy
# is in question. Treated as a LABEL throughout -- shown to a human, never
# compared to decide whether an install may proceed.
_FW_VERSION_RE = re.compile(r'(?<!\d)(\d{1,2}\.\d{1,2}\.\d{1,2})(?!\d)')

# Depth to descend below the save root before giving up. The deepest known
# layout puts the title three levels down; the margin covers a future one
# without letting a symlink loop or a user's misplaced backup folder turn
# discovery into a full-disk crawl.
_MAX_DEPTH = 5

# Eden creates nand/user/save lazily, on the first game boot — a fresh install
# has nand/system/save but no user tree at all. That is an ordinary state, not
# a broken install, and it is why every lookup here returns empty rather than
# raising.
EDEN_DATA_DIRS = (
    # Flatpak (dev.eden_emu.eden) redirects XDG_DATA_HOME into its sandbox.
    '~/.var/app/dev.eden_emu.eden/data/eden',
    # Native, AppImage, and anything else honouring XDG_DATA_HOME.
    '~/.local/share/eden',
)


def eden_data_dirs(extra=None):
    """Existing Eden data directories, most specific first.

    Both install kinds are checked because Ludo launches both: a flatpak Eden
    and an AppImage in ~/AppImages are equally supported by
    find_standalone_executable, and a machine can have both.

    ``extra`` is EXCLUSIVE, not merely preferred: naming a directory means
    "this install, not whichever one I happen to have", and falling back to
    autodetection when it does not exist turns a pointer at an absent or
    not-yet-created install into a silent write against the real one. Discovery
    would only misreport; installing firmware would modify an emulator the
    caller never named.
    """
    if extra:
        path = Path(extra).expanduser()
        return [path] if path.is_dir() else []

    candidates = []
    env = os.environ.get('EDEN_DATA_DIR')
    if env:
        candidates.append(env)
    candidates.extend(EDEN_DATA_DIRS)

    found = []
    for candidate in candidates:
        path = Path(candidate).expanduser()
        if path.is_dir() and path not in found:
            found.append(path)
    return found


def eden_data_dir_for(executable):
    """The data directory the Eden at ``executable`` uses, existing or not."""
    if str(executable or '').startswith('flatpak:'):
        return Path(EDEN_DATA_DIRS[0]).expanduser()
    return Path(os.environ.get('EDEN_DATA_DIR') or EDEN_DATA_DIRS[1]).expanduser()


def eden_install_data_dir():
    """Data directory of the Eden Ludo would launch, or None when no Eden is
    installed. Unlike eden_data_dirs, it need not exist yet: Eden makes it on
    its first start."""
    from . import sync_core
    exe = sync_core.find_standalone_executable(
        'eden', sync_core.STANDALONE_EMULATORS['eden'])
    return eden_data_dir_for(exe) if exe else None


def ryujinx_active(extra_data_dir=None):
    """True when the functions below should answer for Ryujinx.

    Ludo works with one Switch emulator at a time (switch_emulators.active).
    ``extra_data_dir`` always names an Eden folder, so passing one is Eden.
    """
    return not extra_data_dir and switch_emulators.active() == 'ryujinx'


def _switch_name():
    """The active Switch emulator's name, for messages."""
    return switch_emulators.name()


def _switch_key(extra_data_dir=None):
    return 'ryujinx' if ryujinx_active(extra_data_dir) else 'eden'


def switch_data_dirs(extra_data_dir=None):
    """Existing data folders of the active Switch emulator."""
    if ryujinx_active(extra_data_dir):
        base = ryujinx.data_dir()
        return [base] if base else []
    return eden_data_dirs(extra_data_dir)


def switch_install_data_dir():
    """Data folder of the active Switch emulator (it need not exist yet), or
    None when none is installed."""
    if ryujinx_active():
        return ryujinx.data_dir_for(switch_emulators.executable('ryujinx'))
    return eden_install_data_dir()


def _installed_key_file(data_dir, name, extra_data_dir=None):
    """Path of an installed key file, or None."""
    if ryujinx_active(extra_data_dir):
        return ryujinx.key_file(data_dir, name)
    path = data_dir / 'keys' / name
    return path if path.is_file() else None


def switch_keys_present(extra_data_dir=None):
    """True when the active Switch emulator has its prod.keys."""
    return any(_installed_key_file(d, 'prod.keys', extra_data_dir)
               for d in switch_data_dirs(extra_data_dir))


def find_prod_keys(extra_data_dir=None):
    """A prod.keys for READING Switch files, or None.

    The active emulator's if it has one, else the other's: any of them can
    open a container. Whether the emulator itself can start a game is
    switch_keys_present.

    Sigil needs it to decrypt an NCA header and read a Switch title ID from the
    binary; without it a Switch extraction falls back to scanning the filename.

    Read-only: the key file is the user's, and nothing here copies or moves it.
    """
    for data_dir in switch_data_dirs(extra_data_dir):
        found = _installed_key_file(data_dir, 'prod.keys', extra_data_dir)
        if found:
            return found
    if extra_data_dir:
        return None
    for data_dir in eden_data_dirs():
        candidate = data_dir / 'keys' / 'prod.keys'
        if candidate.is_file():
            return candidate
    base = ryujinx.data_dir()
    return ryujinx.key_file(base, 'prod.keys') if base else None


def _walk_for_titles(root, depth=0):
    """Yield (title_id, directory) for every title-ID-shaped dir under ``root``.

    Recursion stops at a title: a save directory's own contents are the game's
    files and may well include further subdirectories, none of which are titles.
    """
    if depth > _MAX_DEPTH:
        return
    try:
        entries = sorted(root.iterdir())
    except OSError as e:
        log.debug("could not read %s: %s", root, e)
        return

    for entry in entries:
        try:
            # Symlinks are not followed: Eden does not create any, and one
            # pointed back up the tree would otherwise loop until _MAX_DEPTH.
            if entry.is_symlink() or not entry.is_dir():
                continue
        except OSError:
            continue
        if title_ids.is_switch_title_id(entry.name):
            yield entry.name.upper(), entry
        else:
            yield from _walk_for_titles(entry, depth + 1)


def _newest_mtime(directory):
    """Latest mtime anywhere inside ``directory``, or None when it is empty.

    Files AND directories, including ``directory`` itself, because the two
    answer different halves of "did this save change":

      * A file's own mtime is what catches an edit in place. Rewriting a file
        that already exists leaves its parent's timestamp untouched, so a
        files-only scan is required for the common case.

      * A directory's mtime is what catches a DELETION. Removing a file changes
        no surviving file's timestamp — it bumps only the parent directory. A
        files-only scan therefore reports the newest of what REMAINS, which
        after deleting the most recent save slot is an older time than before:
        the save appears to travel backwards. RomM then sees a client copy
        older than its own and declines the upload, so the deletion never
        propagates — and the next sync offers the deleted slot back as a
        download. Observed exactly that way: a slot deleted at 20:48:47 left
        this function reporting 13:56:58, and the session sync 14 seconds later
        reported "0 up, 21 in-sync".

    Taking the max of both is what makes a save's timestamp monotonic in the
    way the sync protocol assumes. Content is compared by hash separately, so
    a directory touched without any real change costs at most one no-op.

    Still None for a save directory holding no files at all, which is how
    find_eden_saves tells an empty save from a real one — a directory Eden
    created on boot and never wrote to has an mtime like any other, so the
    emptiness test cannot be folded into the timestamp.
    """
    newest = None
    has_file = False
    stamps = []
    try:
        stamps.append(directory.stat().st_mtime)
    except OSError:
        pass
    for path in directory.rglob('*'):
        try:
            if path.is_file():
                if path.name in _SIZE_FILES:
                    continue
                has_file = True
            stamps.append(path.stat().st_mtime)
        except OSError:
            continue
    if not has_file:
        return None
    for stamp in stamps:
        if newest is None or stamp > newest:
            newest = stamp
    return newest


def _profile_eden_user():
    """The current profile's Eden user (see profiles.eden_user): None when
    profiles are not in use, else {'save_dir'} or {'error'}."""
    from . import profiles
    return profiles.eden_user(create=True)


def find_eden_saves(extra_data_dir=None):
    """Every Eden save on disk, as dicts of {title_id, path, modified, parts}.

    ``parts`` holds the game's 'account' and 'device' save folders, those it
    has; ``path`` is the first of them.

    Empty save directories are skipped — Eden creates one for a game the moment
    it boots, whether or not the game ever writes anything, and an empty save
    is not worth a sync round trip.

    With profiles, only the current profile's Eden user is looked at: the
    other users' saves belong to other people's RomM accounts, and a device
    save to all of them.
    """
    best = {}
    user = _profile_eden_user()
    if user and 'error' in user:
        log.info("Eden saves skipped for this profile: %s", user['error'])
        return []
    for data_dir in eden_data_dirs(extra_data_dir):
        root = data_dir.joinpath(*_EDEN_SAVE_ROOT)
        if not root.is_dir():
            log.debug("no Eden save tree at %s (not booted a game yet)", root)
            continue
        if user:
            mine = root / ('0' * 16) / user['save_dir']
            tree = [(t, d) for t, d in _walk_for_titles(mine)] if mine.is_dir() else []
        else:
            tree = _walk_for_titles(root)
        for title_id, directory in tree:
            modified = _newest_mtime(directory)
            if modified is None:
                # Empty. Eden creates a save directory when a game boots,
                # whether or not it ever writes — nothing to sync.
                continue
            # One game legitimately appears more than once: Eden keeps a save
            # per Switch USER beside the one the console shares, and a machine
            # with two install kinds can double them again. The newest of each
            # part wins, the question the sync engine itself is asking.
            part = _eden_part(root, directory)
            found = best.setdefault(title_id, {})
            if part not in found or found[part][1] < modified:
                found[part] = (directory, modified)
    return [_save_row(title_id, found) for title_id, found in best.items()]


def eden_save_folders(extra_data_dir=None):
    """(title id, folder) of every Eden save find_eden_saves chooses from."""
    from . import profiles
    user = profiles.eden_user()
    if user and 'error' in user:
        return []
    out = []
    for data_dir in eden_data_dirs(extra_data_dir):
        root = data_dir.joinpath(*_EDEN_SAVE_ROOT)
        if user:
            root = root / ('0' * 16) / user['save_dir']
        if root.is_dir():
            out += _walk_for_titles(root)
    return out


def _eden_part(root, directory):
    """Is this save folder a user's ('account') or the console's ('device')?"""
    above = directory.relative_to(root).parts[:-1]
    user = any(len(p) == 32 and p.strip('0') for p in above) or 'account' in above
    return 'account' if user else 'device'


def _save_row(title_id, found):
    """A save as find_switch_saves lists it, from {part: (folder, modified)}."""
    parts = {p: found[p][0] for p in ('account', 'device') if p in found}
    return {'title_id': title_id, 'path': next(iter(parts.values())), 'parts': parts,
            'modified': max(when for _folder, when in found.values())}


def find_ryujinx_saves(user_id=None):
    """Every Ryujinx save of one user, shaped like find_eden_saves' answer.

    Without ``user_id`` it is the current profile's user, or the one Ryujinx
    would start with when profiles are not in use.
    """
    base = ryujinx.data_dir()
    if base is None:
        return []
    if user_id is None:
        from . import profiles
        # Only the emulator in use gets a user added for this profile.
        user = profiles.ryujinx_user(create=ryujinx_active())
        if user and 'error' in user:
            log.info("Ryujinx saves skipped for this profile: %s", user['error'])
            return []
        user_id = user['user_id'] if user else ryujinx.current_user(base)
    out = []
    for title_id, folders in ryujinx.save_parts(base, user_id).items():
        found = {}
        for part, folder in folders.items():
            path = ryujinx.committed_dir(folder)
            modified = _newest_mtime(path) if path.is_dir() else None
            if modified is not None:
                found[part] = (path, modified)
        if found:
            out.append(_save_row(title_id, found))
    return out


def ryujinx_restore_dir(title_id, part=None):
    """Where a Ryujinx save for ``title_id`` goes, or None until the game has
    started once: Ryujinx has no folder for it before that."""
    from . import profiles
    base = ryujinx.data_dir()
    user = profiles.ryujinx_user(create=True)
    if base is None or (user and 'error' in user):
        return None
    user_id = user['user_id'] if user else ryujinx.current_user(base)
    folders = ryujinx.save_parts(base, user_id).get(str(title_id).upper()) or {}
    folder = folders.get(part) if part else next(iter(folders.values()), None)
    return ryujinx.restore_target(folder) if folder else None


def find_switch_saves(extra_data_dir=None):
    """The active Switch emulator's saves."""
    if ryujinx_active(extra_data_dir):
        return find_ryujinx_saves()
    return find_eden_saves(extra_data_dir=extra_data_dir)


def switch_restore_dir(title_id, extra_data_dir=None, part=None):
    """Where a save goes in the active Switch emulator, or None if unknown.
    ``part``: its 'account' or 'device' save, by default the one it has."""
    if ryujinx_active(extra_data_dir):
        return ryujinx_restore_dir(title_id, part)
    return eden_restore_dir(title_id, extra_data_dir, part)


def device_saves_synced(extra_data_dir=None):
    """False when a game's device save stays out of sync: Eden's is shared by
    every profile here, and each profile has its own RomM account."""
    from . import profiles
    return ryujinx_active(extra_data_dir) or not profiles.profiles_in_use()


def pack_parts_of(names, title_id):
    """{'account' | 'device': prefix} for the saves a pack's members are.

    A pack holds "<title id>/..." for the account save and "device/<title
    id>/..." (or "<title id>_device/...") for the device save. {'account': ''}
    is one zipped without its folder. ValueError when it is another game's.
    """
    title = str(title_id).lower()
    found = {}
    for name in names:
        parts = name.split('/')
        head = parts[0].lower()
        if len(parts) > 1 and head == title:
            found['account'] = f'{parts[0]}/'
        elif len(parts) > 1 and head == f'{title}_device':
            found['device'] = f'{parts[0]}/'
        elif len(parts) > 2 and head == 'device' and title_ids.is_switch_title_id(parts[1]):
            if parts[1].lower() != title:
                raise ValueError(f'the save is for {parts[1]}, not {title_id}')
            found['device'] = f'{parts[0]}/{parts[1]}/'
        else:
            return {'account': ''}
    return found


def stray_device_save(targets):
    """Is the device part of {part: folder it goes in or None} one the game
    doesn't use? Eden can have a leftover folder that looks like one. Ryujinx
    makes every save folder a game has at its first start, so one with only an
    account folder has no device save."""
    return bool(targets.get('account')) and targets.get('device', '') is None


def restore_parts(names, title_id, extra_data_dir=None):
    """{part: (prefix in the pack, folder it goes in or None)} for a pack.

    A device save packed under the bare title id, as Ludo and Argosy both once
    did, is told by the game: one known to keep only that kind, or one with a
    device save and no account save here.
    """
    found = pack_parts_of(names, title_id)
    where = {p: switch_restore_dir(title_id, extra_data_dir, p) for p in ('account', 'device')}
    if set(found) == {'account'} and not (where['account'] and where['account'].is_dir()):
        if (str(title_id).upper() in _DEVICE_SAVE_TITLES
                or (where['device'] and _newest_mtime(where['device']) is not None)):
            found = {'device': found['account']}
    if not device_saves_synced(extra_data_dir) or stray_device_save(
            {part: where[part] for part in found}):
        found.pop('device', None)
    return {part: (prefix, where[part]) for part, prefix in found.items()}


def switch_firmware_dir(extra_data_dir=None, create=False):
    """Where the active Switch emulator keeps firmware, or None."""
    if ryujinx_active(extra_data_dir):
        return _ryujinx_dir(ryujinx.FIRMWARE_DIR, create)
    return eden_firmware_dir(extra_data_dir, create)


def switch_keys_dir(extra_data_dir=None, create=False):
    """Where the active Switch emulator keeps its keys, or None."""
    if ryujinx_active(extra_data_dir):
        return _ryujinx_dir((ryujinx.KEYS_DIR,), create)
    return eden_keys_dir(extra_data_dir, create)


def _ryujinx_dir(parts, create):
    base = ryujinx.data_dir()
    if base is None:
        return None
    target = base.joinpath(*parts)
    if not target.is_dir():
        if not create:
            return None
        try:
            target.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            log.debug("could not create %s: %s", target, e)
            return None
    return target


def _eden_registered(data_dir, extra_data_dir=None):
    """The firmware folder of the Eden at ``data_dir``, existing or not. One
    named by the caller has no known settings."""
    from . import eden_config
    nand = data_dir / 'nand' if extra_data_dir else eden_config.nand_root(data_dir)
    return nand.joinpath(*_EDEN_FIRMWARE_DIR)


def eden_firmware_dir(extra_data_dir=None, create=False):
    """Where Eden expects installed firmware, or None when Eden is absent.

    Verified against a live install (Aug 2026): 229 files, no subdirectories,
    every one an .nca — so "installed firmware" means the NCAs sitting flat in
    this directory, and nothing else.
    """
    for data_dir in eden_data_dirs(extra_data_dir):
        target = _eden_registered(data_dir, extra_data_dir)
        if target.is_dir():
            return target
        if create:
            try:
                target.mkdir(parents=True, exist_ok=True)
                return target
            except OSError as e:
                log.debug("could not create %s: %s", target, e)
    return None


def eden_keys_dir(extra_data_dir=None, create=False):
    """Where Eden looks for prod.keys, or None when Eden is absent."""
    for data_dir in eden_data_dirs(extra_data_dir):
        target = data_dir.joinpath(*_EDEN_KEYS_DIR)
        if target.is_dir():
            return target
        if create:
            try:
                target.mkdir(parents=True, exist_ok=True)
                return target
            except OSError as e:
                log.debug("could not create %s: %s", target, e)
    return None


def firmware_status(extra_data_dir=None):
    """What firmware is installed: {'path', 'count', 'bytes'}, or None."""
    target = switch_firmware_dir(extra_data_dir)
    if target is None:
        return None
    if ryujinx_active(extra_data_dir):
        entries = ryujinx.firmware_entries(target)
        return {'path': target, 'count': len(entries),
                'bytes': sum(size for _, size in entries)}
    ncas = [p for p in target.iterdir() if p.is_file() and p.suffix.lower() == '.nca']
    return {
        'path': target,
        'count': len(ncas),
        'bytes': sum(p.stat().st_size for p in ncas),
    }


def _marker_name(stem):
    """Each emulator has its own receipts: what is in one says nothing about
    the other."""
    return f'{stem}-ryujinx.json' if ryujinx_active() else f'{stem}.json'


def _firmware_marker_path():
    """Where the record of the last installed firmware set lives.

    In our own cache, never in Eden's registered/ directory: that directory is
    Eden's, install_firmware_zip treats it as NCAs-and-nothing-else, and a
    stray file there is our bookkeeping leaking into another application's
    system tree.
    """
    return machine_cache_dir() / 'firmware' / _marker_name('installed')


def read_firmware_marker():
    """The last firmware set we installed: {'file_name','md5','nca_count','path'},
    or {}, also when it went to another folder than the emulator's of today."""
    try:
        with open(_firmware_marker_path()) as fh:
            marker = json.load(fh) or {}
    except (OSError, ValueError):
        return {}
    folder = switch_firmware_dir()
    if marker.get('path') and folder and marker['path'] != str(folder):
        return {}
    return marker


def write_firmware_marker(file_name, md5, nca_count):
    """Record what was just installed, so the next run can skip the download."""
    path = _firmware_marker_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix('.part')
        with open(tmp, 'w') as fh:
            json.dump({'file_name': file_name, 'md5': (md5 or '').lower(),
                       'nca_count': nca_count,
                       'path': str(switch_firmware_dir() or '')}, fh)
        tmp.replace(path)
    except OSError as e:
        log.debug("could not write firmware marker: %s", e)


def _keys_marker_path():
    return machine_cache_dir() / 'firmware' / _marker_name('keys')


def read_keys_marker():
    """Persistent entry/member receipts, or the legacy single-entry receipt."""
    try:
        with open(_keys_marker_path()) as fh:
            return json.load(fh) or {}
    except (OSError, ValueError):
        return {}


def _is_archive_name(file_name):
    return Path(file_name or '').name.lower().endswith(('.zip', '.7z', '.rar'))


def key_file_name(file_name):
    name = Path(file_name or '').name.lower()
    if _is_archive_name(name):
        return None
    return next((k for k in _KEY_FILES
                 if name == k or name.startswith(k + '.')), None)


def write_keys_marker(file_name, md5, files=None):
    """Merge an entry receipt, retaining legacy metadata and other entries."""
    path = _keys_marker_path()
    marker = read_keys_marker()
    receipts = marker.setdefault('entries', {})
    owners = marker.setdefault('files', {})
    # Old receipts only prove prod was installed, not that a bundle had title.
    if marker.get('file_name') and not receipts:
        legacy_name = marker['file_name']
        legacy_files = [key_file_name(legacy_name) or 'prod.keys']
        legacy = {'md5': marker.get('md5', ''), 'files': legacy_files}
        receipts[legacy_name] = legacy
        for name in legacy_files:
            owners.setdefault(name, legacy)
    files = list(files if files is not None else [key_file_name(file_name) or 'prod.keys'])
    # What each file is now: once it is another, it is the user's.
    here = {name: found for name in files for d in switch_data_dirs()[:1]
            if (found := _installed_key_file(d, name))}
    receipt = {'md5': (md5 or '').lower(), 'files': files,
               'installed': {name: _file_md5(found) for name, found in here.items()}}
    receipts[file_name] = receipt
    for name in files:
        owners[name] = receipt
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix('.part')
        with open(tmp, 'w') as fh:
            json.dump(marker, fh)
        tmp.replace(path)
    except OSError as e:
        log.debug("could not write keys marker: %s", e)


def _keys_receipt(entry, marker):
    """(receipt or None, key file names) for a server key `entry`."""
    receipt = marker.get('entries', {}).get(entry.get('file_name'))
    if receipt is None and marker.get('file_name') == entry.get('file_name'):
        receipt = {**marker, 'files': [key_file_name(marker['file_name']) or 'prod.keys'],
                   'legacy': True}
    names = (receipt or {}).get('files') or [key_file_name(entry.get('file_name')) or 'prod.keys']
    return receipt, names


def _file_md5(path):
    return hashlib.md5(path.read_bytes()).hexdigest()


def _key_file_is_ours(name, path):
    """Did the key file at ``path`` come from RomM through Ludo?"""
    marker = read_keys_marker()
    if marker.get('file_name') and not marker.get('files'):
        return name == (key_file_name(marker['file_name']) or 'prod.keys')
    owner = marker.get('files', {}).get(name)
    if owner is None:
        return False
    # Receipts from before this was written down don't say.
    installed = (owner.get('installed') or {}).get(name)
    return not installed or installed == _file_md5(path)


def manual_key_files(extra_data_dir=None):
    """{name: path} of the key files the user put in the emulator."""
    found = {}
    for name in _KEY_FILES:
        # The first folder is the one keys are installed into.
        path = next((p for d in switch_data_dirs(extra_data_dir)
                     if (p := _installed_key_file(d, name, extra_data_dir))), None)
        if path and not _key_file_is_ours(name, path):
            found[name] = path
    return found


def better_keys(path):
    """The names of the user's own key files that those in the upload at
    ``path`` would improve on."""
    path, manual = Path(path), manual_key_files()
    found = {}
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as archive:
            for member in archive.infolist():
                name = Path(member.filename).name.lower()
                if name in manual and member.file_size <= KEYS_MAX_BYTES:
                    found[name] = archive.read(member)
    elif path.stat().st_size <= KEYS_MAX_BYTES:
        found[key_file_name(path.name) or 'prod.keys'] = path.read_bytes()
    return sorted(name for name, data in found.items()
                  if name in manual and looks_like_keys(data, name)
                  and switch_bios.is_better(data, manual[name].read_bytes()))


def keys_completeness(entries, extra_data_dir=None):
    """How the server's key `entries` compare with this disk.

    Returns {'missing': sorted key file names an entry provides that the
    emulator lacks, 'outdated': True when every file is here but some entry
    changed on the server}. prod.keys alone on disk is not "keys installed"
    when the server also offers title.keys that never landed.
    """
    marker = read_keys_marker()
    dirs = switch_data_dirs(extra_data_dir)
    missing, outdated = set(), False
    for entry in entries or []:
        if keys_are_current(entry, extra_data_dir):
            continue
        _, names = _keys_receipt(entry, marker)
        absent = [n for n in names
                  if not any(_installed_key_file(d, n, extra_data_dir) for d in dirs)]
        if absent:
            missing.update(absent)
        else:
            outdated = True
    return {'missing': sorted(missing), 'outdated': outdated}


def keys_are_current(entry, extra_data_dir=None):
    """True when the server's key `entry` is the one already installed.

    Keys update independently of firmware in practice -- a re-dump after a
    console update lands on the server on its own -- so this is tracked
    separately rather than folded into the firmware marker.
    """
    marker = read_keys_marker()
    receipt, names = _keys_receipt(entry, marker)
    dirs = switch_data_dirs(extra_data_dir)
    if not all(any(_installed_key_file(d, name, extra_data_dir) for d in dirs)
               for name in names):
        return False
    manual = manual_key_files(extra_data_dir)
    if all(name in manual for name in names):
        # Theirs to manage (below), also when they replaced those from RomM.
        return True
    if (receipt or {}).get('legacy') and _is_archive_name(entry.get('file_name')):
        # Receipts from before per-file tracking named the archive but not
        # what it held, so a title.keys it carried can be gone unnoticed.
        # Not current: the next key sync re-fetches it (~7 KB) once and
        # records the full file list.
        return False
    expected = (entry.get('md5_hash') or '').lower()
    if not expected:
        # Nothing to compare against: a key file already on disk is good
        # enough, since re-installing an 11 KB file has no cost worth a guess.
        return True
    if not receipt:
        # Keys on disk that Ludo never installed: the user put them there,
        # through Eden or by hand (rommapp/ludo#22). They are the user's to
        # manage, so they count as installed and are not overwritten.
        owners = marker.get('files', {})
        # A receipt for another entry of this kind still detects changed hashes.
        if not owners and marker.get('file_name'):
            owners = {key_file_name(marker['file_name']) or 'prod.keys': marker}
        return all(name not in owners or owners[name].get('md5') == expected
                   for name in names)
    return receipt.get('md5') == expected


def firmware_is_current(entry, extra_data_dir=None):
    """True when the server's firmware `entry` is the one already installed.

    Presence is not version. install_firmware_zip is per-file idempotent, so a
    second run of the SAME firmware installs nothing -- but it only learns that
    after downloading ~324 MB and opening the archive. Worse, a genuinely newer
    firmware that happens to share NCA names would look equally "already
    present" file by file.

    So compare the server's md5 for the archive against the one we recorded on
    the last successful install, and confirm the installed NCA count still
    matches what that install produced. The count guard is what catches
    firmware deleted or replaced underneath us: the marker alone would claim
    current for an emulator whose registered/ has since been emptied.
    """
    marker = read_firmware_marker()
    if not marker:
        # Firmware Ludo never installed: put there through Eden or by hand
        # (the same case as user-placed keys, rommapp/ludo#22). Without a
        # receipt there is no md5 to compare, but Eden reports the version it
        # loaded, and a match with the server archive's version is the answer.
        # Otherwise every check offered a ~340 MB re-download of firmware
        # already on disk.
        server = firmware_version_from_name(entry.get('file_name'))
        status = firmware_status(extra_data_dir)
        return bool(server and status and status['count']
                    and detected_firmware_version(extra_data_dir) == server)
    expected = (entry.get('md5_hash') or '').lower()
    if not expected or marker.get('md5') != expected:
        return False
    # Deliberately NOT gated on prod.keys. Missing keys make the firmware
    # unusable, but they are an 11 KB fetch of their own -- see
    # keys_are_current. Folding them in here would answer "keys absent" with a
    # 324 MB re-download of firmware that is already correct on disk.
    status = firmware_status(extra_data_dir)
    if not status or not status['count']:
        return False
    return status['count'] == marker.get('nca_count')


def firmware_is_newer(entry):
    """Whether the server's firmware `entry` is a later version than the one
    installed; None when either doesn't say, or when what was installed from
    RomM is the same version but another file, uploaded again since, or no
    longer whole."""
    if not (firmware_status() or {}).get('count'):
        return True
    server = firmware_version_key(entry.get('file_name'))
    installed = firmware_version_key(installed_firmware_version())
    if not server[0] or not installed[0]:
        return None
    if server == installed and read_firmware_marker():
        return None
    return server > installed


def install_firmware_zip(zip_path, extra_data_dir=None, dry_run=False):
    """Extract a firmware archive into Eden's registered/ directory.

    Returns {'installed', 'skipped', 'target'} — skipped counts NCAs already
    present with the same size, so re-running is cheap and idempotent.

    Two kinds of member are extracted, each written under its BASENAME into a
    destination THIS code picks -- .nca into registered/, prod.keys and
    title.keys into keys/. Everything else is ignored. The rules are
    deliberate:

      * Nothing in the archive chooses where it lands. Taking the basename
        neutralises path traversal ("../../keys/prod.keys") and also flattens
        an archive carrying a directory prefix, which is the difference
        between the zip we tell users to build and one downloaded from
        elsewhere. Routing by basename to a fixed directory is not traversal:
        the archive names the file, we name the location.
      * Keys belong in the same archive as the firmware because they are the
        same versioned set. Each firmware generation adds a master key, and an
        older prod.keys cannot decrypt newer NCAs -- so installing them
        together is what makes "firmware installed" mean "firmware usable".
        Split across two entries, updating one and forgetting the other
        yields a complete-looking install that fails at boot.

    Firmware is replaceable content, not user data — an NCA is identified by
    the hash in its own name, so a same-named file is the same file. Saves are
    the opposite, which is why nothing here is reused for them.
    """
    zip_path = Path(zip_path)
    target = switch_firmware_dir(extra_data_dir, create=True)
    if target is None:
        raise FileNotFoundError(
            f"no {_switch_name()} installation to install firmware into")
    ryujinx_set = ryujinx_active(extra_data_dir)

    keys_target = None
    keys_installed = 0
    with zipfile.ZipFile(zip_path) as archive:
        for member in archive.infolist():
            name = Path(member.filename).name.lower()
            if member.is_dir() or name not in _KEY_FILES:
                continue
            data = archive.read(member) if member.file_size <= KEYS_MAX_BYTES else b''
            if not looks_like_keys(data, name):
                log.warning("%s is not key data; not installing", name)
                continue
            # Resolved lazily: an archive with no keys must not create an
            # empty keys/ directory as a side effect.
            keys_target = keys_target or switch_keys_dir(extra_data_dir, create=not dry_run)
            if keys_target is None:
                keys_installed += int(dry_run)
                continue
            destination = keys_target / name
            if destination.is_file():
                # A set packed with older keys than those that are here.
                if not switch_bios.is_better(data, destination.read_bytes()):
                    continue
                if not dry_run:
                    switch_bios.keep_keys(_switch_key(extra_data_dir), destination)
            if not dry_run:
                staging = destination.with_name(destination.name + '.part')
                try:
                    staging.write_bytes(data)
                    staging.replace(destination)
                except BaseException:
                    staging.unlink(missing_ok=True)
                    raise
            keys_installed += 1

        members = switch_bios.firmware_members(archive)
        brings = {name: m.file_size for name, m in members.items()}
        have = dict(ryujinx.firmware_entries(target) if ryujinx_set else
                    [(p.name, p.stat().st_size) for p in target.iterdir()
                     if p.is_file() and p.suffix.lower() == '.nca'])
        same = sum(have.get(name) == size for name, size in brings.items())
        if brings and have != brings and not dry_run:
            if any(target.iterdir()):
                switch_bios.keep_firmware(_switch_key(extra_data_dir), target)
        if ryujinx_set:
            result = ryujinx.install_firmware(archive, target, dry_run)
            installed, skipped = result['installed'], result['skipped']
        else:
            installed, skipped = len(brings) - same, same
            if brings and have != brings and not dry_run:
                switch_bios.replace_firmware(archive, members, target,
                                             lambda folder, name: folder / name)

    return {'installed': installed, 'skipped': skipped, 'target': target,
            'keys': keys_installed, 'keys_target': keys_target}


def looks_like_keys(data, file_name=None):
    """True when `data` is the text of a Switch key file.

    Content, not name. A file called prod.keys that is actually a stray
    download would otherwise be installed into Eden's keys directory and fail
    at boot with the same undiagnosable dialog as no keys at all.
    """
    if not data:
        return False
    if key_file_name(file_name) == 'title.keys':
        return any(re.fullmatch(rb'[0-9a-fA-F]{32}\s*=\s*[0-9a-fA-F]{32}', line.strip())
                   for line in data[:64 * 1024].splitlines())
    matched = 0
    for line in data[:64 * 1024].splitlines():
        if _KEY_LINE_RE.match(line.strip()):
            matched += 1
            if matched >= _KEY_LINES_REQUIRED:
                return True
    return False


def firmware_version_from_name(name):
    """A firmware version parsed out of an upload's filename, or None.

    A label, not a fact. "Firmware.22.5.0.zip" says 22.5.0 because someone
    typed it, and a renamed file says whatever the renamer chose. Good enough
    to tell a person which set is which, and not to offer one that calls itself
    older (firmware_is_newer) -- never good enough to call an install done.
    """
    if not name:
        return None
    match = _FW_VERSION_RE.search(str(name))
    return match.group(1) if match else None


def firmware_version_key(name):
    """A sortable key for a firmware upload's version label.

    (1, (22, 5, 0)) for a parseable name, (0, ()) for one without a version --
    so anything carrying a version outranks anything that does not, and the
    unversioned fall back to whatever secondary key the caller applies.
    """
    version = firmware_version_from_name(name)
    if not version:
        return (0, ())
    return (1, tuple(int(part) for part in version.split('.')))


_EDEN_LOG_FIRMWARE_RE = re.compile(r'Installed firmware:\s*(\d+(?:\.\d+)+)')


def detected_firmware_version(extra_data_dir=None):
    """The firmware version Eden itself reported, or None.

    Eden logs "Installed firmware: 22.5.0" at start-up, read from the system
    version archive inside registered/ -- the one place the real version lives,
    behind the NCA encryption. It answers for firmware nobody here installed
    (copied in by hand, or put there before Ludo kept a marker).

    Only trusted when the log is newer than registered/: firmware swapped in
    since Eden last ran would otherwise be reported as the old version.
    """
    if ryujinx_active(extra_data_dir):
        base = ryujinx.data_dir()
        return ryujinx.detected_firmware_version(base) if base else None
    for data_dir in eden_data_dirs(extra_data_dir):
        registered = _eden_registered(data_dir, extra_data_dir)
        try:
            fw_mtime = registered.stat().st_mtime
        except OSError:
            continue
        for name in ('eden_log.txt', 'eden_log.txt.old.txt'):
            log = data_dir / 'log' / name
            try:
                if log.stat().st_mtime < fw_mtime:
                    continue
                text = log.read_text(encoding='utf-8', errors='replace')
            except OSError:
                continue
            found = _EDEN_LOG_FIRMWARE_RE.findall(text)
            if found:
                return found[-1]
    return None


def installed_firmware_version():
    """The version label of the firmware set we last installed, or None.

    Falls back to what the emulator reports without a marker, or when the files
    are no longer those it is about: put there by hand since.
    """
    marker, count = read_firmware_marker(), (firmware_status() or {}).get('count')
    if not count or marker.get('nca_count') == count:
        named = firmware_version_from_name(marker.get('file_name'))
        if named:
            return named
    return detected_firmware_version()


def highest_master_key(path=None, extra_data_dir=None):
    """The highest master key generation in a prod.keys, or None.

    Each Switch firmware generation introduces one master key, and prod.keys
    accumulates them -- so this number is how far a key file can decrypt. It
    does NOT come from the filename: "ProdKeys.NET-v22.5.0.zip" is a label
    someone typed, while the keys themselves are the fact.

    Reported rather than enforced. Knowing a key file stops at generation 21
    does not, on its own, say which firmware needs 22 -- that mapping is a
    table that goes stale with every release, and guessing it wrong would
    block an install that would have worked.
    """
    if path is None:
        path = find_prod_keys(extra_data_dir)
    if path is None:
        return None
    try:
        with open(path, 'rb') as fh:
            data = fh.read(256 * 1024)
    except OSError as e:
        log.debug("could not read %s: %s", path, e)
        return None
    found = [int(m.group(1), 16)
             for m in (_MASTER_KEY_RE.match(line.strip())
                       for line in data.splitlines()) if m]
    return max(found) if found else None


def keys_status(extra_data_dir=None):
    """What key file is installed: {'path', 'master_key'}, or None."""
    path = next((k for d in switch_data_dirs(extra_data_dir)
                 if (k := _installed_key_file(d, 'prod.keys', extra_data_dir))), None)
    if path is None:
        return None
    return {'path': path, 'master_key': highest_master_key(path)}


def identify_upload(path):
    """What a downloaded RomM entry actually is: 'keys', 'firmware', or None.

    Names are a hint and nothing more -- "ProdKeys.NET-v22.5.0.zip" and
    "Firmware.22.5.0.zip" are conventions, not a contract, and a keys archive
    named without the word would otherwise be handed to the firmware
    installer, which would extract zero NCAs and report success. So decide by
    looking: keys are recognised by their line format, firmware by containing
    NCAs.
    """
    path = Path(path)
    try:
        if zipfile.is_zipfile(path):
            with zipfile.ZipFile(path) as archive:
                names = [Path(m.filename).name.lower()
                         for m in archive.infolist() if not m.is_dir()]
                # NCAs first: a firmware zip may carry its keys too, and
                # install_firmware_zip installs both. Calling that 'keys' left
                # the firmware uninstalled and the prompt coming back.
                if switch_bios.firmware_members(archive):
                    return 'firmware'
                for member in archive.infolist():
                    if member.is_dir():
                        continue
                    if Path(member.filename).name.lower() not in _KEY_FILES:
                        continue
                    with archive.open(member) as fh:
                        if looks_like_keys(fh.read(64 * 1024), member.filename):
                            return 'keys'
                return None
        with open(path, 'rb') as fh:
            if looks_like_keys(fh.read(64 * 1024), path.name):
                return 'keys'
    except (OSError, zipfile.BadZipFile) as e:
        log.debug("could not identify %s: %s", path, e)
    return None


def install_keys_file(path, extra_data_dir=None, dry_run=False,
                      installed_files=None, preserve_manual=False,
                      replace_older=False):
    """Install a key file into Eden's keys/ directory. Returns the count.

    Accepts either a bare prod.keys or an archive containing one, because a
    RomM firmware entry is whatever the user uploaded and both are how these
    files circulate. Members are taken by BASENAME into a directory this code
    picks -- the same rule install_firmware_zip applies, for the same reason.

    A key file is text, tiny, and its size is not its identity: a newer
    prod.keys can gain a master key without changing length. So it is always
    rewritten rather than compared, and staged-then-renamed so Eden never
    reads a half-written key file.

    ``preserve_manual`` leaves the user's own files alone, and with
    ``replace_older`` only those that open as much as these. One of theirs that
    is replaced is copied first (switch_bios).
    """
    path = Path(path)
    target = switch_keys_dir(extra_data_dir, create=not dry_run)
    if target is None:
        if dry_run:
            return 1
        raise FileNotFoundError(
            f"no {_switch_name()} installation to install keys into")

    def _write(name, read):
        destination = target / name.lower()
        data = read.read()
        manual = destination.is_file() and not _key_file_is_ours(name.lower(), destination)
        if preserve_manual and manual and not (
                replace_older and switch_bios.is_better(data, destination.read_bytes())):
            return False
        if dry_run:
            return True
        if manual:
            switch_bios.keep_keys(_switch_key(extra_data_dir), destination)
        staging = destination.with_name(destination.name + '.part')
        try:
            staging.write_bytes(data)
            staging.replace(destination)
        except BaseException:
            staging.unlink(missing_ok=True)
            raise
        if installed_files is not None:
            installed_files.append(name.lower())
        return True

    if zipfile.is_zipfile(path):
        written = 0
        with zipfile.ZipFile(path) as archive:
            for member in archive.infolist():
                if member.is_dir():
                    continue
                name = Path(member.filename).name
                if name.lower() not in _KEY_FILES:
                    continue
                # Verify before writing. A member named prod.keys that is not
                # key text would install cleanly and then fail at boot with
                # the same dialog as no keys at all -- the least diagnosable
                # outcome available, so it is worth one read to prevent.
                with archive.open(member) as probe:
                    if (member.file_size > KEYS_MAX_BYTES
                            or not looks_like_keys(probe.read(64 * 1024), name)):
                        log.warning("%s in %s is not key data; not installing",
                                    name, path.name)
                        continue
                with archive.open(member) as source:
                    written += int(_write(name, source))
        return written

    # A bare upload: trust the destination name we choose, not the one it
    # arrived under -- a file named "prod.keys.txt" by a browser is still the
    # keys, and a file named anything else is not something we rename into
    # place blindly.
    with open(path, 'rb') as probe:
        if (path.stat().st_size > KEYS_MAX_BYTES
                or not looks_like_keys(probe.read(64 * 1024), path.name)):
            log.debug("%s is not key data", path)
            return 0

    # Content says keys; the name only decides WHICH of the two it is. A bare
    # upload whose name says neither is assumed to be prod.keys, since that is
    # the file Eden cannot start without and title.keys is optional.
    name = path.name.lower()
    known = next((k for k in _KEY_FILES if name.startswith(k)), 'prod.keys')
    with open(path, 'rb') as source:
        return int(_write(known, source))


def eden_pids():
    """PIDs of the Eden processes that are really running (zombies excluded).

    Cheap /proc scan rather than a dependency -- a false negative only costs
    the caller its guard, and a false positive only defers what it guards.
    """
    return _pids_named('eden')


def cemu_is_running():
    """True when a Cemu process appears to be running. The play-session
    tracker's only way to see a Wii U game end: nothing else watches Cemu."""
    return bool(_pids_named('cemu'))


def _pids_named(prefix):
    """PIDs whose process name starts with `prefix`, zombies excluded."""
    pids = []
    try:
        for entry in Path('/proc').iterdir():
            if not entry.name.isdigit():
                continue
            try:
                comm = (entry / 'comm').read_text().strip().lower()
            except OSError:
                continue
            if not comm.startswith(prefix):
                continue
            # A ZOMBIE is not a running emulator. Ludo launches Eden with
            # subprocess.Popen and does not wait on it, so when the player
            # quits, the process stays in the table as an unreaped child of
            # Ludo -- keeping /proc/<pid>/comm readable for as long as Ludo
            # lives. Without this check, Eden "never closed": the save-sync
            # boundary never fired, uploads stayed deferred, and the save
            # appeared only after a Ludo restart reaped the zombie. Exactly
            # what the log showed -- one "Eden launched" at 14:17 and no close,
            # through two further launches.
            try:
                state = ''
                for line in (entry / 'status').read_text().splitlines():
                    if line.startswith('State:'):
                        state = line.split()[1]
                        break
            except (OSError, IndexError):
                state = ''
            if state in ('Z', 'X'):
                continue
            pids.append(int(entry.name))
    except OSError as e:
        log.debug("could not scan /proc for %s: %s", prefix, e)
    return pids


def eden_is_running():
    """True when an Eden process appears to be running.

    Restoring into a live emulator's save directory races whatever Eden holds
    in memory: it can flush its own copy over the restored one at exit, or read
    a half-swapped directory.
    """
    return bool(eden_pids())


# "ryujinx" also covers its AppImage wrapper ("Ryujinx.AppImag").
_RYUJINX_COMMS = ('ryujinx', 'ryubing', 'kenji')


def ryujinx_pids():
    """PIDs of the running Ryujinx processes, forks included."""
    return [pid for comm in _RYUJINX_COMMS for pid in _pids_named(comm)]


def ryujinx_is_running():
    return bool(ryujinx_pids())


def switch_is_running(extra_data_dir=None):
    """True when the active Switch emulator is running."""
    return ryujinx_is_running() if ryujinx_active(extra_data_dir) else eden_is_running()


# Eden's relatives, by process name. An Eden that came from one can share its
# NAND.
_EDEN_RELATIVES = {'citron': 'Citron', 'yuzu': 'yuzu', 'sudachi': 'Sudachi', 'suyu': 'suyu'}


def firmware_user_running():
    """The name of a running emulator that has the firmware in use, or ''."""
    if switch_is_running():
        return _switch_name()
    folder = switch_firmware_dir()
    if ryujinx_active() or not folder or any(
            folder == d.joinpath('nand', *_EDEN_FIRMWARE_DIR) for d in switch_data_dirs()):
        return ''
    return next((name for process, name in _EDEN_RELATIVES.items() if _pids_named(process)), '')


def switch_save_roots(extra_data_dir=None):
    """The folders with every game's saves of the active Switch emulator."""
    if ryujinx_active():
        base = ryujinx.data_dir()
        return [base.joinpath(*ryujinx.SAVE_ROOT)] if base else []
    return [d.joinpath(*_EDEN_SAVE_ROOT) for d in eden_data_dirs(extra_data_dir)]


def close_switch_emulator(timeout=10.0):
    """close_eden for whichever Switch emulator is active."""
    if ryujinx_active():
        return _close(ryujinx_pids, 'Ryujinx', timeout, signal.SIGTERM)
    return close_eden(timeout)


def close_eden(timeout=10.0):
    """Quit Eden and wait for it. Returns True once no Eden is left.

    SIGINT, which ends it at once: SIGTERM only brings up its own "Are you
    sure?" and leaves it open. Whatever game it was running loses unsaved
    progress either way, which is why callers ask the user first.
    """
    return _close(eden_pids, 'Eden', timeout, signal.SIGINT)


def _close(pids, name, timeout, sig):
    from . import ingame_standalone
    if pids():
        # Not in the middle of a save.
        ingame_standalone.wait_quiet(switch_save_roots())
    for pid in pids():
        try:
            os.kill(pid, sig)
        except OSError as e:
            log.debug("could not signal %s (%s): %s", name, pid, e)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not pids():
            return True
        time.sleep(0.2)
    return not pids()


def eden_restore_dir(title_id, extra_data_dir=None, part=None):
    """Where a save for ``title_id`` belongs on this device, or None if unknown.

    A title that has a save uses that directory. One that has never booted can
    still be placed when this Eden has exactly one real user: the folder is
    then a fact, not a guess. No profile or several means Eden has to boot it
    first, because a save under the wrong user is invisible to the player.

    ``part`` asks for the 'account' or the 'device' save, by default the one
    the game has. A device save has one place, whoever plays.
    """
    for save in find_eden_saves(extra_data_dir):
        if save['title_id'].lower() == title_id.lower():
            found = save['parts'].get(part) if part else save['path']
            if found:
                return found
    if part == 'device':
        dirs = eden_data_dirs(extra_data_dir)
        return (dirs[0].joinpath(*_EDEN_SAVE_ROOT, '0' * 16, _DEVICE_USER, title_id.upper())
                if dirs else None)
    user = _profile_eden_user()
    if user:
        # A profile's own Eden user: the folder is known, never a guess.
        if 'error' in user:
            return None
        dirs = eden_data_dirs(extra_data_dir)
        if not dirs:
            return None
        return dirs[0].joinpath(*_EDEN_SAVE_ROOT, '0' * 16, user['save_dir'], title_id.upper())
    users, first = set(), None
    for data_dir in eden_data_dirs(extra_data_dir):
        root = data_dir.joinpath(*_EDEN_SAVE_ROOT, '0' * 16)
        try:
            found = [d for d in root.iterdir() if d.is_dir() and d.name.strip('0')]
        except OSError:
            continue
        users.update(d.name.lower() for d in found)
        first = first or (found[0] if found else None)
    if len(users) == 1:
        return first / title_id.upper()
    return None


def swap_in(staging, existing):
    """Replace the save folder ``existing`` with its ready sibling ``staging``:
    the old one is moved aside first and dropped only once the new is in."""
    retired = existing.with_name(existing.name + '.previous')
    shutil.rmtree(retired, ignore_errors=True)
    existing.rename(retired)
    try:
        staging.rename(existing)
    except BaseException:
        retired.rename(existing)
        raise
    shutil.rmtree(retired, ignore_errors=True)


def unpack_save(zip_path, title_id, extra_data_dir=None, backup_dir=None):
    """Restore a packed save into Eden's tree for `title_id`.

    The mirror of pack_save, but the write direction cannot be a mirror of the
    read direction's assumptions -- this puts a file from elsewhere into
    another application's live data, so:

      * The destination is the save directory find_eden_saves would CHOOSE for
        this title (newest of the per-user copies), not a path derived from the
        archive. Nothing in the zip picks where it lands.
      * Members are written by basename under the save root, so a crafted
        "../../keys/prod.keys" cannot escape -- the same rule
        install_firmware_zip applies, for the same reason. Subdirectories in
        the archive are preserved only when they stay inside the destination.
      * The existing save is copied to `backup_dir` FIRST. A save is user data,
        the one thing here that cannot be re-downloaded, and prefer-newer
        resolution is a heuristic that can be wrong.
      * The new save is staged in a sibling directory and swapped in, so an
        interrupted restore never leaves Eden reading a half-written save.

    Returns {'path', 'files', 'backup'}. Raises FileNotFoundError when Eden or
    the title's save directory is absent, and RuntimeError when Eden is
    running.
    """
    zip_path = Path(zip_path)
    if switch_is_running(extra_data_dir):
        raise RuntimeError(
            f"{_switch_name()} is running; close it before restoring a save")

    title = str(title_id).upper()
    staged = []
    written = 0
    try:
        with zipfile.ZipFile(zip_path) as archive:
            members = [m for m in archive.infolist() if not m.is_dir()]
            if not members:
                raise ValueError("archive contained no save files")
            parts = restore_parts([m.filename for m in members], title_id, extra_data_dir)
            if not parts:
                raise ValueError("it holds only a device save, which profiles don't sync")
            if any(existing is None for _prefix, existing in parts.values()):
                raise FileNotFoundError(f"no {_switch_name()} save directory for {title_id}; "
                                        f"boot the game once first")
            for prefix, existing in parts.values():
                existing.mkdir(parents=True, exist_ok=True)
                staging = existing.with_name(existing.name + '.incoming')
                shutil.rmtree(staging, ignore_errors=True)
                staging.mkdir(parents=True)
                staged.append((staging, existing))
                for member in members:
                    if not member.filename.startswith(prefix):
                        continue
                    name = member.filename[len(prefix):]
                    if not name or name in _SIZE_FILES:
                        continue
                    # Resolve inside staging and confirm it stayed there.
                    destination = (staging / name).resolve()
                    if staging.resolve() not in destination.parents:
                        log.warning("refusing archive member outside the save: %s",
                                    member.filename)
                        continue
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    with archive.open(member) as source, open(destination, 'wb') as sink:
                        shutil.copyfileobj(source, sink, 1024 * 1024)
                    written += 1
                for name in _SIZE_FILES:
                    if (existing / name).is_file():
                        shutil.copy2(existing / name, staging / name)
        if not written:
            raise ValueError("archive contained no save files")

        backup = None
        replaced = {part: existing for part, (_prefix, existing) in parts.items()
                    if _newest_mtime(existing) is not None}
        if backup_dir is not None and replaced:
            backup = backup_parts(replaced, title_id, backup_dir)

        for staging, existing in staged:
            swap_in(staging, existing)
    except BaseException:
        for staging, _existing in staged:
            shutil.rmtree(staging, ignore_errors=True)
        raise
    if ryujinx_active(extra_data_dir):
        for _staging, existing in staged:
            ryujinx.settle_restored(existing)

    return {'path': staged[0][1], 'files': written, 'backup': backup}


def _save_archive_prefix(archive, title_id):
    """The leading "<title id>/" every member shares, or '' when there is none.

    Two clients pack a Switch save two ways. Ludo zips the save directory's
    CONTENTS -- "Autosave.save" at the archive root. Argosy, the Android RomM
    client, zips the directory ITSELF -- "010063301BD50000/Autosave.save". Both
    describe the same save, and the destination is chosen here either way (see
    unpack_save), so the nesting carries no information we need.

    What it does carry, unhandled, is a broken restore: the members land in
    <save dir>/010063301BD50000/, one level below where Eden reads, and the
    game starts a new file with the old one sitting invisibly underneath. So
    the prefix is stripped when the archive has exactly one top-level entry and
    it names this title. Anything else -- two top-level entries, or one that
    names a different title -- is left alone rather than flattened on a guess.
    """
    tops = set()
    for member in archive.infolist():
        if member.is_dir():
            continue
        head, sep, _ = member.filename.partition('/')
        if not sep:
            return ''   # a member at the root: nothing is uniformly nested
        tops.add(head)
    if len(tops) != 1:
        return ''
    top = tops.pop()
    return f'{top}/' if top.lower() == str(title_id).lower() else ''


def pack_title_id(zip_path):
    """The Switch title a save pack is nested under, or None.

    Ludo and Argosy both put every member under "<title id>/"; the one
    top-level folder names the save when the file name does not.
    """
    try:
        with zipfile.ZipFile(zip_path) as archive:
            tops = {m.filename.split('/', 1)[0] for m in archive.infolist()
                    if '/' in m.filename}
            tops |= {m.filename.split('/')[1] for m in archive.infolist()
                     if m.filename.startswith('device/') and m.filename.count('/') > 1}
    except (OSError, zipfile.BadZipFile):
        return None
    tops = {t[:-len('_device')] if t.endswith('_device') else t for t in tops - {'device'}}
    if len(tops) != 1:
        return None
    top = tops.pop()
    return top.upper() if title_ids.is_switch_title_id(top) else None


def pack_save(directory, destination, prefix=None):
    """Zip a save directory into a single artifact, and return its path.

    A directory cannot be a save state: RomM keys one file per (rom_id, slot).
    Zipping is what makes a Switch save expressible at all, and it is already
    the server's own multi-entry format — RomMClient.compute_content_hash
    hashes a zip as sorted "name:md5(content)" lines, so a packed save hashes
    identically on both sides without any new agreement between them.

    Members are nested under the save's title-ID directory: "010063.../
    Autosave.save", not "Autosave.save". That is Argosy's layout, the Android
    RomM client's, and matching it is what makes one save one save. The hash
    is computed over the member NAMES as well as their bytes, so two clients
    packing identical save files under different layouts produce different
    hashes -- and the same save from a phone and a desktop then reads as two
    saves that each look newer than the other, forever. unpack_save reads both
    layouts (see _save_archive_prefix), so archives written before this stay
    restorable; only what we WRITE has to agree.

    ``prefix`` overrides the directory name for that nesting. It exists for
    the caller that knows the title ID independently of the path; by default
    the directory IS the title, which is how Eden names it.

    Written deterministically — entries sorted, timestamps and permissions
    fixed, no compression metadata that varies per run — so that repacking an
    unchanged save produces an identical file. Without that, every sync would
    see a new hash and re-upload a save nobody touched.
    """
    directory = Path(directory)
    prefix = (prefix if prefix is not None else directory.name).strip('/')
    return _pack_folders([(prefix, directory)], destination)


def pack_parts(parts, title_id, destination):
    """Zip a game's save, its ``parts`` as find_switch_saves lists them, into
    one pack: "<title id>/..." and "device/<title id>/...", as Argosy does."""
    title = str(title_id).upper()
    return _pack_folders([(title if part == 'account' else f'device/{title}', folder)
                          for part, folder in parts.items()], destination)


def backup_parts(parts, title_id, backup_dir, *, name=None):
    """Keep each replaced save, even when several restores run in one second."""
    dest = folder_saves.backup_path(backup_dir, name or title_id, '.zip')
    return pack_parts(parts, title_id, dest)


def _pack_folders(folders, destination):
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)

    members = []
    for prefix, directory in folders:
        directory = Path(directory)
        found = {p.relative_to(directory).as_posix(): p for p in directory.rglob('*')
                 if p.is_file() and not p.is_symlink()}
        members += [(f'{prefix}/{name}' if prefix else name, p)
                    for name, p in sorted(found.items()) if name not in _SIZE_FILES]

    # Build beside the target and move into place, so an interrupted pack never
    # leaves a truncated zip where a valid one is expected.
    staging = destination.with_name(destination.name + '.part')
    try:
        with zipfile.ZipFile(staging, 'w', zipfile.ZIP_DEFLATED) as archive:
            for name, member in members:
                # A fixed DOS epoch timestamp; the mtime that matters is the
                # save file's own, tracked separately in the inventory.
                info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = 0o644 << 16
                archive.writestr(info, member.read_bytes())
        staging.replace(destination)
    except BaseException:
        staging.unlink(missing_ok=True)
        raise
    return destination
