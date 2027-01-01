"""Packed saves (all but PS2) sync through RomM's save channels.

Run with `python3 engine/tests/test_unit_channels.py`.

A GameCube game's .gci files, a PSP or PS3 game's SAVEDATA folders, a 3DS, Wii,
Wii U or Switch title's save folders, an Xbox game's folder on the emulated
drive, Xenia's content folder.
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
  * nothing is written while the emulator runs;
  * a save with nowhere to go yet waits, and is not fetched again every sync.
"""
import collections
import contextlib
import io
import os
import sys
import tempfile
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from romm_sync_engine import (cemu_saves, emulator_saves, ps3_games, save_channels, shadps4, sigil_saves, switch_emulators, sync_core,
                              xbox_saves, xenia)
from romm_sync_engine.sync_core import AutoSyncManager  # noqa: E402
import test_ps3_saves as ps3  # noqa: E402
import test_ps4_saves as ps4  # noqa: E402
import test_vita_saves as vita  # noqa: E402
import test_wii_saves as wii  # noqa: E402
import test_xbox360_saves as x360  # noqa: E402
import test_xbox_saves as xbox  # noqa: E402
from test_ps2_channels import Server, counts  # noqa: E402

FAILURES = []
# It writes a moment later, by when the test's folder is being deleted.
sync_core.queue_game_sync_toast = lambda *a, **k: None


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
    modes = ('core', 'content', 'flat')
    # Its save is in the inventory while RetroArch runs.
    read_while_running = True
    # Its save can be here without Ludo knowing whose it is.
    can_be_unmatched = True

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
        m._title_id_index = None
        # Never the emulators of the machine the tests run on.
        m._ps3_bases = lambda: []
        m._xenia_data_dir = m._shadps4_data_dir = lambda: None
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
    get_available_cores = lambda self: {}
    wiiu_on_core = lambda self, executable=None: False
    ps4_on_core = lambda self, executable=None: False
    core_option = lambda self, library, key: ''
    ensure_content_save_sorting = lambda self: setattr(self, 'mode', 'content')
    bios_manager = property(lambda self: type('B', (), {'system_dir': self.root / 'system'})())
    convert_to_retroarch_filename = lambda self, name, kind, folder, slot=None: name

    def get_save_files(self):
        return {'saves': [{'path': str(p), 'name': p.name}
                          for p in self.saves.rglob('*.gci')]}

    @staticmethod
    def summary():
        return {'uploaded': 0, 'downloaded': 0, 'conflicts': [], 'no_op': 0, 'errors': 0,
                '_per_game': collections.defaultdict(lambda: {'up': 0, 'down': 0})}

    def here(self):
        """Make this the device the engine's globals describe."""
        # Fresh cache per device: the packed zips are keyed by rom.
        sync_core.cache_dir = lambda: self.root / 'cache'
        os.environ['HOME'] = str(self.root)

    def sync(self):
        self.here()
        return self.m.run_negotiated_save_sync()

    def play(self, files):
        write(self.folder, files)

    def files(self):
        return {p.relative_to(self.folder).as_posix(): p.read_bytes()
                for p in self.folder.rglob('*') if p.is_file()} if self.folder.is_dir() else {}

    def wipe(self):
        for p in sorted(self.folder.rglob('*'), reverse=True):
            p.unlink() if p.is_file() else p.rmdir()

    @classmethod
    def kept(cls, files):
        """Of the files here, those a restore of OTHER leaves alone."""
        return {}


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
                                 or self.rom.parent.name)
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
                                 or self.rom.parent.name)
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
                                 or self.rom.parent.name)
        return base / 'Citra' / 'sdmc' / 'Nintendo 3DS' / ('0' * 32) / ('0' * 32)

    @classmethod
    def pack(cls, files, base='00040000/00055d00/'):
        return zipped({n.replace(cls.T, base + 'data/').replace(cls.E, base + 'extdata/'): d
                       for n, d in files.items()})

    @classmethod
    def kept(cls, files):
        return {n: d for n, d in files.items() if n.startswith(cls.E)}


