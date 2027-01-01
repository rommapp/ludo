"""The pure half of channel/snapshot save sync agrees with RomM's design.

Run with `python3 engine/tests/test_save_channels.py`.

RomM's design (rommapp/romm#5175) gives clients one decide table per channel,
keyed on the snapshot this device holds, the channel's current, and the save
on disk. Argosy ships it as SnapshotDecision; Ludo must take the same action
in every row, or the two clients would fight over one channel.

Asserted:

  * every row of the decide table, plus the restored-by-choice case;
  * a heartbeat advertises the API through SAVE_SYNC.SNAPSHOTS or, as 5.5.0-beta.1
    ships, SAVE_SYNC.SNAPSHOT_RETENTION;
  * a save maps to the ROM *file* it was written from, and an ambiguous one
    maps to nothing rather than to the wrong file;
  * the channel a device follows wins over 'default', which wins over the
    rest, and another user's channel is never picked by default;
  * device state survives a reload, and a corrupt file reads as empty;
  * push responses read as the design specifies, with the two retries;
  * the manifest names a new channel by label and an existing one by id;
  * ChannelSync: a first push creates the channel, a lost race is settled
    by the chooser (on top of the current, or the server's with a backup),
    and nothing is held until a download is written;
  * the session sync sends eligible saves through channels, keeps the rest
    on negotiate, and ignores negotiate's ops for a channel's save;
  * states bank with the save under Argosy's keys (library core, 'auto' or
    the slot number): a changed state alone is pushed, only bytes the server
    lacks go up with their screenshots, and no slot is ever dropped.
"""
import contextlib
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from romm_sync_engine import sync_core  # noqa: E402
from romm_sync_engine.sync_core import AutoSyncManager  # noqa: E402
from romm_sync_engine.save_channels import (  # noqa: E402
    Action, ChannelStore, ChannelSync, PushResult, SaveHashes, SaveUnit, SnapshotApi, SnapshotPoint,
    LocalStates, StatePart, bank_of, build_manifest, decide, is_older_version, merged_bank, pick_channel,
    rom_file_for_save, snapshot_point, snapshots_supported, state_slot, state_suffix,
    states_dirty,
)

FAILURES = []


def check(label, got, want):
    ok = got == want
    print(f"{'ok  ' if ok else 'FAIL'} {label}: got={got!r} want={want!r}")
    if not ok:
        FAILURES.append(label)


A = SaveHashes('a', 'a')
B = SaveHashes('b', 'b')


def test_decide():
    cur = SnapshotPoint(5, A)
    old = SnapshotPoint(3, B)
    check('holds current, unchanged', decide(cur, cur, A), Action('nothing'))
    check('holds current, missing locally', decide(cur, cur, None), Action('nothing'))
    check('holds current, changed', decide(cur, cur, B),
          Action('push', expected_current_id=5, parent_id=5))
    check('holds older, unchanged', decide(old, cur, B), Action('download', snapshot_id=5))
    check('holds older, missing locally', decide(old, cur, None), Action('download', snapshot_id=5))
    check('holds older, changed', decide(old, cur, SaveHashes('c', 'c')),
          Action('conflict', snapshot_id=5))
    check('holds nothing, no local', decide(None, cur, None), Action('download', snapshot_id=5))
    check('holds nothing, same save', decide(None, cur, A), Action('adopt', snapshot_id=5))
    check('holds nothing, other save', decide(None, cur, B), Action('conflict', snapshot_id=5))
    check('empty channel, local save', decide(None, None, A),
          Action('push', expected_current_id=None, parent_id=None))
    check('empty channel, held pruned', decide(old, None, A),
          Action('push', expected_current_id=None, parent_id=3))
    check('empty channel, nothing', decide(None, None, None), Action('nothing'))

    # Same progress, ticked clock: content differs, identity doesn't.
    check('clock tick is not a change', decide(cur, cur, SaveHashes('a2', 'a')), Action('nothing'))

    restored = SnapshotPoint(3, B, by_choice=True)
    check('restored, clean', decide(restored, cur, B), Action('nothing'))
    check('restored, played on', decide(restored, cur, SaveHashes('c', 'c')),
          Action('push', expected_current_id=5, parent_id=3))


def test_heartbeat():
    check('advertised', snapshots_supported({'SAVE_SYNC': {'SNAPSHOTS': True}}), True)
    check('5.5.0-beta.1 shape', snapshots_supported({'SAVE_SYNC': {'SNAPSHOT_RETENTION': 10, 'SNAPSHOT_BRANCH_LIFETIME_DAYS': 30}}), True)
    check('older server', snapshots_supported({'SYSTEM': {'VERSION': '5.4.0'}}), False)
    check('explicitly off', snapshots_supported({'SAVE_SYNC': {'SNAPSHOTS': False}}), False)
    check('no body', snapshots_supported(None), False)


def test_rom_file_for_save():
    usa = {'id': 1, 'file_name': 'Game (USA).sfc'}
    eur = {'id': 2, 'file_name': 'Game (Europe).sfc'}
    check('by stem', rom_file_for_save([usa, eur], 'Game (Europe)'), eur)
    check('stem match ignores case', rom_file_for_save([usa, eur], 'game (usa)'), usa)
    check('single file owns any save', rom_file_for_save([usa], 'Something Else'), usa)
    check('ambiguous', rom_file_for_save([usa, eur], 'Something Else'), None)
    discs = [{'id': 7, 'file_name': 'FF7 (Disc 1).chd'},
             {'id': 8, 'file_name': 'FF7 (Disc 2).chd'},
             {'id': 9, 'file_name': 'FF7.m3u'}]
    check('disc set saves under its m3u', rom_file_for_save(discs, 'Final Fantasy VII'), discs[2])
    sheet = [{'id': 3, 'file_name': 'Game.bin'}, {'id': 4, 'file_name': 'Game.cue'}]
    check('a .bin/.cue pair keeps the first listed', rom_file_for_save(sheet, 'Game'), sheet[0])
    check('or the sheet that boots, when asked',
          rom_file_for_save(sheet, 'Game', prefer_loader=True), sheet[1])
    check('file without id ignored', rom_file_for_save([{'file_name': 'x.sfc'}], 'x'), None)
    check('no files', rom_file_for_save(None, 'x'), None)


