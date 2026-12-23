"""GameCube, PSP and 3DS saves sync through RomM's save channels.

Run with `python3 engine/tests/test_unit_channels.py`.

All are packed: a GameCube game's .gci files, a PSP game's SAVEDATA folders,
a 3DS title's data and extdata folders.
They go through the flow test_ps2_channels covers for PS2, so what is asserted
here is what differs, with a fake server and real files on disk:

  * the unit is the one Sigil builds (Argosy's): shape, format, stamp;
  * the channel is keyed to the file RomM and Argosy key it to;
  * an empty channel waits for the older path to agree;
  * another device's save lands where the emulator reads it, under every way
    RetroArch sorts saves, and in standalone PPSSPP's folder (RetroDECK);
  * the same save packed differently is no conflict; a real one is, and both
    answers settle it;
  * a save sync can't match to a game is never overwritten, nor asked about
    again every sync;
  * an older legacy row is not restored over a channel's save at Play;
  * nothing is written while the emulator runs.
"""
import collections
import contextlib
import hashlib
import io
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from romm_sync_engine import folder_saves, gamecube_saves, save_channels, sync_core  # noqa: E402
from romm_sync_engine.sync_core import AutoSyncManager  # noqa: E402
from test_ps2_channels import Server, counts  # noqa: E402

FAILURES = []


def check(label, got, want):
    ok = got == want
    print(f"{'ok  ' if ok else 'FAIL'} {label}" + ('' if ok else f": got={got!r} want={want!r}"))
    if not ok:
        FAILURES.append(label)


def gci(name, body, code=b'GALE'):
    head = bytearray(b'\xff' * 0x40)
    head[0:4], head[4:6] = code, b'01'
    head[8:40] = name.ljust(32, b'\0')
    return bytes(head) + body


def zipped(files, dirs=()):
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_STORED) as z:
        for name in dirs:
            z.writestr(zipfile.ZipInfo(name, (2026, 1, 2, 3, 4, 6)), b'')
        for name, data in files.items():
            z.writestr(zipfile.ZipInfo(name, (2026, 1, 2, 3, 4, 6)), data)
    return out.getvalue()


def write(root, files):
    for name, data in files.items():
        out = Path(root) / name
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(data)


class Device:
    """One Ludo install. Subclasses say where the emulator keeps its saves."""

    standalone = None

    def __init__(self, tmp, name, server, mode='core', files=None):
        self.root, self.server, self.mode = tmp / name, server, mode
        self.saves = self.root / 'saves'
        self.saves.mkdir(parents=True)
        self.rom = tmp / 'roms' / self.slug / f'Game (USA){self.rom_ext}'
        self.rom.parent.mkdir(parents=True, exist_ok=True)
        self.rom.write_bytes(b'x')
        self.running = self.sa_running = False
        self.answer, self.asked = 'skip', 0
        self.owner = 7
        m = self.m = AutoSyncManager.__new__(AutoSyncManager)
        self.logs = []
        m.log = lambda msg, *a, **k: self.logs.append(msg)
        m.romm_client = server
        m.settings = type('S', (), {'get': lambda self, *a: name})()
        m._launch_stems, m.last_uploaded, m.save_download_blocked = {}, {}, set()
        self.game = {
            'rom_id': 7, 'platform_slug': self.slug, 'is_downloaded': True, 'name': 'Game',
            'local_path': str(self.rom), 'file_name': self.rom.name,
            'romm_data': {'files': files or [
                {'id': 50, 'file_name': 'A manual.pdf', 'category': 'manual'},
                {'id': 51, 'file_name': self.rom.name, 'category': 'game'}]}}
        m.get_games = lambda: [self.game]
        m.rom_id_for_save = lambda p: self.owner
        m._rom_id_for_title_id = lambda t: self.owner
        m.retroarch = self
        m.is_retroarch_running = lambda: self.running
        m._ppsspp_standalone_running = lambda: self.sa_running
        m._psp_standalone_savedata_dirs = lambda: (
            [self.standalone] if self.standalone and self.standalone.is_dir() else [])
        m._core_for_game = lambda game: self.core
        m._channel_states = lambda game, core: None
        self.store = save_channels.ChannelStore(self.root / 'channels.json')
        sync = save_channels.ChannelSync(server, self.store)
        m._channel_sync = lambda device_id: sync
        m.mark_all_synced = lambda exclude=None: False
        m._save_upload_fingerprints = lambda: None
        m._notify_sync_result = lambda *a, **k: None
        m._activity_upload = lambda *a: contextlib.nullcontext()
        m.refresh_save_dirs = lambda: None
        m._wii_units = m._xbox_units = m._ps3_units = m._xbox360_units = lambda: []
        m._eden_inventory_entries = m._cemu_inventory_entries = lambda: []

        def resolve(op, path, updated=None):
            self.asked += 1
            return self.answer
        m._resolve_save_conflict = resolve

    # RetroArch
    save_dirs = property(lambda self: {'saves': str(self.saves)})
    get_save_subdir_mode = lambda self, kind: self.mode
    core_library_id = lambda self, core: self.library
    get_core_from_platform_slug = lambda self, slug: self.core
    get_emulator_info_from_path = lambda self, path: {}
    emulator_directory_map = {}
    convert_to_retroarch_filename = lambda self, name, kind, folder, slot=None: name

    def get_save_files(self):
        return {'saves': [{'path': str(p), 'name': p.name}
                          for p in self.saves.rglob('*.gci')]}

    @staticmethod
    def summary():
        return {'uploaded': 0, 'downloaded': 0, 'conflicts': [], 'no_op': 0, 'errors': 0,
                '_per_game': collections.defaultdict(lambda: {'up': 0, 'down': 0})}

    def sync(self):
        # Fresh cache per device: the packed zips are keyed by rom.
        sync_core.cache_dir = lambda: self.root / 'cache'
        return self.m.run_negotiated_save_sync()

    def play(self, files):
        write(self.folder, files)

    def files(self):
        return {p.relative_to(self.folder).as_posix(): p.read_bytes()
                for p in self.folder.rglob('*') if p.is_file()} if self.folder.is_dir() else {}

    def wipe(self):
        for p in sorted(self.folder.rglob('*'), reverse=True):
            p.unlink() if p.is_file() else p.rmdir()