class Wii(Device):
    slug, rom_ext, core, library = 'wii', '.iso', 'dolphin', 'dolphin_emu'
    stamp = ('retroarch', 'dolphin_emu')
    can_be_unmatched = False
    ONE = {'rs_save.dat': b'old' * 100}
    TWO = {**ONE, 'sub/banner.bin': b'banner'}
    NEWER = {'rs_save.dat': b'newer' * 100}
    OTHER = {'rs_save.dat': b'other' * 100}
    FOREIGN = zipped({'53545645/data/x.dat': b'z'})

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        wii.wii_disc(self.rom)

    @property
    def folder(self):
        return (Path(self.m._wii_save_base(7)) / 'User' / 'Wii' / 'title' / '00010000'
                / wii.TITLE / 'data')

    @staticmethod
    def pack(files):
        return zipped({f'{wii.TITLE}/data/{n}': d for n, d in files.items()})


class Xbox(Device):
    """On the xemu core's drive, which is an image, not a folder."""

    slug, rom_ext, core, library = 'xbox', '.xbe', 'xemu', 'xemu'
    stamp = ('retroarch', 'xemu')
    modes, read_while_running, can_be_unmatched = ('core',), False, False
    ONE = {'ABCDEF012345/save.dat': b'old' * 100}
    TWO = {**ONE, 'ABCDEF012345/more.dat': b'more'}
    NEWER = {'ABCDEF012345/save.dat': b'newer' * 100}
    OTHER = {'ABCDEF012345/save.dat': b'other' * 100}
    FOREIGN = zipped({f'{xbox.OTHER}/0001/save.bin': b'z'})

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        xbox.xbe(self.rom, xbox.GAME)
        self.image = xbox.drive(self.root / 'system' / 'xemu' / 'xbox_hdd.qcow2')

    get_available_cores = lambda self: {'xemu': 'xemu_libretro.so'}

    def play(self, files):
        self._only({**self.files(), **files})

    def _only(self, files):
        xbox.put(self.image, xbox.GAME, xbox.unit(xbox.GAME, files))

    def files(self):
        return {n: d for n, d in xbox.files(self.image, xbox.GAME).items()
                if n not in xbox.ICONS}

    def wipe(self):
        self._only({})

    @staticmethod
    def pack(files):
        return xbox_saves.to_server(xbox.unit(xbox.GAME, files))


class Ps3(Device):
    slug, rom_ext, core, library = 'ps3', '', 'rpcs3', 'rpcs3'
    stamp = ('retroarch', 'rpcs3')
    modes, read_while_running, can_be_unmatched = ('core',), False, False
    ONE = {f'{ps3.GAME}-SAVE1/DATA': b'old' * 100}
    TWO = {**ONE, f'{ps3.GAME}GD/DATA': b'game data'}
    NEWER = {f'{ps3.GAME}-SAVE1/DATA': b'newer' * 100}
    OTHER = {f'{ps3.GAME}-SAVE1/DATA': b'other' * 100}
    FOREIGN = zipped({'BCES00001X/DATA': b'z'})

    def __init__(self, tmp, name, server, **kw):
        super().__init__(tmp, name, server, **kw)
        root = tmp / 'roms' / 'ps3' / 'Dump'
        wii.write(root / 'PS3_GAME' / 'PARAM.SFO', ps3.param_sfo(TITLE_ID=ps3.GAME, TITLE='x'))
        wii.write(root / 'PS3_GAME' / 'USRDIR' / 'EBOOT.BIN', b'x' * 999)
        self.game['local_path'] = str(root)
        self.base = self.root / 'system' / 'rpcs3'
        self.m._ps3_bases = lambda: [self.base] if self.base else []

    @property
    def folder(self):
        return ps3.savedata(self.base)

    pack = staticmethod(zipped)