def test_pick_channel():
    from romm_sync_engine.save_channels import ChannelState
    default = {'id': 'd', 'label': 'default', 'is_own': True}
    speed = {'id': 's', 'label': 'Speedrun', 'is_own': True,
             'current': {'created_at': '2026-10-10T00:00:00'}}
    hard = {'id': 'h', 'label': 'Hard', 'is_own': True,
            'current': {'created_at': '2026-10-12T00:00:00'}}
    theirs = {'id': 't', 'label': 'default', 'is_own': False}
    check('followed channel wins', pick_channel([default, speed], ChannelState(channel_id='s')), speed)
    check('default next', pick_channel([speed, default], None), default)
    check('then most recent', pick_channel([speed, hard], None), hard)
    check("never another user's", pick_channel([theirs], None), None)
    check('none', pick_channel([], None), None)


def test_store():
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / 'channels.json'
        store = ChannelStore(path)
        check('empty', store.get(4), None)
        store.hold(4, 'chan', 'default',
                   {'id': 9, 'save': {'content_hash': 'c', 'identity_hash': 'i'}})
        again = ChannelStore(path)
        check('reloaded point', again.get(4).held_point(), SnapshotPoint(9, SaveHashes('c', 'i')))
        check('reloaded channel', again.get(4).channel_id, 'chan')
        again.hold(4, 'chan', 'default', {'id': 10, 'save': None}, by_choice=True)
        check('no save held', ChannelStore(path).get(4).held_point(), SnapshotPoint(10, None, True))
        again.forget(4)
        check('forgotten', ChannelStore(path).get(4), None)
        path.write_text('{not json')
        check('corrupt reads empty', ChannelStore(path).get(4), None)


def test_snapshot_point():
    check('none', snapshot_point(None), None)
    check('save', snapshot_point({'id': 3, 'save': {'content_hash': 'c', 'identity_hash': 'i'}}),
          SnapshotPoint(3, SaveHashes('c', 'i')))
    check('no identity falls back', snapshot_point({'id': 3, 'save': {'content_hash': 'c'}}),
          SnapshotPoint(3, SaveHashes('c', 'c')))
    check('states only', snapshot_point({'id': 3, 'save': None}), SnapshotPoint(3, None))


def test_read_push():
    m = {'rom_file_id': 1, 'parent_snapshot_id': 4}
    r, retry = SnapshotApi._read_push(201, {'id': 5}, '', m)
    check('201 written', (r.kind, r.snapshot, retry), ('written', {'id': 5}, None))
    r, retry = SnapshotApi._read_push(200, {'id': 4}, '', m)
    check('200 unchanged', (r.kind, retry), ('unchanged', None))
    r, retry = SnapshotApi._read_push(
        409, {'current': {'id': 44}, 'branch': {'id': 45, 'kind': 'branch'}, 'reason': 'moved'}, '', m)
    check('409 branched', (r.kind, r.current['id'], r.snapshot['id'], r.reason, retry),
          ('branched', 44, 45, 'moved', None))
    r, retry = SnapshotApi._read_push(409, {'detail': {'hardcore_downgrade': True}}, '', m)
    check('409 hardcore (detail)', r.kind, 'hardcore_downgrade')
    r, retry = SnapshotApi._read_push(409, {'hardcore_downgrade': True}, '', m)
    check('409 hardcore (top level)', r.kind, 'hardcore_downgrade')
    r, retry = SnapshotApi._read_push(400, {'missing': ['save']}, '', m)
    check('400 missing retries with parts', retry, ({'save'}, None))
    r, retry = SnapshotApi._read_push(404, {'detail': 'Parent snapshot not found'}, '', m)
    check('404 parent retries without it', retry, (set(), {'rom_file_id': 1}))
    r, retry = SnapshotApi._read_push(404, {'detail': 'Parent snapshot not found'}, '', {'rom_file_id': 1})
    check('404 without parent is final', (r.kind, retry), ('failed', None))
    r, retry = SnapshotApi._read_push(413, None, 'too big', m)
    check('413 fails', (r.kind, r.status, retry), ('failed', 413, None))


def test_push_retry():
    class Resp:
        def __init__(self, status, body):
            self.status_code, self._body, self.text = status, body, ''

        def json(self):
            return self._body

    class Session:
        def __init__(self, replies):
            self.replies, self.sent = list(replies), []

        def post(self, url, files, params, timeout):
            self.sent.append([name for name, _ in files])
            self.params = params
            return self.replies.pop(0)

    class Client:
        base_url = 'http://romm'

    client = Client()
    client.session = Session([Resp(400, {'missing': ['save']}), Resp(201, {'id': 6})])
    unit = SaveUnit(b'x', 'g.srm', 'h', 'h')
    r = SnapshotApi(client, device_id='dev').push({'rom_file_id': 1}, save=unit, server_has_save=True)
    check('device named on push', client.session.params, [('device_id', 'dev')])
    check('missing save is re-sent', client.session.sent, [['manifest'], ['manifest', 'save']])
    check('retry result', r.kind, 'written')


def test_manifest():
    push = Action('push', expected_current_id=41, parent_id=41)
    unit = SaveUnit(b'', 'g.srm', 'hash', 'hash')
    m = build_manifest(123, {'id': 'uuid'}, push, save=unit, emulator='retroarch', core='snes9x')
    check('existing channel', m, {
        'rom_file_id': 123, 'is_hardcore': False, 'channel_id': 'uuid',
        'expected_current_id': 41, 'parent_snapshot_id': 41,
        'save': {'hash': 'hash', 'shape': 'SINGLE', 'format': 'native'},
        'emulator': 'retroarch', 'core': 'snes9x',
    })
    m = build_manifest(123, None, Action('push', expected_current_id=None))
    check('new channel by label', m, {
        'rom_file_id': 123, 'is_hardcore': False, 'label': 'default',
        'expected_current_id': None,
    })
    m = build_manifest(1, {'id': 'u'}, push, approve_hardcore_downgrade=True)
    check('downgrade approval', m.get('approve_hardcore_downgrade'), True)


def _state(slot, h, shot=None):
    return StatePart(slot, Path(f'/s/g{state_suffix(slot)}'), h, shot)


def _snap_states(sid, h, bank):
    snap = _snap(sid, h)
    snap['states'] = {core: {slot: {'content_hash': hh, 'download_path': f'/dl/{core}/{slot}'}
                             for slot, hh in slots.items()} for core, slots in bank.items()}
    return snap