class GameCube(Device):
    slug, rom_ext, core, library = 'ngc', '.rvz', 'dolphin', 'dolphin_emu'
    stamp = ('retroarch', 'dolphin_emu')
    ONE = {'01-GALE-Melee1.gci': gci(b'Melee1', b'old' * 100)}
    TWO = {**ONE, '01-GALE-Melee2.gci': gci(b'Melee2', b'second' * 40)}
    NEWER = {'01-GALE-Melee1.gci': gci(b'Melee1', b'newer' * 100)}
    OTHER = {'01-GALE-Melee1.gci': gci(b'Melee1', b'other' * 100)}
    FOREIGN = gci(b'zelda', b'z' * 90, code=b'GZLE')

    @property
    def folder(self):
        base = {'core': self.saves / 'dolphin-emu', 'content': self.saves / 'ngc',
                'flat': self.saves}[self.mode]
        if self.mode == 'content':
            base = self.saves / (self.m._content_dir_for_game(self.game)
                                 or sync_core.platform_folder_name(self.slug))
        return base / 'User' / 'GC' / 'USA' / 'Card A'

    @staticmethod
    def pack(files):
        return next(iter(files.values())) if len(files) == 1 else zipped(files)


class Psp(Device):
    slug, rom_ext, core, library = 'psp', '.iso', 'ppsspp', 'ppsspp'
    stamp = ('retroarch', 'ppsspp')
    ONE = {'ULUS10064DATA00/DATA.BIN': b'old' * 100}
    TWO = {**ONE, 'ULUS10064SETTINGS/SETTINGS.BIN': b'options'}
    NEWER = {'ULUS10064DATA00/DATA.BIN': b'newer' * 100}
    OTHER = {'ULUS10064DATA00/DATA.BIN': b'other' * 100}
    FOREIGN = zipped({'ULJM05500DATA/DATA.BIN': b'z'})

    @property
    def folder(self):
        base = {'core': self.saves / 'PPSSPP', 'flat': self.saves}.get(self.mode)
        if self.mode == 'content':
            base = self.saves / (self.m._content_dir_for_game(self.game)
                                 or sync_core.platform_folder_name(self.slug))
        return base / 'PSP' / 'SAVEDATA'

    @staticmethod
    def pack(files):
        return zipped(files)


class N3ds(Device):
    slug, rom_ext, core, library = '3ds', '.3ds', 'citra', 'Citra'
    stamp = ('retroarch', 'Citra')
    T = 'title/00040000/00055d00/data/'
    E = 'extdata/00000000/0000055D/'
    ONE = {T + '00000001/main': b'old' * 100}
    TWO = {**ONE, E + 'user/ghost': b'ghost'}
    NEWER = {T + '00000001/main': b'newer' * 100}
    OTHER = {T + '00000001/main': b'other' * 100}
    FOREIGN = zipped({'00040000/00033500/data/00000001/main': b'z'})

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.game['romm_data']['save_target'] = '00040000/00055d00'

    @property
    def folder(self):
        base = {'core': self.saves / 'Citra', 'flat': self.saves}.get(self.mode)
        if self.mode == 'content':
            base = self.saves / (self.m._content_dir_for_game(self.game)
                                 or sync_core.platform_folder_name(self.slug))
        return base / 'Citra' / 'sdmc' / 'Nintendo 3DS' / ('0' * 32) / ('0' * 32)

    @classmethod
    def pack(cls, files, base='00040000/00055d00/'):
        return zipped({n.replace(cls.T, base + 'data/').replace(cls.E, base + 'extdata/'): d
                       for n, d in files.items()})