class Vita(Device):
    slug, rom_ext, core, library = 'psvita', '.zip', 'vita3k', 'vita3k'
    stamp = ('retroarch', 'vita3k')
    modes, read_while_running, can_be_unmatched = ('core', 'content'), False, False
    emulator_directory_map = {'vita3k': 'Vita3K'}
    ONE = {'SYS.BIN': b'old' * 100}
    TWO = {**ONE, 'SLOT/1.BIN': b'second'}
    NEWER = {'SYS.BIN': b'newer' * 100}
    OTHER = {'SYS.BIN': b'other' * 100}
    FOREIGN = zipped({'PCSB00001/SYS.BIN': b'z'})

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        vita.package(self.rom)

    @property
    def folder(self):
        return vita.savedata(self.saves / ('Vita3K' if self.mode == 'core'
                                           else self.rom.parent.name)) / vita.GAME

    @staticmethod
    def pack(files):
        return zipped({f'{vita.GAME}/{n}': d for n, d in files.items()})


class Xbox360(Device):
    slug, rom_ext, core, library = 'xbox360', '', 'xenia', 'xenia'
    stamp = ('xenia', None)
    modes, read_while_running, can_be_unmatched = ('core',), True, False
    ONE = {'Auto/Save.dat': b'old' * 100}
    TWO = {**ONE, 'Slot2/Save.dat': b'second'}
    NEWER = {'Auto/Save.dat': b'newer' * 100}
    OTHER = {'Auto/Save.dat': b'other' * 100}
    FOREIGN = zipped({'4D5307E6/00000001/Auto/Save.dat': b'z'})

    def __init__(self, tmp, name, server, **kw):
        super().__init__(tmp, name, server, **kw)
        root = tmp / 'roms' / 'xbox360' / 'Package'
        wii.write(root / x360.GAME / '00007000' / 'ABCD', x360.package(0x7000))
        self.game['local_path'] = str(root)
        self.base = self.root / 'xenia'
        x360.account(self.base, x360.XUID)
        self.m._xenia_data_dir = lambda: self.base

    folder = property(lambda self: self.base / 'content' / x360.XUID / x360.GAME / '00000001')

    @staticmethod
    def pack(files):
        return zipped({f'{x360.GAME}/00000001/{n}': d for n, d in files.items()})


class Ps4(Device):
    slug, rom_ext, core, library = 'ps4', '', 'shadps4', 'shadps4'
    stamp = ('shadps4', None)
    modes, read_while_running, can_be_unmatched = ('core',), True, False
    SFO = {f'{d}/sce_sys/param.sfo': ps4.SAVE_SFO for d in ('World@P1', 'Settings')}
    ONE = {'World@P1/db/1.ldb': b'old' * 100, **SFO}
    TWO = {**ONE, 'Settings/options.txt': b'second'}
    NEWER = {**ONE, 'World@P1/db/1.ldb': b'newer' * 100}
    OTHER = {**ONE, 'World@P1/db/1.ldb': b'other' * 100}
    FOREIGN = zipped({'CUSA99999/World/db': b'z', 'CUSA99999/World/sce_sys/param.sfo': ps4.SAVE_SFO})

    def __init__(self, tmp, name, server, **kw):
        super().__init__(tmp, name, server, **kw)
        root = tmp / 'roms' / 'ps4' / 'Folder'
        ps4.game(root)
        self.game['local_path'] = str(root)
        self.base = self.root / 'shadPS4'
        self.m._shadps4_data_dir = lambda: self.base

    folder = property(lambda self: self.base / 'home/1000/savedata' / ps4.TITLE)

    @staticmethod
    def pack(files):
        return zipped({f'{ps4.TITLE}/{n}': d for n, d in files.items()})


class WiiU(Device):
    slug, rom_ext, core, library = 'wiiu', '.wua', 'cemu', 'cemu'
    stamp = ('cemu', None)
    modes = ('core',)
    A, C = 'user/80000001/', 'user/common/'
    ONE = {A + 'save.dat': b'old' * 100}
    TWO = {**ONE, C + 'shared.dat': b'shared'}
    NEWER = {A + 'save.dat': b'newer' * 100}
    OTHER = {A + 'save.dat': b'other' * 100}
    FOREIGN = zipped({'1010ed00/user/80000001/save.dat': b'z'})

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        del self.m._cemu_inventory_entries
        self.game['romm_data']['save_target'] = '00050000/10198f00'
        self.here()
        self.mlc = cemu_saves.install_for('flatpak:info.cemu.Cemu').mlc
        cemu_saves.ensure_default_account(self.mlc)

    folder = property(lambda self: Path(self.mlc) / 'usr' / 'save' / '00050000' / '10198f00')

    @staticmethod
    def pack(files):
        return zipped({f'10198f00/{n}': d for n, d in files.items()})

    @classmethod
    def kept(cls, files):
        return {n: d for n, d in files.items() if n.startswith(cls.C)}


