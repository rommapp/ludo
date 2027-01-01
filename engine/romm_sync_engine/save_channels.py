"""Save sync through RomM's channel and snapshot API.

RomM is replacing free-text save slots with channels: one playthrough of one
ROM *file*, whose history is a chain of immutable snapshots. A device holds
one snapshot per channel (the one it plays from), and every push names the
current it expects. A push that loses a race to another device is kept as a
branch and answered 409, so nothing is overwritten and the device asks the
user. Design: rommapp/romm#5175, implementation: rommapp/romm#5198. Argosy
ships the reference client (data/sync/snapshot/).

Servers that speak it say so in /api/heartbeat (SAVE_SYNC.SNAPSHOTS). Older
servers keep the negotiate/session path in sync_core.

This module is the part that doesn't need the rest of the engine: the decide
table, which ROM file a save belongs to, what each channel's device state is,
and the HTTP calls. Wiring into AutoSyncManager lives in sync_core.
"""

import contextlib
import datetime
import json
import logging
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional
from urllib.parse import urljoin

DEFAULT_CHANNEL = 'default'


def snapshots_supported(heartbeat):
    """True when a /api/heartbeat body advertises the snapshot API.

    The PR drafts sent SAVE_SYNC.SNAPSHOTS; 5.5.0-beta.1 shipped without it and
    reports only the snapshot limits, so either one counts."""
    save_sync = (heartbeat or {}).get('SAVE_SYNC') or {}
    return bool(save_sync.get('SNAPSHOTS')
                or 'SNAPSHOT_RETENTION' in save_sync)


# ── Decide ────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class SaveHashes:
    """A save's hashes. ``identity`` leaves out clock members, so the same
    progress with a ticked RTC compares equal. For a native save Ludo can't
    split, both are the content hash."""
    content: str
    identity: str

    def same_save_as(self, other):
        # Equal bytes are the same save even when a server names no identity.
        return other is not None and (self.identity == other.identity
                                      or self.content == other.content)


@dataclass(frozen=True)
class SnapshotPoint:
    """A snapshot as the decide table sees it. ``by_choice`` marks a held
    snapshot the user restored on purpose: kept while clean, and pushed on
    top of the current once played on, instead of reading as a conflict."""
    id: int
    save: Optional[SaveHashes]
    by_choice: bool = False


@dataclass(frozen=True)
class Action:
    """What to do for one channel.

    kind: 'nothing' | 'push' | 'download' | 'adopt' | 'conflict'.
    For 'push', expected_current_id is what the manifest expects (None for an
    empty channel) and parent_id what it builds on. For the others,
    snapshot_id is the server's current.
    """
    kind: str
    snapshot_id: Optional[int] = None
    expected_current_id: Optional[int] = None
    parent_id: Optional[int] = None


def decide(held, current, local, states_dirty=False):
    """The decide table from the design, for one channel.

    held: the SnapshotPoint this device last pushed or applied, or None.
    current: the channel's current SnapshotPoint on the server, or None.
    local: SaveHashes of the save on disk now, or None.
    states_dirty: a state on disk differs from the held snapshot's bank, so
    there is progress to push even when the save itself is unchanged.

    A missing local save never reads as a change, so a cleared save folder
    is refilled from the server rather than pushed as empty. Mirrors Argosy's
    SnapshotDecision so the two clients agree on every case.
    """
    if current is None:
        if local is not None:
            return Action('push', expected_current_id=None,
                          parent_id=held.id if held else None)
        return Action('nothing')
    if held is None:
        if local is None:
            return Action('download', snapshot_id=current.id)
        if local.same_save_as(current.save):
            return Action('adopt', snapshot_id=current.id)
        return Action('conflict', snapshot_id=current.id)
    dirty = local is not None and (states_dirty or not local.same_save_as(held.save))
    if held.id == current.id or held.by_choice:
        if dirty:
            return Action('push', expected_current_id=current.id,
                          parent_id=held.id)
        return Action('nothing')
    if dirty:
        return Action('conflict', snapshot_id=current.id)
    return Action('download', snapshot_id=current.id)


# ── Which file ────────────────────────────────────────────────────────────

# Files an emulator boots that only point at the data beside them.
LOADER_EXTS = ('.m3u', '.cue', '.gdi', '.ccd', '.mds')


