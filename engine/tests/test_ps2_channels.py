"""A PS2 game's card syncs through RomM's save channels (#164).

Run with `python3 engine/tests/test_ps2_channels.py`.

Ludo sent PS2 saves only through the older API, so RomM filed them under
"Older client" and clients that use channels (Argosy) never agreed with them.
The channel unit is a card holding just the game, built by Sigil as Argosy
builds it. Asserted, with a fake server and the real Sigil:

  * a card is pushed to its channel, and a second sync has nothing to do;
  * an empty channel is only started once the older path agrees this card is
    the newest, never ahead of a newer legacy save;
  * a card another device pushed is restored, and is then in sync;
  * cards that hold the same save, and blank cards, are never a conflict;
    a real difference is, and either answer settles it;
  * a game with no save here gets the channel's, at Play too, and an older
    legacy row is not restored over it;
  * nothing is written while RetroArch runs.
"""
import contextlib
import hashlib
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from romm_sync_engine import ps2_memcard as M, save_channels, sigil_saves, sync_core  # noqa: E402
from romm_sync_engine.sync_core import AutoSyncManager  # noqa: E402
from test_ps2_sync import SAVE, card_with, contents, zip_of  # noqa: E402

FAILURES = []
ID = 'BASCUS-97490'
FOLDER = 'BASCUS-97490LV5RG_00'
NEWER = {**SAVE, f'{FOLDER}/{FOLDER}': b'newer' * 100}
OTHER = {**SAVE, f'{FOLDER}/{FOLDER}': b'other' * 100}


def check(label, got, want):
    ok = got == want
    print(f"{'ok  ' if ok else 'FAIL'} {label}" + ('' if ok else f": got={got!r} want={want!r}"))
    if not ok:
        FAILURES.append(label)


class Server:
    """RomM: one game's channel, and its legacy saves through negotiate."""

    def __init__(self):
        self.current, self.saves, self.n = None, {}, 0
        self.history, self.history_asked = [], 0
        self.op, self.legacy, self.manifests = None, None, []
        self.client = self
        self.authenticated = True
        self.server_features = {'save_snapshots': True}
        self.negotiated, self.legacy_uploads, self.legacy_downloads = [], 0, 0

    # channels
    def list_channels(self, ids):
        if self.current is None:
            return []
        return [{'id': 'c1', 'label': 'default', 'rom_file_id': 51, 'is_own': True,
                 'current': self.current}] if 51 in ids else []

    def put(self, data, chash=None, ihash=None, **extra):
        self.n += 1
        self.saves[self.n] = data
        self.current = {'id': self.n, 'channel': {'id': 'c1', 'label': 'default'},
                        'kind': 'channel', 'device': {'name': 'Odin'},
                        'created_at': f'2026-12-01T10:{self.n:02}:00+00:00',
                        'save': {'id': self.n, 'identity_hash': ihash,
                                 'content_hash': chash or hashlib.md5(data).hexdigest()}}
        self.history.insert(0, self.current)
        return self.current

    def channel_history(self, channel_id):
        self.history_asked += 1
        return self.history

    def get_save_history(self, rom_id):
        return [{**s['save'], 'channel_id': s['channel']['id'], 'created_at': s['created_at'],
                 'updated_at': s['created_at']} for s in self.history], []

    def push(self, manifest, save=None, **kw):
        self.manifests.append(manifest)
        assert manifest['rom_file_id'] == 51, manifest
        want = (self.current or {}).get('id')
        assert manifest['expected_current_id'] == want
        return save_channels.PushResult('written', self.put(save.data, save.content_hash))

    def get_snapshot(self, sid, hold=False):
        return self.current

    def save_content(self, save_id):
        return self.saves[save_id]

    # the older API
    def negotiate_sync(self, device_id, inv):
        self.negotiated.append([e['rom_id'] for e in inv])
        return 's', [dict(self.op, rom_id=7, slot='autosave')] if self.op else []

    def complete_sync_session(self, *a, **k):
        return True

    def upload_save(self, *a, **k):
        self.legacy_uploads += 1
        return True

    def download_save_by_id(self, save_id, kind, target, **k):
        self.legacy_downloads += 1
        Path(target).write_bytes(self.legacy)
        return True

    def confirm_save_downloaded(self, *a, **k):
        return True