class WiiUCore(WiiU):
    """The same games on RetroArch's Cemu core."""

    stamp = ('retroarch', 'cemu')
    modes = ('core', 'content', 'flat')
    read_while_running = False
    can_be_unmatched = False
    wiiu_on_core = lambda self, executable=None: True

    @property
    def folder(self):
        # The core adds its own folder, except to one that is called that.
        base = {'core': self.saves / 'Cemu', 'flat': self.saves / 'Cemu',
                'content': self.saves / 'wiiu' / 'Cemu'}[self.mode]
        return base / 'mlc01' / 'usr' / 'save' / '00050000' / '10198f00'


class Switch(Device):
    """Eden, with a game that keeps an account save and a device save."""

    slug, rom_ext, core, library = 'switch', '.nsp', 'eden', 'eden'
    stamp = ('eden', None)
    modes = ('core',)
    T, USER = '010093801237C000', 'AB' * 16
    A, D = f'{USER}/{T}/', f'{"0" * 32}/{T}/'
    ONE = {A + 'save.bin': b'old' * 100}
    TWO = {**ONE, D + 'device.bin': b'device'}
    NEWER = {A + 'save.bin': b'newer' * 100}
    OTHER = {A + 'save.bin': b'other' * 100}
    FOREIGN = zipped({'0100000000010000/save.bin': b'z'})

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        del self.m._eden_inventory_entries
        self.game['romm_data']['title_id'] = self.T
        self.eden = self.root / 'eden'
        (self.folder / self.USER).mkdir(parents=True)
        self.m._eden_data_override = lambda: str(self.eden)
        self.m.carry_switch_saves = lambda: {'held': set()}

    folder = property(lambda self: self.eden / 'nand/user/save' / ('0' * 16))

    def wipe(self):
        super().wipe()
        (self.folder / self.USER).mkdir()

    @classmethod
    def pack(cls, files):
        return zipped({n.replace(cls.A, f'{cls.T}/').replace(cls.D, f'device/{cls.T}/'): d
                       for n, d in files.items()})

    @classmethod
    def kept(cls, files):
        return {n: d for n, d in files.items() if n.startswith(cls.D)}


BASE = (GameCube, Psp, N3ds)
KINDS = BASE + ((Wii, Xbox, Ps3, Vita) if sigil_saves.available() else ()) + (Xbox360, Ps4, WiiU, WiiUCore, Switch)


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
        for mode in cls.modes:
            for files, shape in ((cls.ONE, 'SINGLE'), (cls.TWO, 'MULTI')):
                shape = shape if cls is GameCube else 'FOLDER'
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


def test_rapid_restores():
    """Two different restores in one second must keep both displaced saves."""
    for cls in KINDS:
        with world() as (tmp, server):
            server.server_features = {}
            a = cls(tmp, 'a', server)
            a.play(cls.ONE)
            server.op = {'action': 'download', 'save_id': 1,
                         'file_name': 'autosave' + ('.gci' if cls is GameCube else '.zip')}
            with mock.patch('time.time', return_value=1700000000), \
                    mock.patch('time.strftime', return_value='20231114-221320'):
                for files in (cls.OTHER, cls.NEWER):
                    server.legacy = cls.pack(files)
                    a.sync()
                    check(f'{cls.slug}: primary restored', a.files() == files, True)
            kept = set()
            for path in (a.root / 'cache' / 'save_backups').rglob('*'):
                if path.is_file() and path.suffix == '.zip':
                    with zipfile.ZipFile(path) as z:
                        kept.update(z.read(n) for n in z.namelist())
                elif path.is_file():
                    kept.add(path.read_bytes())
            for old in (cls.ONE, cls.OTHER):
                check(f'{cls.slug}: prior contents recoverable',
                      set(old.values()) <= kept, True)