KINDS = (GameCube, Psp, N3ds)
MODES = ('core', 'content', 'flat')


@contextlib.contextmanager
def world():
    with tempfile.TemporaryDirectory() as td:
        yield Path(td), Server()


def pushed(cls, tmp, server, files, name='a', **kw):
    """A device whose save is its game's channel current."""
    dev = cls(tmp, name, server, **kw)
    dev.play(files)
    server.op = {'action': 'upload'}
    dev.sync()
    server.op = None
    return dev


def test_first_push():
    for cls in KINDS:
        for mode in MODES:
            for files, shape in ((cls.ONE, 'SINGLE'), (cls.TWO, 'MULTI')):
                shape = 'FOLDER' if cls in (Psp, N3ds) else shape
                with world() as (tmp, server):
                    a = cls(tmp, 'a', server, mode=mode)
                    a.play(files)
                    tag = f'{cls.slug} {mode} {len(files)}'
                    server.op = {'action': 'upload'}
                    check(f'{tag}: pushed', counts(a.sync()), (1, 0, 0, 0))
                    m = server.manifests[0]
                    check(f'{tag}: the unit',
                          (m['save']['format'], m['save']['shape'], m['emulator'], m.get('core')),
                          ('neutral', shape, *cls.stamp))
                    check(f'{tag}: a zip only when it is one',
                          zipfile.is_zipfile(io.BytesIO(server.saves[1])), shape != 'SINGLE')
                    check(f'{tag}: not through the older API', server.legacy_uploads, 0)
                    s = a.sync()
                    check(f'{tag}: then nothing to do', (counts(s), s['no_op']),
                          ((0, 0, 0, 0), 1))
                    check(f'{tag}: and negotiate is not told', server.negotiated[-1], [])
                    a.play(cls.NEWER)
                    check(f'{tag}: played on, pushes again', counts(a.sync()), (1, 0, 0, 0))


def test_older_server():
    for cls in KINDS:
        with world() as (tmp, server):
            server.server_features = {}
            pushed(cls, tmp, server, cls.TWO)
            check(f'{cls.slug}: a server without channels gets the older upload',
                  (server.legacy_uploads, server.manifests), (1, []))


def test_legacy_first():
    for cls in KINDS:
        with world() as (tmp, server):
            a = cls(tmp, 'a', server)
            a.play(cls.ONE)
            server.legacy = cls.pack(cls.NEWER)
            server.op = {'action': 'download', 'save_id': 1,
                         'file_name': 'autosave' + ('.gci' if cls is GameCube else '.zip')}
            a.sync()
            check(f'{cls.slug}: a newer legacy save is restored first',
                  (a.files(), server.current), (cls.NEWER, None))
            server.op = {'action': 'no_op'}
            check(f'{cls.slug}: and then starts the channel', counts(a.sync()), (1, 0, 0, 0))


def test_two_devices():
    for cls in KINDS:
        for mode in MODES:
            tag = f'{cls.slug} {mode}'
            with world() as (tmp, server):
                a = pushed(cls, tmp, server, cls.TWO)
                b = cls(tmp, 'b', server, mode=mode)
                check(f'{tag}: a device with no save gets it',
                      (counts(b.sync()), b.files()), ((0, 1, 0, 0), cls.TWO))
                check(f'{tag}: and is in sync', counts(b.sync()), (0, 0, 0, 0))
                b.play(cls.NEWER)
                check(f'{tag}: played there, it pushes', counts(b.sync()), (1, 0, 0, 0))
                check(f'{tag}: the first downloads',
                      (counts(a.sync()), a.files()), ((0, 1, 0, 0), {**cls.TWO, **cls.NEWER}))
                check(f'{tag}: keeping what it had',
                      any(p.is_file() for p in (a.root / 'cache' / 'save_backups').rglob('*')),
                      True)
                check(f'{tag}: and settles', counts(a.sync()), (0, 0, 0, 0))
                a.wipe()
                check(f'{tag}: a deleted save comes back',
                      (counts(a.sync()), a.files()), ((0, 1, 0, 0), {**cls.TWO, **cls.NEWER}))
                a.wipe()
                a.m.save_download_blocked = {7}
                check(f'{tag}: unless the user deleted it here',
                      (counts(a.sync()), a.files()), ((0, 0, 0, 0), {}))