def test_states():
    # Slot names, both ways, as Argosy's LibretroStateSlots reads them.
    check('slot of .state', state_slot('.state'), '0')
    check('slot of .state3', state_slot('.state3'), '3')
    check('slot of .state.auto', state_slot('.STATE.AUTO'), 'auto')
    check('png is no slot', state_slot('.state1.png'), None)
    check('suffixes', [state_suffix(x) for x in ('0', '3', 'auto', 'x')],
          ['.state', '.state3', '.state.auto', None])

    snap = _snap_states(4, 'mine', {'mgba': {'auto': 'a1', '1': 's1'}, 'vba_next': {'0': 'v'}})
    check('bank_of', bank_of(snap), {'mgba': {'auto': 'a1', '1': 's1'}, 'vba_next': {'0': 'v'}})

    held = {'mgba': {'auto': 'a1', '1': 's1'}}
    same = LocalStates('mgba', (_state('auto', 'a1'),))
    check('missing slot is not a change', states_dirty(held, same), False)
    check('changed slot is', states_dirty(held, LocalStates('mgba', (_state('auto', 'a2'),))), True)
    check('new slot is', states_dirty(held, LocalStates('mgba', (_state('2', 'n'),))), True)
    check('no states', states_dirty(held, LocalStates('mgba')), False)
    check('merge keeps the bank slots', merged_bank(held, LocalStates('mgba', (_state('auto', 'a2'),))),
          {'auto': 'a2', '1': 's1'})

    # decide: a state alone moves a clean save.
    cur = SnapshotPoint(5, A)
    check('state change pushes', decide(cur, cur, A, states_dirty=True),
          Action('push', expected_current_id=5, parent_id=5))
    check('state change on an old snapshot conflicts',
          decide(SnapshotPoint(4, A), cur, A, states_dirty=True).kind, 'conflict')

    # Manifest: only the local core, merged; nothing for hardcore.
    local = LocalStates('mgba', (_state('auto', 'a2'),))
    m = build_manifest(1, {'id': 'c1'}, Action('push', expected_current_id=5), states=local,
                       current_bank=held)
    check('manifest states', m.get('states'), {'mgba': {'auto': 'a2', '1': 's1'}})
    m = build_manifest(1, {'id': 'c1'}, Action('push', expected_current_id=5), states=local,
                       current_bank=held, is_hardcore=True)
    check('hardcore sends no states', 'states' in m, False)
    m = build_manifest(1, {'id': 'c1'}, Action('push', expected_current_id=5),
                       states=LocalStates('mgba'), current_bank=held)
    check('no local states carries the bank', 'states' in m, False)

    # Store: the hold records the bank.
    with tempfile.TemporaryDirectory() as d:
        store = ChannelStore(Path(d) / 's.json')
        store.hold(7, 'c1', 'default', snap)
        check('held bank persists', ChannelStore(Path(d) / 's.json').get(7).held_states, bank_of(snap))

        # A state played on, save unchanged: pushed with the state.
        mine = SaveHashes('mine', 'mine')
        unit = lambda: SaveUnit(b'x', 'g.srm', 'mine', 'mine')  # noqa: E731
        api = FakeApi([{'id': 'c1', 'label': 'default', 'current': snap}],
                      [PushResult('written', snapshot=_snap_states(5, 'mine', {'mgba': {'auto': 'a2', '1': 's1'}}))])
        out = ChannelSync(api, store).sync(7, mine, unit, states=local)
        check('state-only change pushes', out.kind, 'pushed')
        check('pushed bank', api.manifests[0]['states'], {'mgba': {'auto': 'a2', '1': 's1'}})
        check('server hashes passed', api.pushed_states[1], {'a1', 's1', 'v'})
        check('new bank held', store.get(7).held_states['mgba']['auto'], 'a2')

        api = FakeApi([{'id': 'c1', 'label': 'default',
                        'current': _snap_states(5, 'mine', {'mgba': {'auto': 'a2', '1': 's1'}})}])
        check('then in step', ChannelSync(api, store).sync(7, mine, unit, states=local).kind, 'up_to_date')

        # The refill source: the held snapshot only while it is the current.
        out = ChannelSync(api, store).sync(7, mine, unit, states=LocalStates('mgba'))
        check('in step carries the held snapshot', (out.snapshot or {}).get('id'), 5)
        store.hold(7, 'c1', 'default', _snap_states(3, 'mine', {'mgba': {'auto': 'old'}}),
                   by_choice=True)
        api = FakeApi([{'id': 'c1', 'label': 'default',
                        'current': _snap_states(5, 'mine', {'mgba': {'auto': 'a2'}})}])
        out = ChannelSync(api, store).sync(7, mine, unit, states=LocalStates('mgba'))
        check('pinned older snapshot stays', out.kind, 'up_to_date')
        check('pinned older snapshot refills nothing', out.snapshot, None)

    # An entry held before states were banked: its bank is unknown.
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / 's.json'
        path.write_text('{"7": {"channel_id": "c1", "label": "default", '
                        '"held_snapshot_id": 4, "held_content_hash": "mine", '
                        '"held_identity_hash": "mine"}}')
        check('old entry loads unknown', ChannelStore(path).get(7).held_states, None)
        mine = SaveHashes('mine', 'mine')
        unit = lambda: SaveUnit(b'x', 'g.srm', 'mine', 'mine')  # noqa: E731
        api = FakeApi([{'id': 'c1', 'label': 'default',
                        'current': _snap_states(5, 'theirs', {'mgba': {'auto': 'b'}})}])
        out = ChannelSync(api, ChannelStore(path)).sync(7, mine, unit, states=local)
        check('old entry + moved channel downloads, no false conflict', out.kind, 'download')
        api = FakeApi([{'id': 'c1', 'label': 'default', 'current': _snap_states(4, 'mine', {})}],
                      [PushResult('written', snapshot=_snap_states(6, 'mine', {'mgba': {'auto': 'a2'}}))])
        out = ChannelSync(api, ChannelStore(path)).sync(7, mine, unit, states=local)
        check('old entry in step banks its states', out.kind, 'pushed')


def test_state_parts():
    class Resp:
        def __init__(self, status, body):
            self.status_code, self._body, self.text = status, body, ''

        def json(self):
            return self._body

    class Session:
        def __init__(self, replies):
            self.replies, self.sent = list(replies), []

        def post(self, url, files, params, timeout):
            self.sent.append([name for name, _ in files])
            return self.replies.pop(0)

    class Client:
        base_url = 'http://romm'

    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        for name in ('g.state.auto', 'g.state.auto.png', 'g.state1'):
            (d / name).write_bytes(name.encode())
        auto = StatePart('auto', d / 'g.state.auto', 'new', d / 'g.state.auto.png')
        one = StatePart('1', d / 'g.state1', 'old')
        states = LocalStates('mgba', (auto, one))
        client = Client()
        client.session = Session([Resp(400, {'missing': ['state:mgba:1']}), Resp(201, {'id': 6})])
        r = SnapshotApi(client).push({'rom_file_id': 1}, save=None, states=states,
                                     server_state_hashes={'old'})
        check('only unknown states go up, with screenshot', client.session.sent[0],
              ['manifest', 'state:mgba:auto', 'state:mgba:auto:screenshot'])
        check('a named missing state is re-sent', client.session.sent[1],
              ['manifest', 'state:mgba:auto', 'state:mgba:auto:screenshot', 'state:mgba:1'])
        check('state push result', r.kind, 'written')