def test_named_slots():
    """A named checkpoint must never replace a game's one active save."""
    for cls in KINDS:
        with world() as (tmp, server):
            server.server_features = {}
            a = cls(tmp, 'a', server)
            a.play(cls.NEWER)
            server.legacy = cls.pack(cls.ONE)
            op = {'action': 'download', 'rom_id': 7, 'save_id': 1, 'slot': 'checkpoint',
                  'file_name': 'older' + ('.gci' if cls is GameCube else '.zip')}
            server.negotiate_sync = lambda d, inv: ('s', [op])
            a.sync()
            check(f'{cls.slug}: leave the named checkpoint on the server',
                  (server.legacy_downloads, a.files() == cls.NEWER), (0, True))
            check(f'{cls.slug}: a named conflict cannot replace the active save',
                  a.m._pick_tile_saves([dict(op, action='conflict')], []), [])
            check(f'{cls.slug}: an explicit restore still works',
                  a.m._restore_standalone_save(op, 'a', None) and a.files() == cls.ONE, True)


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
        for mode in cls.modes:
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
            theirs = (zipped if cls in (GameCube, Psp) else cls.pack)(dict(reversed(cls.TWO.items())))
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
            # A part of the save the server's lacks is left alone.
            kept = cls.kept(a.files())
            check(f'{cls.slug}: taking the other restores it',
                  (counts(a.sync()), a.files()), ((0, 1, 0, 0), {**kept, **cls.OTHER}))
            check(f'{cls.slug}: and settles too', counts(a.sync()), (0, 0, 0, 0))


def test_out_of_date():
    """Nothing says what this device held, but RomM had its save before."""
    for cls in KINDS:
        with world() as (tmp, server):
            a = pushed(cls, tmp, server, cls.TWO)
            a.play(cls.NEWER)
            a.sync()
            b = cls(tmp, 'b', server)
            b.play(cls.TWO)
            check(f'{cls.slug}: an older version is updated without asking',
                  (counts(b.sync()), b.asked, b.files()), ((0, 1, 0, 0), 0, a.files()))
            check(f'{cls.slug}: keeping what it had',
                  any(p.is_file() for p in (b.root / 'cache' / 'save_backups').rglob('*')), True)
            check(f'{cls.slug}: and settles', counts(b.sync()), (0, 0, 0, 0))
        with world() as (tmp, server):
            a = pushed(cls, tmp, server, cls.TWO)
            a.play(cls.NEWER)
            a.sync()
            server.history[1]['kind'] = 'branch'
            b = cls(tmp, 'b', server)
            b.play(cls.TWO)
            check(f'{cls.slug}: one that lost a race is still asked about',
                  (counts(b.sync()), b.asked), ((0, 0, 1, 0), 1))
            b.sync()
            check(f'{cls.slug}: RomM is not asked again', server.history_asked, 1)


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
        if not cls.can_be_unmatched:
            continue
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


@contextlib.contextmanager
def emulator_running(cls):
    """The emulator of a platform RetroArch has no part in."""
    module, name = {Xbox360: (xenia, 'is_running'), Ps4: (shadps4, 'is_running'), WiiU: (emulator_saves, 'cemu_is_running'),
                    WiiUCore: (emulator_saves, 'cemu_is_running'),
                    Switch: (emulator_saves, 'switch_is_running'),
                    Xbox: (xbox_saves, 'is_running'), Ps3: (ps3_games, 'is_running')}[cls]
    real = getattr(module, name)
    setattr(module, name, lambda *a, **k: True)
    try:
        yield
    finally:
        setattr(module, name, real)