def test_lone_gci_name():
    with world() as (tmp, server):
        server.put(GameCube.ONE['01-GALE-Melee1.gci'])
        b = GameCube(tmp, 'b', server)
        b.sync()
        check('a lone GCI gets Dolphin\'s own name', set(b.files()), set(GameCube.ONE))


def test_conflicts():
    for cls in KINDS:
        with world() as (tmp, server):
            # Other bytes, other names order, folder entries: another client's zip.
            theirs = (cls.pack if cls is N3ds else zipped)(dict(reversed(cls.TWO.items())))
            server.put(theirs, chash='from-another-client')
            b = cls(tmp, 'b', server)
            b.play(cls.TWO)
            check(f'{cls.slug}: the same save packed differently is no conflict',
                  (counts(b.sync()), b.asked), ((1, 0, 0, 0), 0))
        with world() as (tmp, server):
            a = pushed(cls, tmp, server, cls.TWO)
            b = cls(tmp, 'b', server)
            b.play(cls.OTHER)
            check(f'{cls.slug}: two real saves are a conflict',
                  (counts(b.sync()), b.asked), ((0, 0, 1, 0), 1))
            check(f'{cls.slug}: nothing was touched', b.files(), cls.OTHER)
            if cls is GameCube:
                _keys, pending = b.m._run_channel_save_sync(
                    b.m.build_sync_inventory(), 'b', b.summary())
                check('its GCIs stay pending',
                      str(b.folder / '01-GALE-Melee1.gci') in pending, True)
            b.answer = 'local'
            check(f'{cls.slug}: keeping this one pushes it', counts(b.sync()), (1, 0, 0, 0))
            check(f'{cls.slug}: and settles', counts(b.sync()), (0, 0, 0, 0))
            a.play(cls.NEWER)
            a.answer = 'server'
            # A 3DS save without extdata leaves the extdata here alone.
            kept = {n: d for n, d in a.files().items() if cls is N3ds and n.startswith(cls.E)}
            check(f'{cls.slug}: taking the other restores it',
                  (counts(a.sync()), a.files()), ((0, 1, 0, 0), {**kept, **cls.OTHER}))
            check(f'{cls.slug}: and settles too', counts(a.sync()), (0, 0, 0, 0))


def test_wrong_saves():
    for cls in KINDS:
        with world() as (tmp, server):
            a = pushed(cls, tmp, server, cls.ONE)
            server.put(cls.FOREIGN)
            check(f"{cls.slug}: another game's save is refused",
                  (counts(a.sync()), a.files()), ((0, 0, 0, 1), cls.ONE))
            server.put(b'garbage')
            check(f'{cls.slug}: so is one that is no save',
                  (counts(a.sync()), a.files()), ((0, 0, 0, 1), cls.ONE))
        with world() as (tmp, server):
            pushed(cls, tmp, server, cls.NEWER)
            b = cls(tmp, 'b', server)
            b.play(cls.ONE)
            b.owner = None
            fetched = []
            real = server.save_content
            server.save_content = lambda i: fetched.append(i) or real(i)
            check(f'{cls.slug}: a save Ludo cannot match is not overwritten',
                  (counts(b.sync()), b.files()), ((0, 0, 0, 0), cls.ONE))
            b.sync()
            check(f'{cls.slug}: nor fetched again every sync', len(fetched), 1)


def test_while_running():
    for cls in KINDS:
        with world() as (tmp, server):
            a = pushed(cls, tmp, server, cls.ONE)
            b = cls(tmp, 'b', server)
            b.running = True
            s = b.sync()
            check(f'{cls.slug}: nothing is written while RetroArch runs',
                  (counts(s), s.get('deferred'), b.files()), ((0, 0, 0, 0), 1, {}))
            b.running = False
            check(f'{cls.slug}: it arrives once closed', counts(b.sync()), (0, 1, 0, 0))
            a.play(cls.NEWER)
            a.running = True
            check(f'{cls.slug}: a push goes up regardless', counts(a.sync()), (1, 0, 0, 0))