class FakeApi:
    """The channel routes, answering from canned replies."""

    def __init__(self, channels=None, pushes=()):
        self.channels = channels
        self.pushes = list(pushes)
        self.manifests = []
        self.held = []
        self.client = None

    def list_channels(self, ids):
        return self.channels

    def push(self, manifest, save=None, screenshot=None, server_has_save=False,
             states=None, server_state_hashes=()):
        self.manifests.append(manifest)
        self.pushed_states = (states, set(server_state_hashes))
        return self.pushes.pop(0)

    def get_snapshot(self, sid, hold=False):
        if hold:
            self.held.append(sid)
        return {'id': sid, 'save': {'content_hash': f'h{sid}', 'identity_hash': f'h{sid}'}}

    def save_content(self, save_id):
        return b'server bytes'

    def channel_history(self, channel_id):
        return None


def _snap(sid, h, chan='c1', device='Odin'):
    return {'id': sid, 'save': {'id': sid * 10, 'content_hash': h, 'identity_hash': h},
            'channel': {'id': chan, 'label': 'default'}, 'device': {'name': device},
            'created_at': '2026-10-19T10:00:00+00:00'}


def test_channel_sync():
    unit = lambda: SaveUnit(b'x', 'g.srm', 'mine', 'mine')  # noqa: E731
    mine = SaveHashes('mine', 'mine')
    with tempfile.TemporaryDirectory() as d:
        store = ChannelStore(Path(d) / 's.json')
        api = FakeApi([], [PushResult('written', snapshot=_snap(1, 'mine'))])
        out = ChannelSync(api, store).sync(7, mine, unit)
        check('first push', out.kind, 'pushed')
        check('creates default', (api.manifests[0].get('label'), api.manifests[0]['expected_current_id']),
              ('default', None))
        check('holds it', store.get(7).held_snapshot_id, 1)

        # Unchanged since: nothing, and no push.
        api = FakeApi([{'id': 'c1', 'label': 'default', 'current': _snap(1, 'mine')}])
        check('unchanged', ChannelSync(api, store).sync(7, mine, unit).kind, 'up_to_date')

        # Another device pushed (current 2) while this one played on 1.
        theirs = {'id': 'c1', 'label': 'default', 'current': _snap(2, 'theirs')}
        mine2 = SaveHashes('mine2', 'mine2')
        api = FakeApi([theirs], [PushResult('written', snapshot=_snap(3, 'mine2'))])
        out = ChannelSync(api, store).sync(7, mine2, unit, choose=lambda cur: 'local')
        check('keep mine pushes on top', (out.kind, api.manifests[0]['expected_current_id'],
                                         api.manifests[0]['parent_snapshot_id']), ('pushed', 2, 1))
        check('now holds the new current', store.get(7).held_snapshot_id, 3)

        api = FakeApi([{'id': 'c1', 'label': 'default', 'current': _snap(4, 'theirs')}])
        seen = []
        out = ChannelSync(api, store).sync(7, SaveHashes('m3', 'm3'), unit,
                                           choose=lambda cur: seen.append(cur['device']['name']) or 'server')
        check('chooser sees the other device', seen, ['Odin'])
        known = []
        for st, held in ((store, 'held'), (ChannelStore(Path(tempfile.mkdtemp()) / 's.json'), 'none')):
            ChannelSync(FakeApi([{'id': 'c1', 'label': 'default', 'current': _snap(9, 'theirs')}]), st).sync(
                7, SaveHashes('m4', 'm4'), unit,
                choose=lambda cur: known.append((held, cur['untracked'])) or 'skip')
        check('chooser is told when nothing says who changed', known, [('held', False), ('none', True)])
        check('keep server downloads with backup', (out.kind, out.backup, out.snapshot['id']),
              ('download', True, 4))
        check('nothing held before the write', store.get(7).held_snapshot_id, 3)
        ChannelSync(api, store).finish_download(7, out.channel, out.snapshot)
        check('held after the write', (store.get(7).held_snapshot_id, api.held), (4, [4]))

        # A push that loses a race mid-session is settled the same way.
        store.forget(7)
        store.hold(7, 'c1', 'default', _snap(4, 'theirs'))
        api = FakeApi([{'id': 'c1', 'label': 'default', 'current': _snap(4, 'theirs')}],
                      [PushResult('branched', snapshot={'id': 6, 'kind': 'branch'}, current=_snap(5, 'x')),
                       PushResult('written', snapshot=_snap(7, 'mine'))])
        out = ChannelSync(api, store).sync(7, mine, unit, choose=lambda cur: 'local')
        check('lost race, keep mine', (out.kind, api.manifests[1]['expected_current_id']), ('pushed', 5))

        api = FakeApi([{'id': 'c1', 'label': 'default', 'current': _snap(7, 'mine')}],
                      [PushResult('branched', snapshot={'id': 9}, current=_snap(8, 'y'))])
        out = ChannelSync(api, store).sync(7, SaveHashes('z', 'z'), unit)
        check('lost race, no chooser', (out.kind, store.get(7).held_snapshot_id), ('conflict', 7))

        check('offline', ChannelSync(FakeApi(None), store).sync(7, mine, unit).kind, 'offline')