class Device:
    """One Ludo install, with its own save folder and channel store."""

    def __init__(self, tmp, name, server, mode='flat'):
        self.root = tmp / name
        self.server, self.mode = server, mode
        self.disc = tmp / 'roms' / 'ps2' / 'Rogue (USA).cue'
        self.disc.parent.mkdir(parents=True, exist_ok=True)
        self.disc.write_bytes(b'x')
        folder = {'flat': '', 'core': 'LRPS2', 'content': 'ps2'}[mode]
        self.card = self.root / 'saves' / folder / 'Rogue (USA).ps2'
        (self.root / 'saves').mkdir(parents=True)
        self.running, self.answer, self.asked = False, 'skip', 0
        m = self.m = AutoSyncManager.__new__(AutoSyncManager)
        m.log = lambda *a, **k: None
        m.romm_client = server
        m.settings = type('S', (), {'get': lambda self, *a: name})()
        m._launch_stems = {}
        m.last_uploaded = {}
        m.save_download_blocked = set()
        m.get_games = lambda: [{
            'rom_id': 7, 'platform_slug': 'ps2', 'is_downloaded': True, 'name': 'Rogue',
            'local_path': str(self.disc), 'romm_data': {'files': [
                {'id': 50, 'file_name': 'Rogue (USA).bin'},
                {'id': 51, 'file_name': 'Rogue (USA).cue'}]}}]
        m.rom_id_for_save = lambda p: 7
        m.retroarch = self
        m.is_retroarch_running = lambda: self.running
        m._disc_game = lambda rom_id, platform: (
            sigil_saves.Game(platform='ps2', title_id='SCUS-97490'), self.disc)
        m._core_for_game = lambda game: 'LRPS2'
        m._channel_states = lambda game, core: None
        store = save_channels.ChannelStore(self.root / 'channels.json')
        sync = save_channels.ChannelSync(server, store)
        self.store = store
        m._channel_sync = lambda device_id: sync
        m.mark_all_synced = lambda exclude=None: False
        m._save_upload_fingerprints = lambda: None
        m._notify_sync_result = lambda *a, **k: None
        m._upload_rejected_unchanged = lambda p: False
        m._activity_upload = lambda *a: contextlib.nullcontext()
        m.refresh_save_dirs = lambda: None
        m._folder_inventory_entries = m._eden_inventory_entries = \
            m._cemu_inventory_entries = lambda: []

        def resolve(op, path, updated=None):
            self.asked += 1
            return self.answer
        m._resolve_save_conflict = resolve

    # RetroArch
    save_dirs = property(lambda self: {'saves': str(self.root / 'saves')})
    get_save_subdir_mode = lambda self, kind: self.mode
    core_library_id = lambda self, core: 'pcsx2'
    get_core_from_platform_slug = lambda self, slug: 'ps2'
    get_emulator_info_from_path = lambda self, path: {}

    def get_save_files(self):
        return {'saves': [{'path': str(p), 'name': p.name}
                          for p in (self.root / 'saves').rglob('*.ps2')]}

    def play(self, entries):
        self.card.parent.mkdir(parents=True, exist_ok=True)
        card_with(self.card, entries, ID)

    def sync(self):
        # Fresh cache per device: the packed zips are keyed by rom.
        sync_core.cache_dir = lambda: self.root / 'cache'
        return self.m.run_negotiated_save_sync()

    def save(self):
        return contents(self.card)[FOLDER][FOLDER]


def counts(s):
    return (s['uploaded'], s['downloaded'], len(s['conflicts']), s['errors'])


@contextlib.contextmanager
def world():
    with tempfile.TemporaryDirectory() as td:
        yield Path(td), Server()


def pushed(tmp, server, entries=SAVE, name='a', **kw):
    """A device whose card is its game's channel current."""
    dev = Device(tmp, name, server, **kw)
    dev.play(entries)
    server.op = {'action': 'upload'}
    dev.sync()
    server.op = None
    return dev


def test_first_push():
    for mode in ('flat', 'core', 'content'):
        with world() as (tmp, server):
            a = Device(tmp, 'a', server, mode=mode)
            a.play(SAVE)
            server.op = {'action': 'upload'}
            check(f'{mode}: first sync pushes the card', counts(a.sync()), (1, 0, 0, 0))
            m = server.manifests[0]
            check(f'{mode}: as a neutral single unit', (m['save']['format'], m['save']['shape']),
                  ('neutral', 'SINGLE'))
            check(f'{mode}: from RetroArch with the core', (m['emulator'], m['core']),
                  ('retroarch', 'pcsx2'))
            check(f'{mode}: not through the older API', server.legacy_uploads, 0)
            s = a.sync()
            check(f'{mode}: then nothing to do', (counts(s), s['no_op']), ((0, 0, 0, 0), 1))
            check(f'{mode}: and negotiate is not told', server.negotiated[-1], [])
            a.play(NEWER)
            check(f'{mode}: played on, pushes again', counts(a.sync()), (1, 0, 0, 0))


