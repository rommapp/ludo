"""Ryujinx (Ryubing, Kenji-NX and other forks): where it keeps things.

Checked against Ryujinx 1.4.0's source and a real install. What differs from
Eden, and why this is a module of its own:

  * A save's folder is named by a running number, not by title. Which game and
    user it belongs to is in the ExtraData0 file beside the data.
  * The data itself is in "0" (committed) with "1" as the working copy.
  * Ryujinx only sees saves its own index lists. Ludo doesn't write that
    index, so a save can be restored once the game has booted here.
  * Firmware is a folder per NCA ("<id>.nca/00"), swapped in as a whole.
  * Updates and DLC are listed per game in JSON files, by path.
"""

import ctypes
import json
import logging
import os
import re
import secrets
import shutil
import struct
import tempfile
import time
from pathlib import Path

from . import switch_emulators, title_ids

log = logging.getLogger(__name__)

FLATPAK_DATA_DIR = '~/.var/app/{app_id}/config/Ryujinx'
SAVE_ROOT = ('bis', 'user', 'save')
FIRMWARE_DIR = ('bis', 'system', 'Contents', 'registered')
KEYS_DIR = 'system'
DEFAULT_USER = '00000000000000010000000000000000'

_SAVE_ACCOUNT, _SAVE_DEVICE = 1, 3
_LOG_FIRMWARE_RE = re.compile(r'Using Firmware Version:\s*(\d+(?:\.\d+)+)')


class RyujinxError(Exception):
    pass


# ── Where it is ─────────────────────────────────────────────────────────────

def configured_data_dir(settings=None):
    """The data folder the user set in [Emulators] ryujinx_data_dir, or None."""
    value = switch_emulators.setting('ryujinx_data_dir', settings)
    return Path(value).expanduser() if value else None


def data_dir_for(executable, settings=None):
    """The data folder the Ryujinx at ``executable`` uses, existing or not."""
    own = configured_data_dir(settings)
    if own:
        return own
    executable = str(executable or '')
    if executable.startswith('flatpak:'):
        return Path(FLATPAK_DATA_DIR.format(app_id=executable.split(':', 1)[1])).expanduser()
    if executable and not executable.lower().endswith('.appimage'):
        # An extracted build with a "portable" folder beside it uses that.
        portable = Path(executable).resolve().parent / 'portable'
        if portable.is_dir():
            return portable
    config = os.environ.get('XDG_CONFIG_HOME') or '~/.config'
    return Path(config).expanduser() / 'Ryujinx'


def data_dir(settings=None):
    """The active install's data folder, or None when it doesn't exist yet."""
    path = data_dir_for(switch_emulators.executable('ryujinx', settings), settings)
    return path if path.is_dir() else None


def _read_json(path, fallback):
    try:
        with open(path, encoding='utf-8-sig') as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return fallback
    return data if isinstance(data, type(fallback)) else fallback


def _write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f'.{path.name}-')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


# ── Its settings, across versions ───────────────────────────────────────────

def _settings_files(base):
    file = Path(base) / 'Config.json'
    return file, file.with_name('Config.json.ludo-previous')


def _settings_version(file):
    version = _read_json(file, {}).get('version')
    return version if isinstance(version, int) else 0


def keep_settings(base):
    """Copy the settings of the version just replaced, before the new one
    first opens and rewrites them its own way."""
    file, old = _settings_files(base)
    if file.is_file():
        shutil.copy2(file, old)


def settings_back(base):
    """The older version is back: give it its settings if it can't read the
    newer ones, which stay beside them."""
    file, old = _settings_files(base)
    if old.is_file() and _settings_version(file) > _settings_version(old):
        shutil.copy2(file, file.with_name('Config.json.ludo-newer'))
        os.replace(old, file)


# ── Keys and firmware ───────────────────────────────────────────────────────

def key_file(base, name):
    """An installed key file, or None. Ryujinx also reads ~/.switch, except
    in a portable or custom data folder."""
    own = Path(base) / KEYS_DIR / name
    if own.is_file():
        return own
    shared = Path('~/.switch').expanduser() / name
    if (Path(base).name != 'portable' and configured_data_dir() is None
            and shared.is_file()):
        return shared
    return None


def firmware_entries(registered):
    """[(name, size)] of the installed NCAs. Ryujinx writes "<id>.nca/00"."""
    out = []
    try:
        for entry in Path(registered).iterdir():
            if not entry.name.lower().endswith('.nca'):
                continue
            data = entry / '00' if entry.is_dir() else entry
            if data.is_file():
                out.append((entry.name, data.stat().st_size))
    except OSError:
        pass
    return out