def rom_file_for_save(files, save_stem, prefer_loader=False):
    """The RomM file entry a save belongs to, or None.

    A channel is keyed to one file, not the ROM entry, so a revision and a
    translation never share saves. RetroArch names a save after the content
    it booted, so match the save's stem against each file's stem. A ROM of
    one file owns every save filed under it. A disc set saves under its
    .m3u, which is one of its files too. Anything else is ambiguous and
    stays on the legacy path.

    A .cue and its .bin share a stem, and RomM and Argosy key the channel to
    the sheet. ``prefer_loader`` does too; without it the first listed wins,
    which is what platforms with channels already in use were keyed by.
    """
    files = [f for f in (files or []) if f.get('id') is not None]
    if not files:
        return None
    stem = (save_stem or '').lower()
    same = [f for f in files if Path(f.get('file_name') or '').stem.lower() == stem]
    if same:
        loaders = [f for f in same
                   if Path(f['file_name']).suffix.lower() in LOADER_EXTS]
        return (loaders if prefer_loader and loaders else same)[0]
    if len(files) == 1:
        return files[0]
    m3u = [f for f in files if (f.get('file_name') or '').lower().endswith('.m3u')]
    if len(m3u) == 1:
        return m3u[0]
    return None


def rom_file_for_game(files, launched_stem=None):
    """The RomM file entry a packed save's channel is keyed to, or None.

    A packed save is named after the game's own id, not a file, so the key is
    the file the game boots: ``launched_stem`` when RomM lists it, else a disc
    sheet, else the first game file by name. RomM (sync_file) and Argosy pick
    the same way; RomM counts no .m3u as a sheet, so neither does this.
    """
    files = sorted((f for f in (files or [])
                    if f.get('id') is not None and not f.get('missing_from_fs')
                    and str(f.get('category') or 'game').lower() == 'game'),
                   key=lambda f: str(f.get('file_name') or '').lower())
    sheets = lambda fs: [f for f in fs if Path(f.get('file_name') or '').suffix.lower()
                         in ('.cue', '.gdi', '.ccd', '.mds', '.toc')]
    stem = (launched_stem or '').lower()
    launched = [f for f in files if stem and Path(f.get('file_name') or '').stem.lower() == stem]
    return next(iter(sheets(launched) or launched or sheets(files) or files), None)


# ── Device state ──────────────────────────────────────────────────────────

@dataclass
class ChannelState:
    """What this device knows about its channel on one ROM file."""
    channel_id: Optional[str] = None
    label: str = DEFAULT_CHANNEL
    held_snapshot_id: Optional[int] = None
    held_content_hash: Optional[str] = None
    held_identity_hash: Optional[str] = None
    by_choice: bool = False
    # The held snapshot's states bank, {core: {slot: content_hash}}: what
    # tells a state played on here from one that is already on the server.
    # None for an entry held before states were banked: unknown, not empty.
    held_states: Optional[dict] = None
    # Which emulator plays from the held snapshot, where a platform has two that
    # keep their saves apart, and {emulator: what the other one held}. None for
    # an entry held before this was kept.
    place: Optional[str] = None
    elsewhere: Optional[dict] = None

    def held_point(self):
        if self.held_snapshot_id is None:
            return None
        save = None
        if self.held_identity_hash:
            save = SaveHashes(self.held_content_hash or self.held_identity_hash,
                              self.held_identity_hash)
        return SnapshotPoint(self.held_snapshot_id, save, self.by_choice)