def test_legacy_first():
    with world() as (tmp, server):
        a = Device(tmp, 'a', server)
        a.play(SAVE)
        server.op = {'action': 'no_op'}
        check('same save on the older API: the card starts the channel',
              (counts(a.sync()), server.legacy_uploads), ((1, 0, 0, 0), 0))
    with world() as (tmp, server):
        a = Device(tmp, 'a', server)
        a.play(SAVE)
        server.legacy = zip_of(NEWER)
        server.op = {'action': 'download', 'save_id': 1, 'file_name': f'{ID}.zip'}
        a.sync()
        check('a newer legacy save is restored first', (a.save(), server.current),
              (b'newer' * 100, None))
        server.op = {'action': 'no_op'}
        a.sync()
        check('and then starts the channel',
              M.save_contents(server.saves[1])[FOLDER][FOLDER], b'newer' * 100)
    for answer, want in (('local', SAVE), ('server', NEWER)):
        with world() as (tmp, server):
            a = Device(tmp, 'a', server)
            a.play(SAVE)
            a.answer = answer
            server.legacy = zip_of(NEWER)
            server.op = {'action': 'conflict', 'save_id': 1, 'file_name': f'{ID}.zip'}
            a.sync()
            check(f'legacy conflict answered {answer!r} is applied',
                  a.save() == want[f'{FOLDER}/{FOLDER}'], True)


def test_two_devices():
    with world() as (tmp, server):
        a = pushed(tmp, server)
        b = Device(tmp, 'b', server, mode='content')
        check('a device with no save gets the card', counts(b.sync()), (0, 1, 0, 0))
        check('the save is on it', b.save(), SAVE[f'{FOLDER}/{FOLDER}'])
        check('and it is in sync', counts(b.sync()), (0, 0, 0, 0))
        b.play(NEWER)
        check('played there, it pushes', counts(b.sync()), (1, 0, 0, 0))
        check('the first device downloads', counts(a.sync()), (0, 1, 0, 0))
        check('the newer save', a.save(), b'newer' * 100)
        check('keeping its old card', Path(str(a.card) + '.backup').is_file(), True)
        check('and settles', counts(a.sync()), (0, 0, 0, 0))
        a.card.unlink()
        check('a deleted card comes back', (counts(a.sync()), a.save()),
              ((0, 1, 0, 0), b'newer' * 100))
        a.card.write_bytes(M.format_card())
        check('so does one the core left empty', (counts(a.sync()), a.save()),
              ((0, 1, 0, 0), b'newer' * 100))
        a.card.unlink()
        a.m.save_download_blocked = {7}
        check('unless the user deleted it here', counts(a.sync()), (0, 0, 0, 0))


def test_conflicts():
    with world() as (tmp, server):
        pushed(tmp, server)
        b = Device(tmp, 'b', server)
        server.put(zip_of(SAVE))
        b.play(SAVE)
        s = b.sync()
        check('the same save packed differently is no conflict',
              (counts(s), b.asked), ((1, 0, 0, 0), 0))
    for label, blank in (('unformatted', b'\xff' * len(M.format_card())),
                         ('formatted, empty', M.format_card())):
        with world() as (tmp, server):
            server.put(blank)
            b = Device(tmp, 'b', server)
            check(f'{label} server card, none here: nothing written',
                  (counts(b.sync()), b.card.exists()), ((0, 0, 0, 0), False))
            b.play(SAVE)
            check(f'{label} server card never beats a save',
                  (counts(b.sync()), b.asked), ((1, 0, 0, 0), 0))
    with world() as (tmp, server):
        a = pushed(tmp, server)
        b = Device(tmp, 'b', server)
        b.play(OTHER)
        check('two real saves are a conflict', (counts(b.sync()), b.asked), ((0, 0, 1, 0), 1))
        check('nothing was touched', b.save(), b'other' * 100)
        b.answer = 'local'
        check('keeping this one pushes it', counts(b.sync()), (1, 0, 0, 0))
        check('and settles', counts(b.sync()), (0, 0, 0, 0))
        a.play(NEWER)
        a.answer = 'server'
        check('taking the other restores it', (counts(a.sync()), a.save()),
              ((0, 1, 0, 0), b'other' * 100))
        check('with the local card kept', len(list(a.card.parent.glob('*.local-*'))), 1)
        check('and settles too', counts(a.sync()), (0, 0, 0, 0))


def test_out_of_date():
    with world() as (tmp, server):
        a = pushed(tmp, server)
        a.play(NEWER)
        a.sync()
        b = Device(tmp, 'b', server)
        b.play(SAVE)
        check('a card RomM had before is updated without asking',
              (counts(b.sync()), b.asked, b.save()), ((0, 1, 0, 0), 0, a.save()))
        check('and kept beside it', len(list(b.card.parent.glob('*.local-*'))), 1)
        check('and settles', counts(b.sync()), (0, 0, 0, 0))