def test_while_emulator_runs():
    for cls in KINDS:
        if cls in BASE or cls in (Wii, Vita):
            continue
        with world() as (tmp, server):
            a = pushed(cls, tmp, server, cls.ONE)
            b = cls(tmp, 'b', server)
            with emulator_running(cls):
                check(f'{cls.slug}: nothing is written while its emulator runs',
                      (b.sync().get('deferred'), b.files()), (1, {}))
                s = a.sync()
                check(f'{cls.slug}: and a save already here is not called missing',
                      (counts(s), s.get('deferred')), ((0, 0, 0, 0), None))
                a.play(cls.NEWER)
                check(f'{cls.slug}: a half-written save is not pushed',
                      counts(a.sync()), (0, 0, 0, 0))
            check(f'{cls.slug}: both go through after',
                  (counts(b.sync()), counts(a.sync())), ((0, 1, 0, 0), (1, 0, 0, 0)))


def waiting(cls, tmp, server, missing, arrives):
    """A save with nowhere to go, until ``arrives`` makes the place."""
    server.put(cls.pack(cls.TWO))
    b = cls(tmp, 'b', server)
    missing(b)
    fetched, real = [], server.save_content
    server.save_content = lambda i: fetched.append(i) or real(i)
    s = b.sync()
    b.sync()
    server.save_content = real
    check(f'{cls.slug}: a save with nowhere to go waits, fetched once',
          (counts(s), s.get('deferred'), len(fetched)), ((0, 0, 0, 0), 1, 1))
    check(f'{cls.slug}: and says so once', sum('restore later' in l for l in b.logs), 1)
    arrives(b)
    check(f'{cls.slug}: then lands', (counts(b.sync()), b.files()), ((0, 1, 0, 0), cls.TWO))
    check(f'{cls.slug}: and settles', counts(b.sync()), (0, 0, 0, 0))


def test_waiting():
    with world() as (tmp, server):
        waiting(Xbox360, tmp, server,
                lambda b: sync_core.shutil.rmtree(b.base / 'content'),
                lambda b: x360.account(b.base, x360.XUID))
    if Ps3 in KINDS:
        with world() as (tmp, server):
            def arrives(b):
                b.base = b.root / 'system' / 'rpcs3'
            waiting(Ps3, tmp, server, lambda b: setattr(b, 'base', None), arrives)
        with world() as (tmp, server):
            waiting(Xbox, tmp, server, lambda b: b.image.unlink(), lambda b: xbox.drive(b.image))
    with world() as (tmp, server):
        # What its first start writes is no save of the player's.
        waiting(Switch, tmp, server, lambda b: (b.folder / b.USER).rmdir(),
                lambda b: b.play(Switch.OTHER))
        check('switch: the first start\'s save was not pushed', server.manifests, [])


def test_first_boot_save():
    """With the channel gone, the first boot's save is the player's after all."""
    with world() as (tmp, server):
        server.put(Switch.pack(Switch.ONE))
        b = Switch(tmp, 'b', server)
        (b.folder / b.USER).rmdir()
        b.sync()
        b.play(Switch.OTHER)
        gone = type('R', (), {'status_code': 200,
                              'json': staticmethod(lambda: {'user_saves': []})})()
        server.base_url = 'http://romm'
        server.session = type('Http', (), {'get': staticmethod(lambda *a, **k: gone)})()
        entry = b.m._eden_awaiting_restore()[Switch.T]
        check('switch: still owed while the channel has it',
              b.m._eden_restore_still_owed(Switch.T, entry), True)
        server.current = None
        check('switch: not once it is gone',
              b.m._eden_restore_still_owed(Switch.T, entry), False)


def test_tile_guard():
    """An older save on another ROM of the tile doesn't land over the channel's."""
    for cls in (WiiU, Switch):
        with world() as (tmp, server):
            a = pushed(cls, tmp, server, cls.NEWER)
            a.game['sibling_roms'] = [{'id': 8}]
            server.legacy = cls.pack(cls.ONE)
            real = server.negotiate_sync
            server.negotiate_sync = lambda d, inv: ('s', [
                {'action': 'download', 'rom_id': 8, 'slot': 'autosave', 'save_id': 1,
                 'file_name': 'autosave.zip', 'emulator': cls.stamp[0],
                 'server_updated_at': '2030-01-01T00:00:00+00:00'}])
            a.sync()
            check(f"{cls.slug}: another version's older save is left alone",
                  (a.files(), server.legacy_downloads), (cls.NEWER, 0))
            server.negotiate_sync = real