class ChannelStore:
    """ChannelState per rom_file_id, persisted as one JSON file.

    The server also records what each device holds, but keeping it locally
    is what lets the decide table run offline and tell "I played on an old
    save" from "someone else pushed".
    """

    def __init__(self, path):
        self.path = Path(path)
        self._states = {}
        self._places = {}
        self._load()

    def _load(self):
        try:
            if self.path.exists():
                raw = json.loads(self.path.read_text()) or {}
                fields = ChannelState.__dataclass_fields__
                self._states = {
                    int(k): ChannelState(**{f: v for f, v in s.items() if f in fields})
                    for k, s in raw.items()
                }
        except Exception as e:
            logging.debug(f"Could not load save channel state: {e}")
            self._states = {}

    def _save(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(self.path.suffix + '.tmp')
            tmp.write_text(json.dumps(
                {str(k): s.__dict__ for k, s in self._states.items()}, indent=2))
            tmp.replace(self.path)
        except Exception as e:
            logging.debug(f"Could not persist save channel state: {e}")

    def get(self, rom_file_id):
        return self._states.get(int(rom_file_id))

    def at(self, rom_file_id, place):
        """Say which emulator's save the next calls are about.

        Each has a save folder of its own, so each holds a snapshot of its own.
        With one between them, the old save in the folder of the emulator just
        switched to would read as progress on what the other one last synced,
        and be pushed over it.
        """
        key = int(rom_file_id)
        self._places[key] = place
        state = self._states.get(key)
        if state is None or state.place == place:
            return
        if state.place is None:
            state.place = place
        else:
            others = dict(state.elsewhere or {})
            others[state.place] = {f: v for f, v in state.__dict__.items()
                                   if f not in ('place', 'elsewhere')}
            back = others.pop(place, None) or {}
            if back.get('channel_id') != state.channel_id:
                back = {'channel_id': state.channel_id, 'label': state.label}
            self._states[key] = ChannelState(**back, place=place, elsewhere=others)
        self._save()

    def hold(self, rom_file_id, channel_id, label, snapshot, by_choice=False):
        """Record that this device now plays from ``snapshot`` (a snapshot
        dict as the server returns it)."""
        save = (snapshot or {}).get('save') or {}
        before = self._states.get(int(rom_file_id))
        self._states[int(rom_file_id)] = ChannelState(
            channel_id=channel_id,
            label=label,
            held_snapshot_id=(snapshot or {}).get('id'),
            held_content_hash=save.get('content_hash'),
            held_identity_hash=save.get('identity_hash') or save.get('content_hash'),
            by_choice=by_choice,
            held_states=bank_of(snapshot),
            place=self._places.get(int(rom_file_id), before.place if before else None),
            elsewhere=before.elsewhere if before else None,
        )
        self._save()

    def forget(self, rom_file_id):
        if self._states.pop(int(rom_file_id), None) is not None:
            self._save()


def snapshot_point(snapshot):
    """A server snapshot dict as a SnapshotPoint, or None."""
    if not snapshot or snapshot.get('id') is None:
        return None
    save = snapshot.get('save')
    hashes = None
    if save and (save.get('identity_hash') or save.get('content_hash')):
        hashes = SaveHashes(save.get('content_hash') or save['identity_hash'],
                            save.get('identity_hash') or save['content_hash'])
    return SnapshotPoint(int(snapshot['id']), hashes)


def _when(value):
    try:
        t = datetime.datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=datetime.timezone.utc)


def channel_of(snapshot):
    return (snapshot or {}).get('channel_id') or ((snapshot or {}).get('channel') or {}).get('id')


def is_older_version(saves, snapshots, content_hash, current):
    """Is ``content_hash`` a save its channel held before the snapshot
    ``current``? The rule RomM's own negotiate follows.

    ``saves`` are the game's as the ROM detail lists them, which is where the
    ones from before channels are. They don't say which lost a race and were
    kept as a branch, still waiting for the user; ``snapshots`` do.
    """
    channel, pushed = channel_of(current), _when((current or {}).get('created_at'))
    if not channel or not pushed or not content_hash or not (current.get('save') or {}):
        return False
    if any(s.get('kind') == 'branch'
           and (s.get('save') or {}).get('content_hash') == content_hash
           for s in snapshots):
        return False
    for save in saves:
        if (save.get('content_hash') == content_hash
                and save.get('channel_id') in (None, channel)):
            times = [_when(save.get(k)) for k in ('created_at', 'updated_at') if save.get(k)]
            if times and None not in times and max(times) < pushed:
                return True
    return False


def pick_channel(channels, state):
    """The channel this device syncs a file through, or None to create one.

    The one it already follows, else the one labelled 'default' (where
    legacy autosave uploads land), else the most recently pushed.
    """
    channels = list(channels or [])
    if state and state.channel_id:
        for c in channels:
            if c.get('id') == state.channel_id:
                return c
    for c in channels:
        if c.get('label') == DEFAULT_CHANNEL and c.get('is_own', True):
            return c
    own = [c for c in channels if c.get('is_own', True)]
    if not own:
        return None
    return max(own, key=lambda c: ((c.get('current') or {}).get('created_at') or ''))