def test_standalone_ppsspp():
    with world() as (tmp, server):
        a = pushed(Psp, tmp, server, Psp.ONE)
        b = Psp(tmp, 'b', server)
        b.standalone = b.root / 'sa' / 'PSP' / 'SAVEDATA'
        b.standalone.mkdir(parents=True)
        b.sa_running = True
        check('PPSSPP running holds the restore back', b.sync().get('deferred'), 1)
        b.sa_running = False
        check('it is restored', counts(b.sync()), (0, 1, 0, 0))
        name = next(iter(Psp.ONE))
        check("into RetroArch's folder and PPSSPP's",
              (b.files(), (b.standalone / name).read_bytes()), (Psp.ONE, Psp.ONE[name]))
        write(b.standalone, Psp.NEWER)
        check('played in PPSSPP, it pushes', counts(b.sync()), (1, 0, 0, 0))
        m = server.manifests[-1]
        check('as PPSSPP', (m['emulator'], m.get('core')), ('ppsspp', None))
        check('and reaches the other device', (counts(a.sync()), a.files()),
              ((0, 1, 0, 0), Psp.NEWER))


def test_3ds_older_zip():
    with world() as (tmp, server):
        server.put(N3ds.pack(N3ds.TWO, base=''), chash='older-client')
        a, b = N3ds(tmp, 'a', server), N3ds(tmp, 'b', server)
        b.play(N3ds.TWO)
        check('3ds: an older client\'s zip of the same save is no conflict',
              (b.sync()['conflicts'], b.asked), ([], 0))
        server.put(N3ds.pack(N3ds.TWO, base=''), chash='older-client')
        check('3ds: and restores', (counts(a.sync()), a.files()), ((0, 1, 0, 0), N3ds.TWO))
        check('3ds: then is in sync', counts(a.sync()), (0, 0, 0, 0))


def test_at_play():
    for cls in KINDS:
        with world() as (tmp, server):
            pushed(cls, tmp, server, cls.NEWER)
            b = cls(tmp, 'b', server)
            sync_core.cache_dir = lambda: b.root / 'cache'
            server.legacy = cls.pack(cls.ONE)
            row = {'id': 9, 'file_name': 'autosave' + ('.gci' if cls is GameCube else '.zip'),
                   'updated_at': '2026-01-01T00:00:00+00:00', 'content_hash': 'x'}
            details = type('R', (), {'status_code': 200, 'json': staticmethod(
                lambda: {'user_saves': [row], 'user_states': []})})()
            server.base_url = 'http://romm'
            server.session = type('Http', (), {'get': staticmethod(lambda *a, **k: details)})()
            b.m.parent_window = None
            b.m._content_dir_for_game = lambda g: None
            b.m.download_enabled = True
            b.m.download_saves_for_specific_game(b.game)
            check(f'{cls.slug}: Play fetches the channel save, not the older row',
                  (b.files(), server.legacy_downloads), (cls.NEWER, 0))
            server.current = None
            c = cls(tmp, 'c', server)
            c.m.parent_window, c.m.download_enabled = None, True
            c.m._content_dir_for_game = lambda g: None
            sync_core.cache_dir = lambda: c.root / 'cache'
            c.m.download_saves_for_specific_game(c.game)
            check(f'{cls.slug}: with no channel, Play restores that row',
                  (c.files(), server.legacy_downloads), (cls.ONE, 1))
        with world() as (tmp, server):
            b = cls(tmp, 'b', server)
            check(f'{cls.slug}: no channel yet: the legacy row still restores',
                  b.m._save_in_channel(7, 'b'), False)


def test_rom_file():
    pick = lambda names, stem=None: (save_channels.rom_file_for_game(
        [f if isinstance(f, dict) else {'id': i, 'file_name': f}
         for i, f in enumerate(names)], stem) or {}).get('file_name')
    check('the launched file', pick(['A.rvz', 'B.rvz'], 'B'), 'B.rvz')
    check('a playlist when it is what boots', pick(['A.rvz', 'Game.m3u'], 'Game'), 'Game.m3u')
    check('a playlist RomM lacks: the first disc',
          pick(['Game (Disc 2).rvz', 'Game (Disc 1).rvz'], 'Game'), 'Game (Disc 1).rvz')
    check('the sheet, not its track', pick(['A.bin', 'A.cue'], 'A'), 'A.cue')
    check('a sheet before other files', pick(['A.bin', 'B.cue']), 'B.cue')
    check('no m3u before the discs', pick(['B.m3u', 'A.iso']), 'A.iso')
    check('never a manual, an update or a missing file', pick([
        {'id': 1, 'file_name': 'A.pdf', 'category': 'manual'},
        {'id': 2, 'file_name': 'B.iso', 'missing_from_fs': True},
        {'id': 3, 'file_name': 'C.iso', 'category': None}]), 'C.iso')
    check('nothing to key to', pick([]), None)


def main():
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