class VersionServer(Server):
    """The channel is keyed to ``file``, a file of one version of the game."""
    file = 81

    def list_channels(self, ids):
        return [dict(c, rom_file_id=self.file) for c in super().list_channels([51])
                if self.file in ids]

    def push(self, manifest, save=None, **kw):
        self.file = manifest['rom_file_id']
        return super().push({**manifest, 'rom_file_id': 51}, save, **kw)

    def rom_files(self, rom_id):
        return {8: [{'id': 81, 'file_name': 'eboot.bin'}]}.get(rom_id)

    def negotiate_sync(self, device_id, inv):
        sid, ops = super().negotiate_sync(device_id, inv)
        return sid, [dict(op, rom_id=8) for op in ops]


class Version(Ps4):
    """Only version 8 of the game (tile 7) is on the device."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.game['_sibling_files'] = [{'id': 8}]
        self.game['_variant_downloads'] = {'8': {
            'local_path': self.game['local_path'], 'file_name': 'Folder'}}


def test_version_channel():
    with tempfile.TemporaryDirectory() as td:
        tmp, server = Path(td), VersionServer()
        pushed(Version, tmp, server, Ps4.ONE)
        check('a version saves to its own channel', (server.file, server.negotiated[0]), (81, [8]))
        b = Version(tmp, 'b', server)
        check('which another device reads', (counts(b.sync()), b.files()), ((0, 1, 0, 0), Ps4.ONE))
        check('and is in sync with', counts(b.sync()), (0, 0, 0, 0))
        b.wipe()
        b.m.save_download_blocked = {7}
        check('unless the game\'s saves were deleted here',
              (counts(b.sync()), b.files()), ((0, 0, 0, 0), {}))
        # Older Ludo filed it under the main version.
        server.file = 51
        c = Version(tmp, 'c', server)
        check('a save older Ludo left on the main version still comes down',
              (counts(c.sync()), c.files()), ((0, 1, 0, 0), Ps4.ONE))
        server.put(Ps4.FOREIGN)
        d = Version(tmp, 'd', server)
        check('but not another edition\'s', (d.sync()['downloaded'], d.files()), (0, {}))


def test_wii_whole_title():
    if Wii not in KINDS:
        return
    with world() as (tmp, server):
        server.put(zipped({f'{wii.TITLE}/data/rs_save.dat': b'phone',
                           f'{wii.TITLE}/content/title.tmd': b'installed'}))
        b = Wii(tmp, 'b', server)
        check("wii: an older client's whole title folder restores its save",
              (counts(b.sync()), b.files()), ((0, 1, 0, 0), {'rs_save.dat': b'phone'}))
        check('wii: and settles', counts(b.sync()), (0, 0, 0, 0))


def test_ps3_retrodeck():
    if Ps3 not in KINDS:
        return
    with world() as (tmp, server):
        b = Ps3(tmp, 'b', server)
        b.base = b.root / 'retrodeck' / 'rpcs3'
        b.play(Ps3.ONE)
        server.op = {'action': 'upload'}
        b.sync()
        m = server.manifests[-1]
        check("ps3: RetroDECK's save is stamped RPCS3's",
              (m['emulator'], m.get('core')), ('rpcs3', None))


def test_xbox_icons():
    if Xbox not in KINDS:
        return
    with world() as (tmp, server):
        server.put(Xbox.pack({}))
        b = Xbox(tmp, 'b', server)
        b.play(Xbox.ONE)
        b.sync()
        check('xbox: icons alone never replace a save', b.files(), Xbox.ONE)


def test_switch_device():
    with world() as (tmp, server):
        # Both clients once packed a device save under the bare title id.
        b = Switch(tmp, 'b', server)
        b.play({Switch.D + 'device.bin': b'old'})
        server.put(zipped({f'{Switch.T}/device.bin': b'phone'}))
        b.answer = 'server'
        b.sync()
        check('switch: a device save under the bare id goes to the device folder',
              b.files(), {Switch.D + 'device.bin': b'phone'})


def test_while_running():
    for cls in KINDS:
        if cls in (WiiU, Switch):
            continue  # RetroArch has no part in these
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
            if cls.read_while_running:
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
            b.here()
            server.legacy = cls.pack(cls.ONE)
            row = {'id': 9, 'file_name': 'autosave' + ('.gci' if cls is GameCube else '.zip'),
                   'updated_at': '2026-01-01T00:00:00+00:00', 'content_hash': 'x'}
            rows = [dict(row, id=10, slot='checkpoint', updated_at='2026-02-01T00:00:00+00:00')]
            details = type('R', (), {'status_code': 200, 'json': staticmethod(
                lambda: {'user_saves': rows, 'user_states': []})})()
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
            c.here()
            c.m.download_saves_for_specific_game(c.game)
            check(f'{cls.slug}: Play leaves a named save alone',
                  (c.files(), server.legacy_downloads), ({}, 0))
            rows.append(row)  # Legacy primary without a slot still restores.
            with mock.patch.object(server, 'download_save_by_id',
                                   wraps=server.download_save_by_id) as fetch:
                c.m.download_saves_for_specific_game(c.game)
                if fetch.called:
                    check(f'{cls.slug}: Play picked the older primary', fetch.call_args[0][0], 9)
            # An older Cemu or Eden row is the background sync's to restore.
            own = cls in (WiiU, WiiUCore, Switch)
            check(f'{cls.slug}: with no channel, Play restores that row',
                  (c.files(), server.legacy_downloads), ({}, 0) if own else (cls.ONE, 1))
        with world() as (tmp, server):
            b = cls(tmp, 'b', server)
            check(f'{cls.slug}: no channel yet: the legacy row still restores',
                  b.m._save_in_channel(7, 'b'), False)


def test_deleted_then_played():
    for cls in KINDS:
        with world() as (tmp, server):
            b = cls(tmp, 'b', server)
            pushed(cls, tmp, server, cls.NEWER)
            b.here()
            b.m._save_in_channel(7, 'b')
            b.sync()
            fetched = []
            pull = b.m._pull_unit_channels
            b.m._pull_unit_channels = lambda *a, **k: fetched.append(1) or pull(*a, **k)
            check(f'{cls.slug}: a save still here is not fetched at Play',
                  (b.m._save_in_channel(7, 'b'), fetched, b.files()), (True, [], cls.NEWER))
            b.wipe()
            check(f'{cls.slug}: one deleted since the sync is',
                  (b.m._save_in_channel(7, 'b'), b.files()), (True, cls.NEWER))
            b.sync()
            b.wipe()

            def offline(*a, **k):
                raise OSError('offline')
            b.m._pull_unit_channels = offline
            check(f'{cls.slug}: unreachable, no older row replaces it',
                  b.m._save_in_channel(7, 'b'), True)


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
    real, home = sync_core.cache_dir, os.environ.get('HOME')
    # Nothing here may see what runs, or is installed, on this machine.
    xenia.is_running = ps3_games.is_running = xbox_saves.is_running = lambda: False
    emulator_saves.cemu_is_running = lambda *a: False
    emulator_saves.switch_is_running = emulator_saves.eden_is_running = lambda *a: False
    emulator_saves.EDEN_DATA_DIRS = ()
    switch_emulators.active = lambda settings=None: 'eden'
    xbox_saves.standalone_hdds = lambda home=None: []
    sync_core.find_standalone_executable = lambda key, *a, **k: (
        'flatpak:info.cemu.Cemu' if key == 'cemu' else '')
    try:
        for name, fn in list(globals().items()):
            if name.startswith('test_') and callable(fn):
                fn()
    finally:
        sync_core.cache_dir = real
        if home:
            os.environ['HOME'] = home
    if FAILURES:
        print(f"\n{len(FAILURES)} failure(s): {FAILURES}")
        sys.exit(1)
    print("\nall passed")


if __name__ == '__main__':
    main()