# ── HTTP ──────────────────────────────────────────────────────────────────

@dataclass
class PushResult:
    """Outcome of POST /api/snapshots.

    kind: 'written' (201 new current), 'unchanged' (200), 'branched' (409,
    another device moved the channel; snapshot is the branch, current the
    server's), 'hardcore_downgrade', 'offline' or 'failed'.
    """
    kind: str
    snapshot: Optional[dict] = None
    current: Optional[dict] = None
    reason: str = ''
    status: Optional[int] = None


@dataclass
class SaveUnit:
    """A save as it travels in a push."""
    data: bytes
    name: str
    content_hash: str
    identity_hash: str
    shape: str = 'SINGLE'
    format: str = 'native'


# ── States ────────────────────────────────────────────────────────────────
#
# A snapshot carries a states bank beside its save: {core: {slot: hash}}.
# Keys match Argosy's, so the two clients share states: the core is the
# libretro library name without "_libretro" ("mgba", "mednafen_psx_hw"), the
# slot "auto" for RetroArch's .state.auto, else the slot number as text
# ("0" is the bare .state). A core the manifest lists replaces the parent's
# bank for that core and a slot left out of it is deleted, so a push always
# lists the current bank's slots too (merged_bank): a state is never dropped
# because this device doesn't have it.

AUTO_SLOT = 'auto'


@dataclass(frozen=True)
class StatePart:
    """One state file on disk, as a bank slot."""
    slot: str
    path: Path
    content_hash: str
    screenshot: Optional[Path] = None


@dataclass(frozen=True)
class LocalStates:
    """The states on disk for one game, under the core that wrote them."""
    core: str
    parts: tuple = ()
    # Where RetroArch reads this core's states for the game, and the name a
    # new slot is written under, so a download lands beside the others.
    folder: Optional[Path] = None
    stem: str = ''

    def bank(self):
        return {p.slot: p.content_hash for p in self.parts}


def state_slot(suffix):
    """Bank slot for a state file's suffix after the game's stem
    ('.state1' -> '1'), or None for anything that isn't a state."""
    s = (suffix or '').lower()
    if s == '.state':
        return '0'
    if s == '.state.auto':
        return AUTO_SLOT
    if s.startswith('.state') and s[6:].isdigit():
        return str(int(s[6:]))
    return None


def state_suffix(slot):
    """The file suffix RetroArch writes a bank slot under, or None."""
    if slot == AUTO_SLOT:
        return '.state.auto'
    if isinstance(slot, str) and slot.isdigit():
        return '.state' if int(slot) == 0 else f'.state{int(slot)}'
    return None


def bank_of(snapshot):
    """A snapshot dict's states as {core: {slot: content_hash}}."""
    out = {}
    for core, slots in ((snapshot or {}).get('states') or {}).items():
        hashes = {slot: (st or {}).get('content_hash') for slot, st in (slots or {}).items()}
        hashes = {k: v for k, v in hashes.items() if v}
        if hashes:
            out[core] = hashes
    return out


def states_dirty(held_bank, local):
    """True when a state on disk isn't the one the held bank has. A slot
    missing on disk is not a change: it is refilled, never pushed as gone."""
    if not local or not local.parts:
        return False
    held = (held_bank or {}).get(local.core) or {}
    return any(held.get(p.slot) != p.content_hash for p in local.parts)


def merged_bank(current_bank, local):
    """The manifest's slots for ``local.core``: the current snapshot's,
    with this device's states on top."""
    slots = dict((current_bank or {}).get(local.core) or {})
    slots.update(local.bank())
    return slots