def install_firmware(archive, registered, dry_run=False):
    """Replace the installed firmware with the NCAs in an open ZipFile.

    The whole folder is swapped, as Ryujinx's own installer does: it reads the
    version from whichever system archive it finds, so two sets mixed together
    can answer with the old one. Returns {'installed', 'skipped'}.
    """
    registered = Path(registered)
    members = {}
    for member in archive.infolist():
        name = Path(member.filename).name
        if member.is_dir():
            continue
        if name == '00':
            # Already in Ryujinx's own layout: "<id>.nca/00".
            name = Path(member.filename).parent.name
        if name.lower().endswith('.nca'):
            members[name] = member
    have = dict(firmware_entries(registered))
    if have == {n: m.file_size for n, m in members.items()}:
        return {'installed': 0, 'skipped': len(members)}
    if not members or dry_run:
        return {'installed': len(members), 'skipped': 0}

    staging = registered.with_name('registered.ludo-new')
    retired = registered.with_name('registered.ludo-old')
    shutil.rmtree(staging, ignore_errors=True)
    shutil.rmtree(retired, ignore_errors=True)
    try:
        for name, member in members.items():
            target = staging / name / '00'
            target.parent.mkdir(parents=True)
            with archive.open(member) as source, open(target, 'wb') as sink:
                shutil.copyfileobj(source, sink, 1024 * 1024)
        if registered.exists():
            registered.rename(retired)
        try:
            staging.rename(registered)
        except BaseException:
            if retired.exists():
                retired.rename(registered)
            raise
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    shutil.rmtree(retired, ignore_errors=True)
    return {'installed': len(members), 'skipped': 0}


def detected_firmware_version(base):
    """The firmware version Ryujinx last logged at a game start, or None.

    Not trusted when the firmware changed after that log was written.
    """
    base = Path(base)
    try:
        changed = base.joinpath(*FIRMWARE_DIR).stat().st_mtime
        logs = sorted((base / 'Logs').glob('*.log'),
                      key=lambda p: p.stat().st_mtime, reverse=True)
    except OSError:
        return None
    for path in logs[:5]:
        try:
            if path.stat().st_mtime < changed:
                break
            with open(path, encoding='utf-8', errors='replace') as fh:
                # Logged while the game loads; logs themselves can be huge.
                found = _LOG_FIRMWARE_RE.findall(fh.read(2 * 1024 * 1024))
        except OSError:
            continue
        if found:
            return found[-1]
    return None


# ── Users ───────────────────────────────────────────────────────────────────

def _profiles_path(base):
    return Path(base) / 'system' / 'Profiles.json'


def users(base):
    """[{'user_id', 'name'}] in Ryujinx's order, [] when it never ran."""
    listed = _read_json(_profiles_path(base), {}).get('profiles') or []
    return [{'user_id': str(p.get('user_id') or '').lower(), 'name': p.get('name') or ''}
            for p in listed if isinstance(p, dict) and p.get('user_id')]


def current_user(base):
    """The user a game started without -p plays as."""
    last = str(_read_json(_profiles_path(base), {}).get('last_opened') or '').lower()
    if last and last in {u['user_id'] for u in users(base)}:
        return last
    return DEFAULT_USER


def add_user(base, name, user_id=None):
    """Add a user and return its id. Ryujinx must be closed: it rewrites the
    list from memory. The picture is the default user's, as every user needs
    one and games ask for it."""
    path = _profiles_path(base)
    data = _read_json(path, {})
    listed = data.get('profiles') or []
    if not listed:
        raise RyujinxError('Start Ryujinx once so it creates its user list')
    user_id = (user_id or secrets.token_hex(16)).lower()
    if any(str(p.get('user_id')).lower() == user_id for p in listed):
        return user_id
    # -p picks a user by name, so two may not share one. 32 bytes at most.
    taken = {p.get('name') for p in listed}
    base_name = (name or 'Player').strip() or 'Player'
    chosen, n = base_name.encode()[:32].decode(errors='ignore'), 2
    while chosen in taken:
        tail = f' {n}'
        chosen = base_name.encode()[:32 - len(tail)].decode(errors='ignore') + tail
        n += 1
    entry = dict(listed[0], user_id=user_id, name=chosen,
                 last_modified_timestamp=int(time.time()))
    data['profiles'] = listed + [entry]
    _write_json(path, data)
    return user_id


def launch_user_args(base, user_id):
    """['-p', name] to play as ``user_id``, or [] when a name can't say it."""
    listed = users(base)
    name = next((u['name'] for u in listed if u['user_id'] == user_id), None)
    if not name:
        return []
    first = next(u for u in listed if u['name'] == name)
    return ['-p', name] if first['user_id'] == user_id else []