def test_channels_asked_for_together():
    class Api(FakeApi):
        def __init__(self, channels, now=None, pushes=()):
            super().__init__(channels, pushes)
            self.asked, self.now = [], now or {}

        def list_channels(self, ids):
            self.asked.append(list(ids))
            if self.channels is None and len(ids) > 1:
                return None
            source = self.now if len(ids) == 1 and self.now else self.channels or []
            return [c for c in source if c['rom_file_id'] in ids or c.get('stray')]

    def chan(file, snap):
        return {'id': f'c{file}', 'label': 'default', 'rom_file_id': file, 'current': snap}
    unit = lambda: SaveUnit(b'x', 'g.srm', 'mine', 'mine')  # noqa: E731
    mine = SaveHashes('mine', 'mine')
    with tempfile.TemporaryDirectory() as d:
        store = ChannelStore(Path(d) / 's.json')
        for f in (7, 8):
            store.hold(f, f'c{f}', 'default', _snap(f, 'mine'))
        both = [chan(7, _snap(7, 'mine')), chan(8, _snap(8, 'mine'))]

        api = Api(both)
        sync = ChannelSync(api, store)
        sync.look_up([7, 8, 7])
        kinds = [sync.sync(f, mine, unit).kind for f in (7, 8)]
        check('one request for all', (kinds, api.asked), (['up_to_date'] * 2, [[7, 8]]))
        sync.sync(7, mine, unit)
        check('an answer is used once', api.asked[1:], [[7]])

        # Pushed elsewhere since the question: what is so now decides.
        api = Api(both, now=[chan(7, _snap(9, 'theirs'))])
        sync = ChannelSync(api, store)
        sync.look_up([7, 8])
        asked = []
        out = sync.sync(7, SaveHashes('new', 'new'), unit,
                        choose=lambda cur: asked.append(cur['id']) or 'skip')
        check('asked again before acting', (out.kind, asked, api.asked), ('conflict', [9], [[7, 8], [7]]))

        api = Api(None, now=both)
        sync = ChannelSync(api, store)
        sync.look_up([7, 8])
        sync.sync(7, mine, unit)
        check('refused for all: each by itself', api.asked, [[7, 8], [7]])

        # Two copies share a channel, which names the one not asked for (99).
        # File 8 holds it and 7 its own: no more questions. 9 holds nothing.
        shared = [chan(7, _snap(7, 'mine')), {**chan(99, _snap(8, 'mine')), 'id': 'c8', 'stray': True}]
        api = Api(shared, now=shared)
        sync = ChannelSync(api, store)
        sync.look_up([7, 8, 9])
        kinds = [sync.sync(f, mine, unit).kind for f in (7, 8)]
        check('a shared channel still answers its holder', (kinds, api.asked),
              (['up_to_date'] * 2, [[7, 8, 9]]))
        sync.sync(9, mine, unit, start_channel=False)
        check('the unclear one asks by itself', api.asked[1:], [[9]])
        api = Api(both)
        ChannelSync(api, store).look_up([7])
        check('one file needs no question ahead', api.asked, [])


def test_older_version():
    current = {'id': 9, 'channel_id': 'c1', 'created_at': '2026-12-28T13:59:39+00:00',
               'save': {'content_hash': 'new'}}
    old = {'content_hash': 'old', 'channel_id': 'c1', 'created_at': '2026-08-30T15:55:13+00:00',
           'updated_at': '2026-08-30T15:55:13'}
    ask = lambda saves, snaps=(), h='old', cur=current: is_older_version(  # noqa: E731
        saves, [current, *snaps], h, cur)
    check('held before the current', ask([old]), True)
    check('from before channels', ask([{**old, 'channel_id': None}]), True)
    check('never seen', ask([old], h='other'), False)
    check('of another channel', ask([{**old, 'channel_id': 'c2'}]), False)
    check('uploaded since', ask([{**old, 'created_at': '2026-12-29T00:00:00+00:00'}]), False)
    check('rewritten since', ask([{**old, 'updated_at': '2026-12-29T00:00:00+00:00'}]), False)
    check('undated', ask([{'content_hash': 'old', 'channel_id': 'c1'}]), False)
    check('unreadable date', ask([{**old, 'updated_at': 'soon'}]), False)
    check('lost a race', ask([old], [{'kind': 'branch', 'save': {'content_hash': 'old'}}]), False)
    check('no save in the current', ask([old], cur={**current, 'save': None}), False)

    class Session:
        def __init__(self, *pages):
            self.pages, self.asked = list(pages), []

        def get(self, url, params, timeout):
            self.asked.append(dict(params).get('cursor'))
            got = self.pages.pop(0)
            return type('R', (), {'status_code': got if isinstance(got, int) else 200,
                                  'text': '', 'json': lambda self: got})()

    def history(*pages):
        session = Session(*pages)
        client = type('C', (), {'session': session, 'base_url': 'http://x'})()
        return SnapshotApi(client).channel_history('c1'), session.asked
    full = [{'id': i} for i in range(200, 100, -1)]
    check('history in pages', history(full, [{'id': 5}]), (full + [{'id': 5}], [None, 101]))
    check('half a history is none', history(full, 500)[0], None)


def _untracked(tmp, old=True, states=None, answer=None, history=True):
    """A plain save nothing is held for, older than RomM's current or not.
    What the sync did, and whether it asked."""
    srm = tmp / 'Test Game (USA).srm'
    srm.write_bytes(b'local')
    api = FakeApi([{'id': 'c1', 'label': 'default', 'current': _snap(4, 'theirs')}])
    api.channel_history = lambda channel: [_snap(4, 'theirs')] if history else None
    m = AutoSyncManager.__new__(AutoSyncManager)
    m.parent_window = None
    m.romm_client = type('C', (), {'get_save_history': lambda self, rom_id: ([
        {'content_hash': 'local' if old else 'x', 'channel_id': 'c1',
         'created_at': '2026-10-01T10:00:00+00:00'}], [])})()
    m.get_games = lambda: [{'rom_id': 1, 'romm_data': {
        'files': [{'id': 50, 'file_name': 'Test Game (USA).sfc'}]}}]
    m._channel_sync = lambda device_id: ChannelSync(api, ChannelStore(tmp / 's.json'))
    m._channel_states = lambda game, emulator: states
    m._upload_rejected_unchanged = lambda p: False
    m._record_synced = lambda p: False
    m._activity_upload = lambda *a: contextlib.nullcontext()
    m.log = lambda *a, **k: None
    if answer:
        m._conflicts()['answers'][m._conflict_id(1, srm)] = (answer, time.time())
        api.pushes = [PushResult('written', snapshot=_snap(5, 'local'))]
    summary = {'uploaded': 0, 'downloaded': 0, 'conflicts': [], 'no_op': 0, 'errors': 0,
               '_per_game': {1: {'up': 0, 'down': 0}}}
    m._run_channel_save_sync([{
        'rom_id': 1, 'slot': 'autosave', 'emulator': 'snes9x', 'content_hash': 'local',
        '_path': str(srm), '_channel_ok': True}], 'dev-1', summary)
    done = [k for k in ('uploaded', 'downloaded', 'errors') if summary[k]]
    return done, len(m.pending_conflicts()), srm.read_bytes(), len(list(tmp.glob('*.local-*')))


def test_out_of_date_save():
    def run(**kw):
        with tempfile.TemporaryDirectory() as d:
            return _untracked(Path(d), **kw)
    asked = ([], 1, b'local', 0)
    check('older version: updated, kept, not asked', run(), (['downloaded'], 0, b'server bytes', 1))
    check('unknown save: asked', run(old=False), asked)
    check('history unreadable: asked', run(history=False), asked)
    check('a state RomM lacks: asked', run(states=LocalStates('snes9x', [_state('auto', 'mine')])), asked)
    check("the user's answer still wins", run(answer='local'), (['uploaded'], 0, b'local', 0))