class SnapshotApi:
    """The channel and snapshot routes, over a RomMClient's session.

    The server takes the device from a client token bound to one. A password
    session has none, so ``device_id`` names Ludo's registered device on the
    routes that hold or push.
    """

    PARENT_NOT_FOUND = 'Parent snapshot not found'

    def __init__(self, client, device_id=None):
        self.client = client
        self.device_id = device_id

    def _device_params(self):
        return [('device_id', self.device_id)] if self.device_id else []

    def _url(self, path):
        return urljoin(self.client.base_url, path)

    def list_channels(self, rom_file_ids):
        """Your channels on these files, each with its current snapshot.
        None on failure, so callers can tell "none" from "couldn't ask"."""
        try:
            r = self.client.session.get(
                self._url('/api/channels'),
                params=[('rom_file_id', int(i)) for i in rom_file_ids]
                + self._device_params(),
                timeout=20)
            if r.status_code == 200:
                return r.json() or []
            logging.warning(f"List channels failed: HTTP {r.status_code}: {r.text[:200]}")
        except Exception as e:
            logging.warning(f"Error listing channels: {e}")
        return None

    HISTORY_PAGE = 100  # the most RomM lists at once

    def channel_history(self, channel_id):
        """Every snapshot of a channel, or None if not all could be read."""
        found = []
        try:
            for _page in range(5):
                params = [('channel_id', channel_id), ('limit', self.HISTORY_PAGE)]
                if found:
                    params.append(('cursor', found[-1]['id']))
                r = self.client.session.get(self._url('/api/snapshots'), params=params,
                                            timeout=20)
                if r.status_code != 200:
                    logging.warning(f"Channel history failed: HTTP {r.status_code}: {r.text[:200]}")
                    return None
                page = r.json() or []
                found += page
                if len(page) < self.HISTORY_PAGE:
                    return found
        except Exception as e:
            logging.warning(f"Error listing channel {channel_id}: {e}")
        return None

    def save_content(self, save_id):
        """A save's stored bytes, or None."""
        try:
            r = self.client.session.get(
                self._url(f'/api/saves/{int(save_id)}/content'), timeout=120)
            if r.status_code == 200:
                return r.content
            logging.warning(f"Save {save_id} content failed: HTTP {r.status_code}")
        except Exception as e:
            logging.warning(f"Error fetching save {save_id}: {e}")
        return None

    def download(self, download_path):
        """The bytes behind a snapshot's ``download_path`` (a state or its
        screenshot), or None."""
        try:
            r = self.client.session.get(self._url(download_path), timeout=120)
            if r.status_code == 200:
                return r.content
            logging.warning(f"Download {download_path} failed: HTTP {r.status_code}")
        except Exception as e:
            logging.warning(f"Error downloading {download_path}: {e}")
        return None

    def get_snapshot(self, snapshot_id, hold=False):
        """One snapshot. ``hold`` tells the server this device now plays
        from it; a plain fetch for browsing history holds nothing."""
        try:
            r = self.client.session.get(
                self._url(f'/api/snapshots/{int(snapshot_id)}'),
                params=[('hold', 'true')] + self._device_params() if hold else None,
                timeout=20)
            if r.status_code == 200:
                return r.json()
            logging.warning(f"Get snapshot {snapshot_id} failed: HTTP {r.status_code}")
        except Exception as e:
            logging.warning(f"Error fetching snapshot {snapshot_id}: {e}")
        return None

    def push(self, manifest, save=None, screenshot=None, server_has_save=False,
             states=None, server_state_hashes=()):
        """POST /api/snapshots, retrying once the two ways the design allows:
        a 400 naming parts the server lacks is re-sent with them, and a 404
        for a pruned parent is re-sent without the parent.

        ``states`` (LocalStates) go up only where the server lacks their
        bytes: ``server_state_hashes`` are hashes it already holds, and the
        server names any other it needs."""
        known = set(server_state_hashes or ())
        parts = [p for p in (states.parts if states else ()) if p.content_hash not in known]
        core = states.core if states else None
        result, retry = self._send(manifest, None if server_has_save else save,
                                   screenshot, core, parts)
        if retry is None:
            return result
        missing, retry_manifest = retry
        send_save = save if (not server_has_save or 'save' in missing) else None
        resend = [p for p in (states.parts if states else ())
                  if p in parts or f'state:{core}:{p.slot}' in missing]
        result, _ = self._send(retry_manifest or manifest, send_save, screenshot,
                               core, resend)
        return result

    def _send(self, manifest, save, screenshot, core=None, state_parts=()):
        files = [('manifest', (None, json.dumps(manifest), 'application/json'))]
        if save is not None:
            files.append(('save', (save.name, save.data, 'application/octet-stream')))
        if screenshot is not None and Path(screenshot).is_file():
            files.append(('save_screenshot', (Path(screenshot).name,
                                              Path(screenshot).read_bytes(), 'image/png')))
        for part in state_parts:
            key = f'state:{core}:{part.slot}'
            try:
                files.append((key, (part.path.name, part.path.read_bytes(),
                                    'application/octet-stream')))
            except OSError as e:
                logging.warning(f"State {part.path.name} unreadable, not sent: {e}")
                continue
            if part.screenshot is not None and Path(part.screenshot).is_file():
                files.append((key + ':screenshot', (Path(part.screenshot).name,
                                                    Path(part.screenshot).read_bytes(),
                                                    'image/png')))
        try:
            r = self.client.session.post(self._url('/api/snapshots'), files=files,
                                         params=self._device_params(), timeout=120)
        except Exception as e:
            return PushResult('offline', reason=str(e)), None
        return self._read_push(r.status_code, _json_or_none(r), r.text, manifest)

    @classmethod
    def _read_push(cls, status, body, text, manifest):
        """(PushResult, retry) for one response; retry is (missing parts,
        replacement manifest or None) when the push should be re-sent."""
        if status == 201:
            return PushResult('written', snapshot=body, status=status), None
        if status == 200:
            return PushResult('unchanged', snapshot=body, status=status), None
        body = body if isinstance(body, dict) else {}
        detail = body.get('detail')
        if status == 409:
            if body.get('hardcore_downgrade') or (isinstance(detail, dict) and detail.get('hardcore_downgrade')):
                return PushResult('hardcore_downgrade', status=status), None
            return PushResult('branched', snapshot=body.get('branch'),
                              current=body.get('current'),
                              reason=body.get('reason') or '', status=status), None
        if status == 400 and body.get('missing'):
            return (PushResult('failed', reason=f"missing {body['missing']}", status=status),
                    (set(body['missing']), None))
        if status == 404 and detail == cls.PARENT_NOT_FOUND and 'parent_snapshot_id' in manifest:
            retry = {k: v for k, v in manifest.items() if k != 'parent_snapshot_id'}
            return PushResult('failed', reason=detail, status=status), (set(), retry)
        return PushResult('failed', reason=f"HTTP {status}: {(text or '')[:200]}",
                          status=status), None