# ── Saves ───────────────────────────────────────────────────────────────────

def read_extra_data(folder):
    """{'title_id', 'user_id', 'type'} of a save folder, or None."""
    for name in ('ExtraData0', 'ExtraData1'):
        try:
            with open(Path(folder) / name, 'rb') as fh:
                raw = fh.read(0x40)
        except OSError:
            continue
        if len(raw) < 0x40:
            continue
        title, high, low = struct.unpack_from('<QQQ', raw)
        if title:
            return {'title_id': f'{title:016X}', 'user_id': f'{high:016x}{low:016x}',
                    'type': raw[0x20]}
    return None


def save_folders(base, user_id):
    """{title_id: save folder} for one user. A game's save for the whole
    console counts when it keeps none per user."""
    return {title_id: next(iter(parts.values()))
            for title_id, parts in save_parts(base, user_id).items()}


def save_parts(base, user_id):
    """{title_id: {'account': folder, 'device': folder}}, those a game has: one
    user's saves and the ones the whole console shares."""
    found = {}
    try:
        folders = sorted(p for p in Path(base).joinpath(*SAVE_ROOT).iterdir()
                         if p.is_dir() and not p.is_symlink())
    except OSError:
        return {}
    for folder in folders:
        info = read_extra_data(folder)
        if not info or not title_ids.is_switch_title_id(info['title_id']):
            continue
        if info['type'] == _SAVE_ACCOUNT and info['user_id'] == user_id:
            found.setdefault(info['title_id'], {})['account'] = folder
        elif info['type'] == _SAVE_DEVICE:
            found.setdefault(info['title_id'], {}).setdefault('device', folder)
    return {t: {p: parts[p] for p in ('account', 'device') if p in parts}
            for t, parts in found.items()}


def committed_dir(folder):
    """The folder holding the save's data as the game last committed it.

    "1" is what the game was still writing; it counts only when "0" is gone,
    which is also how Ryujinx recovers."""
    folder = Path(folder)
    if not (folder / '0').is_dir() and (folder / '1').is_dir():
        return folder / '1'
    return folder / '0'


def restore_target(folder):
    """The folder a restored save goes into: always "0". A save left with only
    its working copy is recovered first, the way Ryujinx does it."""
    folder = Path(folder)
    target, working = folder / '0', folder / '1'
    if not target.is_dir() and working.is_dir():
        working.rename(target)
    return target


def settle_restored(committed):
    """Drop the working copy after a restore into "0"; Ryujinx makes it again
    from "0" the next time the save is opened."""
    working = Path(committed).with_name('1')
    if Path(committed).name == '0':
        shutil.rmtree(working, ignore_errors=True)


# ── Updates and DLC ─────────────────────────────────────────────────────────

def _game_file(base, base_id, name):
    return Path(base) / 'games' / str(base_id).lower() / name


def _updates(base, base_id):
    data = _read_json(_game_file(base, base_id, 'updates.json'), {})
    return {**data, 'selected': data.get('selected') or '',
            'paths': [p for p in data.get('paths') or [] if isinstance(p, str)]}


def update_paths(base, base_id):
    return _updates(base, base_id)['paths']


def selected_update(base, base_id):
    """Path of the update Ryujinx applies, or None for the game as released."""
    chosen = _updates(base, base_id)['selected']
    return chosen if chosen and Path(chosen).is_file() else None


def set_update(base, base_id, path=None):
    """Apply the update at ``path``, or none."""
    data = _updates(base, base_id)
    path = str(path) if path else ''
    if path and path not in data['paths']:
        data['paths'].append(path)
    data['selected'] = path
    _write_json(_game_file(base, base_id, 'updates.json'), data)


def _dlc(base, base_id):
    listed = _read_json(_game_file(base, base_id, 'dlc.json'), [])
    return [c for c in listed if isinstance(c, dict) and c.get('path')]


def dlc_containers(base, base_id):
    """{container path: enabled} -- on while any of its DLC is."""
    return {c['path']: any(n.get('is_enabled') for n in c.get('dlc_nca_list') or [])
            for c in _dlc(base, base_id)}


def set_dlc_enabled(base, base_id, path, enabled):
    """Returns False when Ryujinx doesn't list ``path``."""
    listed = _dlc(base, base_id)
    hit = [c for c in listed if c['path'] == str(path)]
    for container in hit:
        for nca in container.get('dlc_nca_list') or []:
            nca['is_enabled'] = bool(enabled)
    if hit:
        _write_json(_game_file(base, base_id, 'dlc.json'), listed)
    return bool(hit)