def test_session_routing():
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        srm = tmp / 'Test Game (USA).srm'
        srm.write_bytes(b'local')
        other = tmp / 'Other.zip'
        other.write_bytes(b'zip')
        inventory = [
            {'rom_id': 1, 'slot': 'autosave', 'file_name': srm.name, 'emulator': 'snes9x',
             'content_hash': 'local', 'updated_at': '2026-10-19T09:00:00+00:00',
             '_path': str(srm), '_channel_ok': True},
            {'rom_id': 2, 'slot': 'autosave', 'file_name': other.name, 'emulator': 'eden',
             'content_hash': 'zip', 'updated_at': '2026-10-19T09:00:00+00:00',
             '_path': str(other)},
        ]
        sent = []

        class Client:
            authenticated = True
            server_features = {'save_snapshots': True}

            def negotiate_sync(self, device_id, inv):
                sent.append([e['rom_id'] for e in inv])
                return 's1', [{'action': 'download', 'rom_id': 1, 'slot': 'autosave',
                               'save_id': 99, 'file_name': 'x.srm'},
                              {'action': 'no_op', 'rom_id': 2, 'slot': 'autosave'}]

            def complete_sync_session(self, *a, **k):
                return True

            def download_save_by_id(self, *a, **k):
                sent.append('legacy download')
                return True

        m = AutoSyncManager.__new__(AutoSyncManager)
        m.romm_client = Client()
        m.settings = type('S', (), {'get': lambda self, *a: 'dev-1'})()
        m.build_sync_inventory = lambda: list(inventory)
        m.retroarch = type('R', (), {'save_dirs': {}})()
        m.get_games = lambda: [{'rom_id': 1, 'is_downloaded': True, 'romm_data': {
            'files': [{'id': 50, 'file_name': 'Test Game (USA).sfc'}]}}]
        m.save_download_blocked = set()
        recorded = []
        m._record_synced = lambda p: recorded.append(Path(p).name) or False
        m.mark_all_synced = lambda exclude=None: False
        m._save_upload_fingerprints = lambda: None
        m._notify_sync_result = lambda *a, **k: None
        m.log = lambda *a, **k: None
        m._resolve_save_conflict = lambda *a, **k: 'server'

        store = ChannelStore(tmp / 's.json')
        api = FakeApi([{'id': 'c1', 'label': 'default', 'current': _snap(4, 'theirs')}])
        m._channel_sync = lambda device_id: ChannelSync(api, store)
        summary = m.run_negotiated_save_sync()

        check('negotiate gets only the rest', sent[0], [2])
        check("negotiate's download for a channel save ignored", 'legacy download' in sent, False)
        check('conflict settled for the server, in place', srm.read_bytes(), b'server bytes')
        check('local work kept beside it', len(list(tmp.glob('*.srm.local-*'))), 1)
        check('counted as a download', summary['downloaded'], 1)
        check('held after writing', store.get(50).held_snapshot_id, 4)
        check('recorded synced', srm.name in recorded, True)

        # An older server: everything goes to negotiate.
        sent.clear()
        m.romm_client.server_features = {}
        m.run_negotiated_save_sync()
        check('older server negotiates all', sent[0], [1, 2])


def test_first_download_is_held():
    """A save this device has no copy of is in no inventory. It comes from
    its channel and lands held, so the first session on it pushes instead of
    reading as a conflict with the save it came from."""
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        target = tmp / 'gba' / 'Test Game (USA).srm'
        sent = []

        class Client:
            authenticated = True
            server_features = {'save_snapshots': True}

            def negotiate_sync(self, device_id, inv):
                return 's1', [{'action': 'download', 'rom_id': 1, 'slot': 'autosave',
                               'save_id': 99, 'file_name': 'x.srm'}]

            def complete_sync_session(self, *a, **k):
                return True

            def download_save_by_id(self, save_id, kind, path, **k):
                sent.append('legacy download')
                Path(path).parent.mkdir(parents=True, exist_ok=True)
                Path(path).write_bytes(b'legacy bytes')
                return True

        m = AutoSyncManager.__new__(AutoSyncManager)
        m.romm_client = Client()
        m.settings = type('S', (), {'get': lambda self, *a: 'dev-1'})()
        m.build_sync_inventory = lambda: []
        m.retroarch = type('R', (), {'save_dirs': {}})()
        m.get_games = lambda: [{'rom_id': 1, 'is_downloaded': True, 'romm_data': {
            'files': [{'id': 50, 'file_name': 'Test Game (USA).gba'}]}}]
        m.save_download_blocked = set()
        m._record_synced = lambda p: False
        m.mark_all_synced = lambda exclude=None: False
        m._save_upload_fingerprints = lambda: None
        m._notify_sync_result = lambda *a, **k: None
        m.log = lambda *a, **k: None
        m._resolve_download_target = lambda op, saves_dir: target

        store = ChannelStore(tmp / 's.json')
        api = FakeApi([{'id': 'c1', 'label': 'default', 'current': _snap(4, 'theirs')}])
        sync = ChannelSync(api, store)
        m._channel_sync = lambda device_id: sync
        summary = m.run_negotiated_save_sync()
        check('taken from the channel, not negotiate', sent, [])
        check("the channel's bytes written", target.read_bytes(), b'server bytes')
        check('held after writing', store.get(50).held_snapshot_id, 4)
        check('counted as a download', summary['downloaded'], 1)

        # Played on: the next sync pushes on top rather than parking a conflict.
        target.write_bytes(b'played')
        api.pushes = [PushResult('written', snapshot=_snap(5, 'played'))]
        out = sync.sync(50, SaveHashes('played', 'played'),
                        lambda: SaveUnit(b'played', target.name, 'played', 'played'))
        check('first session pushes', out.kind, 'pushed')

        # An empty channel, an unpinnable file, an older server: negotiate's.
        for label, channels, features in (
                ('empty channel', [{'id': 'c1', 'label': 'default', 'current': None}],
                 {'save_snapshots': True}),
                ('older server', [{'id': 'c1', 'label': 'default',
                                   'current': _snap(4, 'theirs')}], {})):
            target.unlink()
            sent.clear()
            store2 = ChannelStore(tmp / f'{label}.json')
            m.romm_client.server_features = features
            m._channel_sync = lambda device_id, c=channels, st=store2: ChannelSync(FakeApi(c), st)
            m.run_negotiated_save_sync()
            check(f'{label}: legacy download', sent, ['legacy download'])
            check(f'{label}: nothing held', store2.get(50), None)