def _json_or_none(response):
    try:
        return response.json()
    except Exception:
        return None


def build_manifest(rom_file_id, channel, action, save=None, emulator=None,
                   core=None, is_hardcore=False, label=None,
                   approve_hardcore_downgrade=False, states=None,
                   current_bank=None):
    """The ``manifest`` part for a push decided by :func:`decide`.

    channel: the server's channel dict, or None to create one named ``label``.
    ``states`` (LocalStates) lists that core's slots, merged over
    ``current_bank`` so no slot is dropped; other cores, and every core when
    ``states`` is None, carry over from the parent. A hardcore snapshot
    holds no states, so none are sent for one.
    """
    m = {'rom_file_id': int(rom_file_id), 'is_hardcore': bool(is_hardcore)}
    if channel and channel.get('id'):
        m['channel_id'] = channel['id']
    else:
        m['label'] = label or DEFAULT_CHANNEL
    m['expected_current_id'] = action.expected_current_id
    if action.parent_id is not None:
        m['parent_snapshot_id'] = action.parent_id
    if save is not None:
        m['save'] = {'hash': save.content_hash, 'shape': save.shape, 'format': save.format}
    if emulator:
        m['emulator'] = emulator
    if core:
        m['core'] = core
    if approve_hardcore_downgrade:
        m['approve_hardcore_downgrade'] = True
    if states is not None and states.parts and not is_hardcore:
        m['states'] = {states.core: merged_bank(current_bank, states)}
    return m


# ── One save, end to end ──────────────────────────────────────────────────

@dataclass
class ChannelOutcome:
    """What syncing one save through its channel came to.

    kind:
      'up_to_date'  nothing to do, or the server already had these bytes
      'pushed'      the local save is the channel's new current
      'adopted'     the local save already matched the current; now held
      'download'    the caller should write ``snapshot``'s save locally and
                    then call ChannelSync.finish_download; ``backup`` says the
                    local copy holds work the server lacks and must be kept
      'conflict'    left for the user (the chooser said 'skip')
      'hardcore'    a softcore save would replace a hardcore current; skipped
      'rejected'    the server refused the file itself (413 too large, 422
                    unreadable or not this game's); retrying won't help
      'no_channel'  nothing pushed yet, and the caller asked not to start it
      'offline'     the server couldn't be reached
      'failed'      anything else; ``reason`` says what
    """
    kind: str
    snapshot: Optional[dict] = None
    channel: Optional[dict] = None
    backup: bool = False
    reason: str = ''