def test_while_running():
    with world() as (tmp, server):
        a = pushed(tmp, server)
        b = Device(tmp, 'b', server)
        b.running = True
        s = b.sync()
        check('no card is written while RetroArch runs',
              (counts(s), s.get('deferred'), b.card.exists()), ((0, 0, 0, 0), 1, False))
        b.running = False
        check('it arrives once closed', counts(b.sync()), (0, 1, 0, 0))
        a.play(NEWER)
        a.running = True
        check('a push goes up regardless', counts(a.sync()), (1, 0, 0, 0))
        # Standalone PCSX2 plays from the same card.
        old = b.save()
        b.m._pcsx2_running = lambda: 'PCSX2'
        check('nor while PCSX2 runs', (counts(b.sync()), b.save() == old), ((0, 0, 0, 0), True))
        b.m._pcsx2_running = lambda: ''
        check('until it is closed', (counts(b.sync()), b.save() == old), ((0, 1, 0, 0), False))


def test_at_play():
    with world() as (tmp, server):
        pushed(tmp, server)
        b = Device(tmp, 'b', server)
        sync_core.cache_dir = lambda: b.root / 'cache'
        check('Play fetches the channel save', b.m._save_in_channel(7, 'b'), True)
        check('onto the card', b.save(), SAVE[f'{FOLDER}/{FOLDER}'])
        server.server_features = {}
        c = Device(tmp, 'c', server)
        check('an older server has no channels', c.m._save_in_channel(7, 'c'), False)
        c.play(SAVE)
        server.op = {'action': 'upload'}
        c.sync()
        check('and keeps the older API', server.legacy_uploads, 1)
    with world() as (tmp, server):
        b = Device(tmp, 'b', server)
        check('no channel yet: the legacy row still restores',
              b.m._save_in_channel(7, 'b'), False)


def test_named_slots():
    with world() as (tmp, server):
        server.server_features = {}
        a = Device(tmp, 'a', server)
        a.play(SAVE)
        server.legacy = zip_of(NEWER)
        for name in ('checkpoint.zip', 'checkpoint.ps2'):
            op = {'action': 'download', 'rom_id': 7, 'save_id': 1,
                  'file_name': name, 'slot': 'checkpoint'}
            server.negotiate_sync = lambda d, inv: ('s', [op])
            a.sync()
            check(f'{name} leaves the active card alone',
                  (server.legacy_downloads, a.save() == SAVE[f'{FOLDER}/{FOLDER}']), (0, True))
        check('an explicitly selected PS2 save still restores',
              a.m._restore_standalone_save(dict(op, file_name='checkpoint.zip'), 'a', None)
              and a.save() == NEWER[f'{FOLDER}/{FOLDER}'], True)


def test_other_games_on_card():
    with world() as (tmp, server):
        a = pushed(tmp, server)
        a.play(SAVE)
        M.restore_zip(str(a.card), zip_of({'BASLUS-20152SYS/icon.sys': b'x'}), 'SLUS-20152')
        unit = a.m._ps2_channel_unit(a.card, 7)
        check('a unit reads as a card', FOLDER in M.save_contents(unit.data), True)


def test_listing():
    class Api:
        def __init__(self, gone=(), wrong=None):
            self.gone, self.wrong = gone, wrong

        def list_channels(self, ids):
            if any(i in self.gone for i in ids):
                return None
            return [{'id': i, 'rom_file_id': self.wrong if self.wrong else i} for i in ids]
    by_file = AutoSyncManager._list_channels_by_file
    ids = lambda got: {k: v and [c['id'] for c in v] for k, v in got.items()}
    check('channels are sorted by file', ids(by_file(Api(), [1, 2])), {1: [1], 2: [2]})
    check('a file gone from RomM only loses its own answer',
          ids(by_file(Api(gone=(2,)), [1, 2, 3])), {1: [1], 2: None, 3: [3]})
    check('a channel naming another copy of the file is still found',
          ids(by_file(Api(wrong=9), [1, 2])), {1: [1], 2: [2]})


def test_contents():
    check('a zip and a card compare equal',
          M.save_contents(zip_of(SAVE)) == {FOLDER: {k.split('/')[1]: v for k, v in SAVE.items()}},
          True)


def main():
    if not sigil_saves.available():
        print('skipped: no sigil library')
        return
    real = sync_core.cache_dir
    try:
        for name, fn in list(globals().items()):
            if name.startswith('test_') and callable(fn):
                fn()
    finally:
        sync_core.cache_dir = real
    if FAILURES:
        print(f"\n{len(FAILURES)} failure(s): {FAILURES}")
        sys.exit(1)
    print("\nall passed")


if __name__ == '__main__':
    main()