def test_indicator_and_rejects():
    import contextlib
    events = []

    @contextlib.contextmanager
    def uploading():
        events.append('begin')
        yield
        events.append('end')

    unit = lambda: SaveUnit(b'x', 'g.srm', 'mine', 'mine')  # noqa: E731
    with tempfile.TemporaryDirectory() as d:
        store = ChannelStore(Path(d) / 's.json')
        api = FakeApi([{'id': 'c1', 'label': 'default', 'current': None}],
                      [PushResult('written', snapshot=_snap(1, 'mine'))])
        ChannelSync(api, store).sync(7, SaveHashes('mine', 'mine'), unit, uploading=uploading)
        check('indicator wraps the push', events, ['begin', 'end'])
        events.clear()
        api = FakeApi([{'id': 'c1', 'label': 'default', 'current': _snap(1, 'mine')}])
        ChannelSync(api, store).sync(7, SaveHashes('mine', 'mine'), unit, uploading=uploading)
        check('no indicator without a push', events, [])

        api = FakeApi([{'id': 'c1', 'label': 'default', 'current': _snap(1, 'mine')}],
                      [PushResult('failed', reason='HTTP 422: bad', status=422)])
        out = ChannelSync(api, store).sync(7, SaveHashes('new', 'new'), unit)
        check('422 is rejected', out.kind, 'rejected')
        api = FakeApi([{'id': 'c1', 'label': 'default', 'current': _snap(1, 'mine')}],
                      [PushResult('failed', reason='HTTP 500', status=500)])
        check('500 just fails', ChannelSync(api, store).sync(7, SaveHashes('new', 'new'), unit).kind,
              'failed')

    # The manager remembers the refusal for this version of the file.
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        srm = tmp / 'G.srm'
        srm.write_bytes(b'big')
        m = AutoSyncManager.__new__(AutoSyncManager)
        m.romm_client = type('C', (), {})()
        m.get_games = lambda: [{'rom_id': 1, 'romm_data': {'files': [{'id': 5, 'file_name': 'G.sfc'}]}}]
        m.log = lambda *a, **k: None
        m._record_synced = lambda p: False
        m._save_upload_fingerprints = lambda: None
        m._activity_begin = m._activity_end = lambda *a: None
        store = ChannelStore(tmp / 's.json')
        api = FakeApi([{'id': 'c1', 'label': 'default', 'current': None}],
                      [PushResult('failed', reason='HTTP 413', status=413)])
        m._channel_sync = lambda dev: ChannelSync(api, store)
        entry = {'rom_id': 1, 'slot': 'autosave', 'content_hash': 'h', '_path': str(srm),
                 '_channel_ok': True}

        def summary():
            from collections import defaultdict
            return {'uploaded': 0, 'downloaded': 0, 'no_op': 0, 'errors': 0, 'conflicts': [],
                    '_per_game': defaultdict(lambda: {'up': 0, 'down': 0})}
        first = summary()
        m._run_channel_save_sync([entry], 'dev', first)
        check('refused once', (first.get('rejected'), first['errors']), (1, 0))
        second = summary()
        keys, _ = m._run_channel_save_sync([entry], 'dev', second)
        check('not pushed again', (second.get('rejected'), len(api.manifests)), (1, 1))
        check('still kept from negotiate', keys, {(1, 'autosave')})


def test_ask_on_conflict():
    """Ludo parks a conflict, the answer is applied once, and it expires."""
    with tempfile.TemporaryDirectory() as d:
        srm = Path(d) / 'Zelda (USA).srm'
        srm.write_bytes(b'x')
        m = AutoSyncManager.__new__(AutoSyncManager)
        m.parent_window = type('W', (), {'get_overwrite_behavior': lambda self: 'Smart (prefer newer)'})()
        m.get_games = lambda: [{'rom_id': 7, 'name': 'A Link to the Past'}]
        m.log = lambda *a: None
        old = {'rom_id': 7, 'server_updated_at': '2020-01-01T00:00:00+00:00'}

        check('GTK app: its preference decides', m._resolve_save_conflict(old, str(srm)), 'local')
        check('GTK app: nothing parked', m.pending_conflicts(), [])

        m.parent_window = None
        op = dict(old, device_name='Living room PC')
        check('Ludo: parked', m._resolve_save_conflict(op, str(srm)), 'skip')
        p = m.pending_conflicts()
        check('one pending', len(p), 1)
        check('pending carries the game and device',
              (p[0]['game'], p[0]['server']['device'], p[0]['file_name']),
              ('A Link to the Past', 'Living room PC', 'Zelda (USA).srm'))
        check('re-found, not duplicated',
              (m._resolve_save_conflict(op, str(srm)), len(m.pending_conflicts())), ('skip', 1))

        check('bad choice refused', m.answer_conflict(p[0]['id'], 'both'), False)
        check('unknown id refused', m.answer_conflict('7:other.srm', 'server'), False)
        check('answered', m.answer_conflict(p[0]['id'], 'server'), True)
        check('answer clears the prompt', m.pending_conflicts(), [])
        check('next sync applies it', m._resolve_save_conflict(op, str(srm)), 'server')
        check('only once', m._resolve_save_conflict(op, str(srm)), 'skip')

        cid = m.pending_conflicts()[0]['id']
        m.answer_conflict(cid, 'local')
        m._conflicts()['answers'][cid] = ('local', time.time() - m.CONFLICT_ANSWER_TTL - 1)
        check('a stale answer is not applied', m._resolve_save_conflict(op, str(srm)), 'skip')