def _header_key(prod_keys):
    try:
        for line in Path(prod_keys).read_text(errors='replace').splitlines():
            name, sep, value = line.partition('=')
            if sep and name.strip().lower() == 'header_key':
                key = bytes.fromhex(value.strip())
                return key if len(key) == 32 else None
    except (OSError, TypeError, ValueError):
        pass
    return None


def _decrypt_sector(key, sector, data):
    """One 0x200 sector of an NCA header: AES-128-XTS, with the sector number
    big-endian where the standard has it little-endian."""
    from . import switch_nsz
    lib = switch_nsz._crypto()
    lib.EVP_aes_128_xts.restype = ctypes.c_void_p
    lib.EVP_DecryptInit_ex.argtypes = lib.EVP_EncryptInit_ex.argtypes
    lib.EVP_DecryptUpdate.argtypes = lib.EVP_EncryptUpdate.argtypes
    out, length = ctypes.create_string_buffer(len(data) + 16), ctypes.c_int(0)
    ctx = lib.EVP_CIPHER_CTX_new()
    try:
        if not (lib.EVP_DecryptInit_ex(ctx, lib.EVP_aes_128_xts(), None, key,
                                       sector.to_bytes(16, 'big'))
                and lib.EVP_DecryptUpdate(ctx, out, ctypes.byref(length), data, len(data))):
            raise RyujinxError('could not decrypt an NCA header')
    finally:
        lib.EVP_CIPHER_CTX_free(ctx)
    return out.raw[:length.value]


_PUBLIC_DATA = 5


def dlc_ncas(container, prod_keys):
    """[(path inside the container, title id)] of the DLC data in an NSP/XCI."""
    from . import switch_content
    key = _header_key(prod_keys)
    if key is None:
        raise RyujinxError('prod.keys is needed to read a DLC')
    out = []
    members = switch_content.container_members(container)
    with open(container, 'rb') as fh:
        for name, offset, size in members:
            if not name.lower().endswith('.nca') or size < 0x400:
                continue
            fh.seek(offset + 0x200)
            header = _decrypt_sector(key, 1, fh.read(0x200))
            if header[:3] != b'NCA':
                raise RyujinxError(f'prod.keys cannot read {Path(container).name}')
            if header[5] == _PUBLIC_DATA:
                out.append((f'/{name}', struct.unpack_from('<Q', header, 0x10)[0]))
    return out


def _within(path, folder):
    return Path(folder) in Path(path).parents


def register_add_ons(base, base_id, records, folder, prod_keys=None):
    """Make Ryujinx's lists for one game match the updates/DLC folder.

    ``records`` are the game's containers in ``folder``: {'path', 'kind',
    'version'}. New files are added, files gone from the folder are dropped,
    and whatever the user chose or added in Ryujinx itself is kept. A new
    update is applied when it is newer than the one in use, unless the user
    chose to play without updates.
    """
    # Updates
    data = _updates(base, base_id)
    before = json.dumps(data, sort_keys=True)
    versions = {str(r['path']): r.get('version') or 0
                for r in records if r.get('kind') == 'update'}
    played_without = bool(data['paths']) and not data['selected']
    known = set(data['paths'])
    data['paths'] = [p for p in data['paths'] if p in versions
                     or not (_within(p, folder) and not Path(p).is_file())]
    if data['selected'] and data['selected'] not in data['paths']:
        data['selected'] = ''
    for path in versions:
        if path not in data['paths']:
            data['paths'].append(path)
    fresh = [p for p in versions if p not in known]
    if versions and not played_without:
        newest = max(versions, key=versions.get)
        if not data['selected']:
            data['selected'] = newest
        elif (fresh and newest in fresh
              and versions[newest] > versions.get(data['selected'], versions[newest])):
            data['selected'] = newest
    if json.dumps(data, sort_keys=True) != before:
        _write_json(_game_file(base, base_id, 'updates.json'), data)

    # DLC
    listed = _dlc(base, base_id)
    kept = [c for c in listed if not (_within(c['path'], folder)
                                      and not Path(c['path']).is_file())]
    have = {c['path'] for c in kept}
    added = False
    for record in records:
        path = str(record['path'])
        if record.get('kind') != 'dlc' or path in have:
            continue
        try:
            ncas = dlc_ncas(path, prod_keys)
        except Exception as e:
            log.warning("could not add %s to Ryujinx: %s", Path(path).name, e)
            continue
        if ncas:
            kept.append({'path': path, 'dlc_nca_list': [
                {'path': inner, 'title_id': title, 'is_enabled': True}
                for inner, title in ncas]})
            added = True
    if added or len(kept) != len(listed):
        _write_json(_game_file(base, base_id, 'dlc.json'), kept)