class ChannelSync:
    """Runs the design's flow for one save: list, decide, push or download.

    Writing files stays with the caller, which knows where the emulator
    reads them; this only says what to write and records what the device
    holds once it has. ``choose(current_snapshot)`` settles a conflict with
    'local', 'server' or 'skip'. ``uploading()``, when given, is a context
    manager held only while bytes go up, for the caller's activity indicator.
    """

    REJECTED_STATUSES = (413, 422)

    def __init__(self, api, store):
        self.api = api
        self.store = store
        self._uploading = contextlib.nullcontext
        self._local_states = None
        self._ahead = threading.local()

    def _looked_up(self):
        """{file id: its channels} from look_up. This thread's only."""
        return self._ahead.__dict__.setdefault('channels', {})

    def look_up(self, rom_file_ids):
        """Ask about many files at once, for the sync() of each that follows:
        most have nothing to do, and a request each took seconds in all."""
        ahead = self._looked_up()
        ahead.clear()
        ids = list(dict.fromkeys(int(i) for i in rom_file_ids))
        for start in range(0, len(ids) if len(ids) > 1 else 0, 50):
            batch = ids[start:start + 50]
            channels = self.api.list_channels(batch)
            if channels is None:
                continue  # one file that is gone fails them all: each by itself
            # A channel two copies share can name one that wasn't asked for, so
            # which file it answers is unclear. A file whose held channel is
            # here needs no more than that one; the others ask by themselves.
            shared = any(c.get('rom_file_id') not in batch for c in channels)
            for i in batch:
                if not shared:
                    ahead[i] = [c for c in channels if c['rom_file_id'] == i]
                    continue
                held = self.store.get(i)
                mine = [c for c in channels if held and held.channel_id
                        and c.get('id') == held.channel_id]
                if mine:
                    ahead[i] = mine

    def sync(self, rom_file_id, local, load_unit, emulator=None, core=None,
             choose=None, uploading=None, states=None, start_channel=True):
        """local: SaveHashes of the save on disk, or None. load_unit: a
        callable returning the SaveUnit to push, called only when pushing.
        states: the LocalStates to bank with the save, or None to leave the
        snapshot's states as they are. start_channel False answers
        'no_channel' instead of making the first push to an empty channel,
        for a save the older path may hold a newer copy of."""
        self._uploading = uploading or contextlib.nullcontext
        self._local_states = states
        looked = self._looked_up().pop(rom_file_id, None)
        channels = looked if looked is not None else self.api.list_channels([rom_file_id])
        if channels is None:
            return ChannelOutcome('offline')
        state = self.store.get(rom_file_id)
        channel = pick_channel(channels, state)
        held = None
        if state and channel and state.channel_id == channel.get('id'):
            held = state.held_point()
        current_snap = (channel or {}).get('current')
        moved = held is not None and states_dirty(state.held_states, states)
        if moved and state.held_states is None:
            # Held before states were banked, so nothing says which local
            # state is new. Bank them only while the channel hasn't moved;
            # once it has, take the download rather than invent a conflict.
            moved = held.id == (current_snap or {}).get('id')
        action = decide(held, snapshot_point(current_snap), local, states_dirty=moved)
        logging.info(f"[CHANNELS] file={rom_file_id} channel="
                     f"{(channel or {}).get('label')}/{(channel or {}).get('id')} "
                     f"held={held.id if held else None} "
                     f"current={(current_snap or {}).get('id')} "
                     f"states={len(states.parts) if states else 0}"
                     f"{' (changed)' if moved else ''} -> {action.kind}")

        if looked is not None and action.kind != 'nothing':
            # Asked a while ago, for many files: ask again before acting on it.
            return self.sync(rom_file_id, local, load_unit, emulator, core,
                             choose, uploading, states, start_channel)
        if action.kind == 'nothing':
            # The held snapshot rides along only when it is the current one,
            # whose states the channel lists: the caller refills from it.
            in_step = held is not None and held.id == (current_snap or {}).get('id')
            return ChannelOutcome('up_to_date', channel=channel,
                                  snapshot=current_snap if in_step else None)
        if action.kind == 'adopt':
            snap = self.api.get_snapshot(action.snapshot_id, hold=True) or current_snap
            self.store.hold(rom_file_id, channel['id'], channel.get('label'), snap)
            return ChannelOutcome('adopted', snapshot=snap, channel=channel)
        if action.kind == 'download':
            return ChannelOutcome('download', snapshot=current_snap, channel=channel)
        if action.kind == 'push':
            if current_snap is None and not start_channel:
                return ChannelOutcome('no_channel', channel=channel)
            return self._push(rom_file_id, channel, action, load_unit, emulator,
                              core, choose, current_snap)
        return self._settle(rom_file_id, channel, current_snap, held, load_unit,
                            emulator, core, choose)

    def _settle(self, rom_file_id, channel, current_snap, held, load_unit,
                emulator, core, choose):
        """Both sides moved: keep the local save on top of the current, take
        the server's, or leave both for the user."""
        # Nothing held (new here, or synced before channels): that both sides
        # changed is then a guess, and the prompt must not claim it.
        choice = (choose({**current_snap, 'untracked': held is None})
                  if choose else 'skip')
        if choice == 'local':
            on_top = Action('push', expected_current_id=current_snap['id'],
                            parent_id=held.id if held else None)
            # No chooser on the re-push: losing a second race in a row is
            # left for the next sync rather than looping here.
            return self._push(rom_file_id, channel, on_top, load_unit, emulator,
                              core, None, current_snap)
        if choice == 'server':
            return ChannelOutcome('download', snapshot=current_snap,
                                  channel=channel, backup=True)
        return ChannelOutcome('conflict', snapshot=current_snap, channel=channel)

    def _push(self, rom_file_id, channel, action, load_unit, emulator, core,
              choose, current_snap):
        unit = load_unit()
        if unit is None:
            return ChannelOutcome('failed', channel=channel, reason='save unreadable')
        held_save = ((current_snap or {}).get('save') or {})
        states = self._local_states
        current_bank = bank_of(current_snap)
        manifest = build_manifest(rom_file_id, channel, action, save=unit,
                                  emulator=emulator, core=core, states=states,
                                  current_bank=current_bank)
        with self._uploading():
            res = self.api.push(manifest, save=unit,
                                server_has_save=held_save.get('content_hash') == unit.content_hash,
                                states=states,
                                server_state_hashes={h for slots in current_bank.values()
                                                     for h in slots.values()})
        if res.kind in ('written', 'unchanged'):
            snap = res.snapshot or {}
            # A snapshot names its channel by id; the first push creates it.
            chan = snap.get('channel') or channel or (
                {'id': snap['channel_id']} if snap.get('channel_id') else {})
            self.store.hold(rom_file_id, chan.get('id'), chan.get('label'), snap)
            return ChannelOutcome('pushed' if res.kind == 'written' else 'up_to_date',
                                  snapshot=snap, channel=chan)
        if res.kind == 'branched':
            # Another device pushed during this session. The server kept this
            # push as a branch, so nothing is lost; what's left is choosing
            # which save this device plays from. Hold nothing new yet: holding
            # the branch would make the next sync read the local save as
            # clean and quietly download the other device's over it.
            held = self.store.get(rom_file_id)
            return self._settle(rom_file_id, channel, res.current or current_snap,
                                held.held_point() if held else None, load_unit,
                                emulator, core, choose)
        if res.kind == 'hardcore_downgrade':
            return ChannelOutcome('hardcore', snapshot=current_snap, channel=channel)
        if res.status in self.REJECTED_STATUSES:
            return ChannelOutcome('rejected', channel=channel, reason=res.reason)
        return ChannelOutcome(res.kind if res.kind == 'offline' else 'failed',
                              channel=channel, reason=res.reason)

    def finish_download(self, rom_file_id, channel, snapshot):
        """Record that the caller wrote ``snapshot``'s save to disk.

        Only after the write: a hold recorded first would read an unchanged
        old file as progress on the new current and push it back on top.
        """
        held = self.api.get_snapshot(snapshot['id'], hold=True) or snapshot
        self.store.hold(rom_file_id, channel['id'], channel.get('label'), held)