def test_launch_and_background():
    """Background finds toast once and don't pop up; launch and close ones do.
    The pre-launch sync touches only the launching game."""
    toasts = []
    real_emit = REAL_EMIT
    sync_core._emit_game_sync_toast = lambda title, body, **k: toasts.append(body)
    with tempfile.TemporaryDirectory() as d:
        a, b = Path(d) / 'A.srm', Path(d) / 'B.srm'
        a.write_bytes(b'a'); b.write_bytes(b'b')
        m = AutoSyncManager.__new__(AutoSyncManager)
        m.parent_window = None
        m.get_games = lambda: [{'rom_id': 1, 'name': 'Game A'}, {'rom_id': 2, 'name': 'Game B'}]
        m.log = lambda *a: None
        op = {'rom_id': 1, 'server_updated_at': '2020-01-01T00:00:00+00:00'}

        m._sync_trigger = 'save changed'
        m.game_running = True
        m._resolve_save_conflict(op, str(a))
        check('during a game: parked without a word', (len(m.pending_conflicts()), toasts), (1, []))
        m.game_running = False
        m._resolve_save_conflict(op, str(a))
        m._resolve_save_conflict(op, str(a))
        check('background: toasted once', toasts, ['Game A'])
        sent_to = []
        sync_core.push_notification = lambda *a, **k: sent_to.append('ludo')
        sync_core._emit_game_sync_toast = real_emit
        sync_core.set_toasts_over_games(True)
        sync_core._emit_game_sync_toast('Save conflict', 'Game A', over_games=True)
        check('Decky: a Steam notification, whatever the emulator', sent_to, ['ludo'])
        sync_core.set_toasts_over_games(False)
        sync_core._emit_game_sync_toast = lambda title, body, **k: toasts.append(body)
        check('background: no popup', m.pending_conflicts()[0]['prompt'], False)
        m._sync_trigger = 'RetroArch closed'
        m._resolve_save_conflict(op, str(a))
        check('game close: popped up', m.pending_conflicts()[0]['prompt'], True)
        for emulator in ('Cemu', 'PCSX2', 'RPCS3', 'shadPS4'):
            m._conflicts()['prompt'].clear()
            m._sync_trigger = f'{emulator} closed'
            m._resolve_save_conflict(op, str(a))
            check(f'{emulator} close too', m.pending_conflicts()[0]['prompt'], True)
        m._sync_trigger = 'reconnect'
        m._resolve_save_conflict(op, str(a))
        check('still popped up after a background re-find',
              (m.pending_conflicts()[0]['prompt'], len(toasts)), (True, 1))

        # Pre-launch: only game 1 reported, other games' ops and conflicts left
        # alone, and nothing baselined.
        m._conflicts()['pending'].clear()
        m._conflicts()['pending']['2:B.srm'] = {'id': '2:B.srm', 'rom_id': 2}
        sent, marked = [], []
        m.romm_client = type('C', (), {
            'authenticated': True, 'server_features': {},
            'negotiate_sync': lambda self, dev, inv: (sent.extend(inv) or 's1', [
                {'action': 'conflict', 'rom_id': 1, 'slot': 'autosave',
                 'server_updated_at': '2020-01-01T00:00:00+00:00'},
                {'action': 'download', 'rom_id': 2, 'slot': 'autosave'}]),
            'complete_sync_session': lambda self, *a, **k: None})()
        m.settings = type('S', (), {'get': lambda self, *a: 'dev1'})()
        m.retroarch = type('R', (), {'save_dirs': {}})()
        m._session_sync_lock = threading.Lock()
        m.build_sync_inventory = lambda *scope: [
            {'rom_id': 1, 'slot': 'autosave', '_path': str(a)},
            {'rom_id': 2, 'slot': 'autosave', '_path': str(b)}]
        m.mark_all_synced = lambda **k: marked.append(1)
        m.save_download_blocked = set()
        m.enabled = False
        check('sync off: launch checks nothing', (m.conflicts_before_launch(1), sent), ([], []))
        m.enabled = True
        got = m.conflicts_before_launch(1)
        check('launch: only that game negotiated', [e['rom_id'] for e in sent], [1])
        check('launch: its conflict returned to ask', [(c['rom_id'], c['prompt']) for c in got], [(1, True)])
        check("launch: other games' conflicts kept",
              sorted(c['rom_id'] for c in m.pending_conflicts()), [1, 2])
        check('launch: nothing baselined', marked, [])


# main() replaces the real toast emitter with a no-op; pytest skips main(),
# so give REAL_EMIT its value at import too.
REAL_EMIT = sync_core._emit_game_sync_toast


def test_two_emulators():
    """Each emulator with a save folder of its own holds its own snapshot."""
    print('\ntwo emulators, two save folders')
    day = lambda n: SaveHashes(f'day{n}', f'day{n}')  # noqa: E731
    unit = lambda: SaveUnit(b'x', 'g.zip', 'x', 'x')  # noqa: E731

    def on(store, place, current, local):
        store.at(7, place)
        api = FakeApi([{'id': 'c1', 'label': 'default', 'current': current}])
        return ChannelSync(api, store).sync(7, local, unit, choose=None).kind

    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / 's.json'
        store = ChannelStore(path)
        store.at(7, 'retroarch')
        store.hold(7, 'c1', 'default', _snap(5, 'day5'))
        store.at(7, 'shadps4')
        check('the other one holds nothing yet', store.get(7).held_point(), None)
        check('...but follows the same channel', store.get(7).channel_id, 'c1')
        check('its own first save asks', on(store, 'shadps4', _snap(5, 'day5'), day(1)), 'conflict')
        store.hold(7, 'c1', 'default', _snap(10, 'day10'))
        store = ChannelStore(path)
        check('switched back: the old save is replaced, not pushed',
              on(store, 'retroarch', _snap(10, 'day10'), day(5)), 'download')
        check('...and played on since, it asks',
              on(store, 'retroarch', _snap(10, 'day10'), day(6)), 'conflict')
        check('the other is still in step',
              on(store, 'shadps4', _snap(10, 'day10'), day(10)), 'up_to_date')
        store.hold(7, 'c2', 'speedrun', _snap(11, 'run'))
        store.at(7, 'retroarch')
        check('a channel changed meanwhile is followed, held nothing from it',
              (store.get(7).channel_id, store.get(7).held_point()), ('c2', None))

        store = ChannelStore(Path(d) / 'old.json')
        store.hold(7, 'c1', 'default', _snap(5, 'day5'))
        store.at(7, 'cemu')
        check('one held before this was kept is the emulator in use\'s',
              (store.get(7).place, store.get(7).held_snapshot_id), ('cemu', 5))


def main():
    # The manager's paths record to the activity log under the default app
    # id, which is a real app's file; keep test runs out of it.
    sync_core._record_activity = lambda *a, **k: None
    global REAL_EMIT
    REAL_EMIT = sync_core._emit_game_sync_toast
    sync_core._emit_game_sync_toast = lambda *a, **k: None
    test_decide()
    test_heartbeat()
    test_rom_file_for_save()
    test_pick_channel()
    test_store()
    test_snapshot_point()
    test_read_push()
    test_push_retry()
    test_manifest()
    test_channel_sync()
    test_states()
    test_state_parts()
    test_channels_asked_for_together()
    test_older_version()
    test_out_of_date_save()
    test_session_routing()
    test_first_download_is_held()
    test_indicator_and_rejects()
    test_ask_on_conflict()
    test_launch_and_background()
    test_two_emulators()
    print()
    if FAILURES:
        print(f"{len(FAILURES)} FAILED: {FAILURES}")
        return 1
    print('all passed')
    return 0


if __name__ == '__main__':
    sys.exit(main())