def _identities(folder, prod_keys):
    """The updates and DLC in ``folder``: [{'path','kind','base_id','version'}].

    Reading a container takes a moment, so answers are kept per file until its
    size or date changes."""
    from .paths import machine_cache_dir
    cache_file = machine_cache_dir() / 'switch_content' / 'identities.json'
    cache, fresh, out = _read_json(cache_file, {}), {}, []
    try:
        files = sorted(p for p in Path(folder).iterdir()
                       if p.is_file() and p.suffix.lower() in ('.nsp', '.xci'))
    except OSError:
        return []
    for path in files:
        stat = path.stat()
        # Without keys the name answers; look again once there are some.
        stamp = [stat.st_mtime_ns, stat.st_size, bool(prod_keys)]
        entry = cache.get(str(path))
        if not entry or entry.get('stamp') != stamp:
            info = title_ids.switch_content(path, prod_keys=prod_keys) or {}
            entry = {'stamp': stamp, 'kind': info.get('kind'),
                     'base_id': info.get('base_id'), 'version': info.get('version')}
        fresh[str(path)] = entry
        if entry['kind'] in ('update', 'dlc') and entry['base_id']:
            out.append({'path': path, 'kind': entry['kind'],
                        'base_id': str(entry['base_id']).upper(),
                        'version': entry['version']})
    if fresh != cache:
        try:
            _write_json(cache_file, fresh)
        except OSError as e:
            log.debug("could not keep add-on identities: %s", e)
    return out


def refresh_add_ons(base, folder, prod_keys=None):
    """register_add_ons for every game with something in ``folder``, and for
    those Ryujinx already lists something for."""
    games = {}
    for record in _identities(folder, prod_keys):
        games.setdefault(record['base_id'], []).append(record)
    try:
        for entry in (Path(base) / 'games').iterdir():
            if title_ids.is_switch_title_id(entry.name) and (
                    (entry / 'updates.json').is_file() or (entry / 'dlc.json').is_file()):
                games.setdefault(entry.name.upper(), [])
    except OSError:
        pass
    for base_id, records in games.items():
        try:
            register_add_ons(base, base_id, records, folder, prod_keys)
        except OSError as e:
            log.warning("could not update Ryujinx's add-ons for %s: %s", base_id, e)


# ── Mods ────────────────────────────────────────────────────────────────────

def keyboard_only(base):
    """Whether no controller is set up in Ryujinx, which starts with only the
    keyboard mapped. False when its settings can't be read."""
    pads = _read_json(Path(base) / 'Config.json', {}).get('input_config')
    if not isinstance(pads, list):
        return False
    return all('keyboard' in str((p or {}).get('backend', '')).lower()
               for p in pads if isinstance(p, dict))


def mods_root(base):
    return Path(base) / 'mods' / 'contents'


def sdmc_root(base):
    return Path(base) / 'sdcard'


def mods_folder(base, base_id):
    """The game's mod folder, or None. Ryujinx matches its name without regard
    to case and uses only the first one that fits."""
    try:
        for entry in mods_root(base).iterdir():
            if entry.is_dir() and entry.name.lower() == str(base_id).lower():
                return entry
    except OSError:
        pass
    return None


def mods_for(base, base_id):
    """[{'name', 'enabled'}] for each mod folder of a game."""
    folder = mods_folder(base, base_id)
    if folder is None:
        return []
    listed = _read_json(_game_file(base, base_id, 'mods.json'), {}).get('mods') or []
    off = {m.get('path') for m in listed if m.get('enabled') is False}
    return [{'name': d.name, 'enabled': str(d) not in off}
            for d in sorted(folder.iterdir())
            if d.is_dir() and not d.name.startswith('.')]


def set_mod_enabled(base, base_id, name, enabled):
    """Returns 'ok', or 'failed' when there is no such mod."""
    folder = mods_folder(base, base_id)
    if folder is None or not name or Path(name).name != name or not (folder / name).is_dir():
        return 'failed'
    path = _game_file(base, base_id, 'mods.json')
    data = _read_json(path, {})
    target = str(folder / name)
    mods = [m for m in data.get('mods') or [] if m.get('path') != target]
    mods.append({'name': name, 'path': target, 'enabled': bool(enabled)})
    data['mods'] = mods
    _write_json(path, data)
    return 'ok'
