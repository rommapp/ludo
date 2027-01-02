"""PS4 on shadPS4: what it starts, getting its folders ready, and its saves.

Run with `python3 engine/tests/test_ps4_saves.py`.
"""
import datetime
import io
import json
import os
import shutil
import struct
import sys
import tempfile
import time
import types
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from romm_sync_engine import cemu_saves, proc_watch, shadps4, sync_core  # noqa: E402
import test_wii_saves as wii  # noqa: E402

check, write, FAILURES = wii.check, wii.write, wii.FAILURES
TITLE = 'CUSA00265'
WORLD = 'BedrockWorldlpxPHZ-H4p0@P1'
SETTINGS = 'BedrockUserSettingsStorage'


def sfo(**values):
    """A param.sfo with these text values."""
    keys, data, rows = b'', b'', b''
    for key, value in values.items():
        raw = value.encode() + b'\0'
        rows += struct.pack('<HHIII', len(keys), 0x0204, len(raw), len(raw), len(data))
        keys += key.encode() + b'\0'
        data += raw
    at = 20 + len(rows)
    return struct.pack('<4sIIII', b'\0PSF', 0x101, at, at + len(keys), len(values)) + rows + keys + data


SAVE_SFO = sfo(MAINTITLE='a save')


def game(root, category='gd', title=TITLE, **more):
    write(root / 'eboot.bin', b'x')
    write(root / 'sce_sys/param.sfo', sfo(CATEGORY=category, TITLE_ID=title,
                                         CONTENT_ID=f'UP0000-{title}_00-GAME000000000000', **more))


def zar(path, raw):
    """A minimal ZArchive holding sce_sys/param.sfo, not compressed."""
    names = b'\x07sce_sys\x09param.sfo'
    tree = (struct.pack('>IIII', 0x7FFFFFFF, 1, 1, 0) + struct.pack('>IIII', 0, 2, 1, 0)
            + struct.pack('>IIII', 0x80000000 | 8, 0, len(raw), 0))
    block = raw.ljust(cemu_saves._ZAR_BLOCK, b'\0')
    records = struct.pack('>Q', 0) + struct.pack('>16H', len(block) - 1, *[0] * 15)
    body, footer = b'', b''
    for part in (block, records, names, tree, b'', b''):
        footer += struct.pack('>QQ', len(body), len(part))
        body += part
    footer += bytes(32)
    write(path, body + footer + struct.pack('>QII', len(body) + 0x90, 0x61BF3A01,
                                            cemu_saves._ZAR_MAGIC))


def save(folder, name, data=b'old', marked=False):
    write(folder / name / 'db/1.ldb', data)
    write(folder / name / 'sce_sys/param.sfo', SAVE_SFO)
    if marked:
        write(folder / name / 'sce_sys/corrupted', b'')


def aged(folder, seconds):
    """Shift the times of a folder's files."""
    for p in folder.rglob('*'):
        os.utime(p, (time.time() + seconds,) * 2)


def stamp(when):
    return datetime.datetime.fromtimestamp(when, tz=datetime.timezone.utc).isoformat()


def raised(fn, *a, **k):
    try:
        fn(*a, **k)
    except (OSError, ValueError) as e:
        return type(e).__name__ if type(e) is ValueError else 'OSError'
    return None


def tree(folder):
    """Everything under a folder, empty folders with a trailing slash."""
    if not folder.exists():
        return None
    return {p.relative_to(folder).as_posix() + ('/' if p.is_dir() else ''):
            b'' if p.is_dir() else p.read_bytes() for p in folder.rglob('*')
            if p.is_file() or not any(p.iterdir())}


# ── games ───────────────────────────────────────────────────────────────────

def games(tmp):
    def starts(name, *made, files=()):
        root = tmp / 'roms' / name
        for sub, category in made:
            game(root / sub, category)
        for f in files:
            write(root / f, b'x')
        got = shadps4.resolve_rom(root)
        return got.relative_to(root).as_posix() if got else None
    check('the game at the top', starts('a', ('', 'gd')), 'eboot.bin')
    check('the game, not its update', starts('b', ('A-UPDATE', 'gp'), ('B', 'gd')), 'B/eboot.bin')
    check('not its mod or DLC', starts('c', ('B', 'gd'), ('B-mods', 'gd'), ('dlc/X', 'ac')),
          'B/eboot.bin')
    check('nor a mod beside a game that calls itself an update',
          starts('d', ('B', 'gp'), ('mods/A', 'gd')), 'B/eboot.bin')
    check('an update alone plays', starts('e', (TITLE, 'gp')), f'{TITLE}/eboot.bin')
    check('a .zar', starts('f', files=['Game.zar', 'Game-UPDATE.zar']), 'Game.zar')
    check('a .pkg when that is all there is', starts('g', files=['game.pkg', 'dlc/x.pkg']), 'game.pkg')
    check('a .pkg game with an unpacked update is not that update',
          starts('h', ('X-UPDATE', 'gp'), files=['game.pkg']), 'game.pkg')
    check('only a DLC .pkg is no game', starts('i', files=['dlc/x.pkg']), None)
    check('nothing', starts('j', files=['readme.txt']), None)
    check('a file starts itself', shadps4.resolve_rom(tmp / 'g.zar'), tmp / 'g.zar')

    ids = tmp / 'ids'
    game(ids / 'A')
    check('its save folder', shadps4.save_id(ids / 'A'), TITLE)
    game(ids / 'B', INSTALL_DIR_SAVEDATA='CUSA11111')
    check('the one it asks for', shadps4.save_id(ids / 'B'), 'CUSA11111')
    game(ids / 'C/G')
    game(ids / 'C/G-UPDATE', 'gp', INSTALL_DIR_SAVEDATA='CUSA22222')
    check("its update's word counts", shadps4.save_id(ids / 'C'), 'CUSA22222')
    zar(ids / 'Z.zar', sfo(CATEGORY='gd', TITLE_ID='CUSA33333'))
    check("a .zar's", shadps4.save_id(ids / 'Z.zar'), 'CUSA33333')
    write(ids / 'D/eboot.bin', b'x')
    check('unknown without a param.sfo', shadps4.save_id(ids / 'D'), None)
    game(ids / 'E', INSTALL_DIR_SAVEDATA='../../x')
    check('nor from a strange name', shadps4.save_id(ids / 'E'), None)
    check('a .pkg says nothing', shadps4.save_id(tmp / 'roms/g'), None)


def its_launcher(tmp):
    """The shadPS4 picked in its Qt launcher, which is what EmuDeck installs."""
    home, spec = tmp / 'deck', sync_core.STANDALONE_EMULATORS['shadps4']
    folder = home / '.local/share/shadPS4QtLauncher'
    core = home / 'versions/v0.22.0 - x - 2026-12-23/Shadps4-sdl.AppImage'
    old = home / 'versions/v0.12.5 - y - 2025-11-07/Shadps4-sdl.AppImage'
    nightly = home / 'versions/Pre-release/Shadps4-sdl.AppImage'
    window = home / 'Applications/Shadps4-qt.AppImage'
    for p in (core, old, nightly, window):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b'x')
        p.chmod(0o755)
    root = tmp / 'deckplay/Game'
    game(root)

    def pick(path, *known):
        folder.mkdir(parents=True, exist_ok=True)
        (folder / 'versions.json').write_text(json.dumps(
            [{'name': n, 'path': str(p), 'type': 0} for n, p in known]))
        (folder / 'qt_ui.ini').write_text(
            f'[main_window]\ngeometry=@ByteArray(x)\n\n[version_manager]\nversionPath={home}\n'
            f'versionSelected={path}\n\n[z]\nversionSelected=/no\n')
        return sync_core.find_standalone_executable('shadps4', spec)
    env = {k: v for k, v in os.environ.items() if not k.startswith('XDG_')}
    with mock.patch.object(Path, 'home', lambda: home), \
            mock.patch.dict(os.environ, env, clear=True), \
            mock.patch.object(sync_core, 'flatpak_app_installed', lambda _id: False), \
            mock.patch.object(shadps4, 'is_running', lambda: False):
        check('the launcher with no version yet is no emulator',
              sync_core.find_standalone_executable('shadps4', spec), '')
        check('...and nothing to say', shadps4.launcher_problem(), None)
        folder.mkdir(parents=True)
        (folder / 'qt_ui.ini').write_text('[main_window]\ngeometry=x\n')
        check('opened, with none picked', shadps4.launcher_problem(), shadps4.NO_VERSION)
        check('the version picked in it', pick(core, ('v0.22.0', core), ('v0.12.5', old)), str(core))
        builds = sync_core.find_standalone_builds('shadps4', spec)
        check('...as the picker shows it', [(b['label'], b['kind'], b['current']) for b in builds],
              [('shadPS4 (v0.22.0)', 'appimage', True)])
        check('a pre-release', pick(nightly, ('Pre-release', nightly)), str(nightly))
        check('one from before it had users is left alone', (
            pick(old, ('v0.12.5', old)), pick(old)), ('', ''))
        ra = sync_core.RetroArchInterface.__new__(sync_core.RetroArchInterface)
        ra.settings = None
        with mock.patch.object(ra, 'on_core', lambda *_a: False), \
                mock.patch.object(ra, 'core_download_support', lambda: {'available': False}), \
                mock.patch.object(ra, '_only_standalone', lambda _s: (None, None)), \
                mock.patch.object(ra, '_optional_standalone_pinned', lambda _k: False):
            row = lambda: next(e for e in ra.standalone_emulators_status() if e['key'] == 'shadps4')
            check('...and the player is told', (
                row()['installed'], row()['problem_key'], row()['problem_vars'],
                row()['platforms'] != []), (False, 'engine.ps4TooOld', {'version': '0.12'}, True))
            pick(core, ('v0.22.0', core))
            check('nothing to say once it is right', 'problem' in row(), False)
        check('one that is gone', pick(home / 'gone', ('a', core), ('b', nightly)), '')
        check('...is none', shadps4.launcher_problem(), shadps4.NO_VERSION)
        check('a name Qt wrote in its own way', pick('/x/\\xe9', ('v0.22.0', core)), str(core))
        ra = sync_core.RetroArchInterface.__new__(sync_core.RetroArchInterface)
        ra.settings, base = None, home / '.local/share/shadPS4'
        cmd = ra.build_standalone_launch_command(str(root), 'shadps4', spec, str(core))
        check('it starts where no "user" folder can take its saves', cmd,
              ['env', '-C', str(base), str(core), '--fullscreen', 'true', '-g',
               str(root / 'eboot.bin')])
        check('...and has its folders', (base / 'home/1000/savedata').is_dir(), True)
        check('its log is not kept', (shadps4.endless_log(cmd), shadps4.endless_log(
            ['env', '-C', '/x', '/opt/rpcs3'])), (True, False))


def launching(tmp):
    spec = sync_core.STANDALONE_EMULATORS['shadps4']
    exe, home = 'flatpak:net.shadps4.shadPS4', tmp / 'home'
    root = tmp / 'play/Game'
    game(root)
    ra = sync_core.RetroArchInterface.__new__(sync_core.RetroArchInterface)
    ra.settings = None
    match = sync_core.standalone_emulator_for_platform
    check('it owns the platform', match('PlayStation 4', 'ps4')[0], 'shadps4')
    check('by its name alone', match('PlayStation 4', None)[0], 'shadps4')
    check('not its neighbours', 'shadps4' in [
        (match(*p) or ('',))[0] for p in (('PlayStation 3', 'ps3'), ('PlayStation 5', 'ps5'))], False)
    with mock.patch.object(Path, 'home', lambda: home):
        base = home / '.var/app/net.shadps4.shadPS4/data/shadPS4'
        check('its folder', shadps4.data_dir(exe), base)
        check("another program's flatpak is not guessed at", shadps4.data_dir('flatpak:x.y'), None)
        cmd = ra.build_standalone_launch_command(str(root), 'shadps4', spec, exe)
        check('the command', cmd,
              ['flatpak', 'run', f'--filesystem={root.parent}:ro', '--command=shadps4',
               '--cwd=/app', 'net.shadps4.shadPS4', '--fullscreen', 'true', '-g',
               str(root / 'eboot.bin')])
        check('its folders are made before the first start',
              sorted(p.name for p in (base / 'home/1000').iterdir()),
              ['inputs', 'savedata', 'trophy'])
        saves = base / 'home/1000/savedata' / TITLE
        save(saves.with_name(TITLE + '.ludo-old'), WORLD)
        with mock.patch.object(shadps4, 'is_running', lambda: False):
            ra.build_standalone_launch_command(str(root), 'shadps4', spec, exe)
        check('a restore cut short is put right before a start', shadps4.has_save(saves), True)

        ra.standalone_emulator_status = lambda *a: {
            'key': 'shadps4', 'name': 'shadPS4', 'installed': True, 'executable': exe}
        build = lambda rom: ra.build_launch_command(  # noqa: E731
            str(rom), platform_name='PlayStation 4', platform_slug='ps4')
        write(tmp / 'play/pkg/game.pkg', b'x')
        check('a .pkg is a message', build(tmp / 'play/pkg'), (None, shadps4.PKG_MESSAGE))
        check('with a key to translate', shadps4.PKG_MESSAGE.key, 'engine.ps4NeedsUnpacked')
        (tmp / 'play/empty').mkdir()
        check('so is no game', build(tmp / 'play/empty'),
              (None, 'There is no PS4 game in this folder'))
        check('a game starts', build(root)[0][-1], str(root / 'eboot.bin'))
        ra.standalone_emulator_status = lambda *a: {
            'key': 'shadps4', 'name': 'shadPS4', 'installed': False, 'executable': None}
        check('shadPS4 missing says so', 'shadPS4 is not installed' in build(root)[1], True)
    check('its archives are unpacked', sync_core.always_unpacked('ps4'), True)
    kinds = {n: proc_watch.classify_comm(n) for n in ('shadPS4:Main', 'shadps4', 'shadPS4QtLaunche')}
    check('its process is known, its launcher window is not one', kinds,
          {'shadPS4:Main': 'shadps4', 'shadps4': 'shadps4', 'shadPS4QtLaunche': '?'})


# ── its folders ─────────────────────────────────────────────────────────────

def preparing(tmp):
    base = tmp / 'new'
    check('a first start', shadps4.prepare(base), True)
    check('and the next', shadps4.prepare(base), True)

    old = tmp / 'old'
    write(old / 'savedata/1/CUSA00001/x', b'x')
    check('old saves are left to shadPS4', (shadps4.prepare(old), (old / 'home').exists()),
          (False, False))
    trophies = tmp / 'trophies'
    write(trophies / 'game_data/CUSA00001/TrophyFiles/x', b'x')
    check('so are old trophies', (shadps4.prepare(trophies), (trophies / 'home').exists()),
          (False, False))

    def users(base, *players):
        write(base / 'users.json', json.dumps({'Users': {'user': [
            {'user_id': uid, 'player_index': i} for uid, i in players]}}).encode())
    users(tmp / 'two', (1000, 2), (1001, 1))
    check("the save folder is player 1's", shadps4.save_folder(tmp / 'two', TITLE),
          tmp / 'two/home/1001/savedata' / TITLE)
    users(tmp / 'nobody', (1000, -1))
    check('nobody is player 1', (shadps4.prepare(tmp / 'nobody'),
                                 shadps4.save_folder(tmp / 'nobody', TITLE)), (False, None))
    write(tmp / 'torn/users.json', b'{"Users": ')
    check('a file that can not be read is not "no users"',
          raised(shadps4.save_folder, tmp / 'torn', TITLE), 'OSError')
    away = tmp / 'away'
    write(away / 'config.json', json.dumps({'General': {'home_dir': str(tmp / 'card')}}).encode())
    check('a home on a card that is not in', raised(shadps4.prepare, away), 'OSError')
    check('nothing is made there', (tmp / 'card').exists(), False)
    (tmp / 'card').mkdir()
    check('and once it is', shadps4.save_folder(away, TITLE), tmp / 'card/1000/savedata' / TITLE)


# ── saves ───────────────────────────────────────────────────────────────────

class Here:
    """This device: its game, its shadPS4 and its cache."""

    def __init__(self, tmp):
        self.game, self.base = tmp / 'roms/Game', tmp / 'shadPS4'
        game(self.game)
        self.cache = tmp / 'cache'
        sync_core.cache_dir = lambda: self.cache
        shadps4.is_running = lambda: False
        self.saves = self.base / 'home/1000/savedata' / TITLE
        self.logs = []

    def manager(self):
        m = wii.manager(self.base.parent / 'saves', self.game)
        m.get_games = lambda: [{'rom_id': 7, 'platform_slug': 'ps4', 'is_downloaded': True,
                                'local_path': str(self.game)}]
        m._shadps4_data_dir = lambda: self.base
        m.retroarch.ps4_on_core = lambda: False
        m.log = self.logs.append
        return m

    def rows(self):
        return self.manager()._folder_inventory_entries()

    def sent(self):
        """The files that would go up, None when nothing would."""
        rows = self.rows()
        if not rows:
            return None
        with zipfile.ZipFile(rows[0]['_path']) as z:
            return {i.filename.removeprefix(TITLE + '/'): z.read(i) for i in z.infolist()}

    def zip(self):
        return self.cache / 'folder_saves/ps4/7' / f'{TITLE}.zip'

    def down(self, zipped):
        return wii.run_download(self.manager(), 7, zipped).get('downloaded')


def server_zip(path, files):
    with zipfile.ZipFile(path, 'w') as z:
        for name, data in files.items():
            z.writestr(name, data)
    return path


def round_trip(tmp):
    a, b_dir = Here(tmp / 'a'), tmp / 'b'
    check('no save, nothing to upload', a.rows(), [])
    save(a.saves, WORLD, b'world')
    save(a.saves, SETTINGS, b'options')
    (a.saves / WORLD / 'db/lost').mkdir()
    save(a.saves, f'sce_bu_{WORLD}', b'spare')
    write(a.base / 'temp/x', b'x')
    rows = a.rows()
    check('one autosave.zip for the game',
          [(r['rom_id'], r['slot'], r['_upload_name'], r['emulator']) for r in rows],
          [(7, 'autosave', 'autosave.zip', 'shadps4')])
    raw = Path(rows[0]['_path']).read_bytes()
    check('the same bytes each time', Path(a.rows()[0]['_path']).read_bytes(), raw)
    ours = tmp / 'ours.zip'
    ours.write_bytes(raw)
    want = {f'{WORLD}/db/1.ldb': b'world', f'{WORLD}/db/lost/': b'',
            f'{WORLD}/sce_sys/param.sfo': SAVE_SFO, f'{SETTINGS}/db/1.ldb': b'options',
            f'{SETTINGS}/sce_sys/param.sfo': SAVE_SFO}
    b = Here(b_dir)
    check('it comes down where nothing was', b.down(ours), 1)
    check('empty folders and strange names too', tree(b.saves), want)
    check('and reads back as the same save',
          [r['content_hash'] for r in b.rows()], [rows[0]['content_hash']])


def markers(tmp):
    """A sudden close leaves shadPS4's mark in one of the game's saves."""
    a = Here(tmp / 'marks')
    save(a.saves, WORLD, b'day 1')
    save(a.saves, SETTINGS, b'options')
    a.rows()
    # Settings half-written for good, and the world played on.
    save(a.saves, SETTINGS, b'opt', marked=True)
    save(a.saves, WORLD, b'day 2')
    sent = a.sent()
    check('the world still goes up', sent[f'{WORLD}/db/1.ldb'], b'day 2')
    check('the settings as packed last, not half-written', sent[f'{SETTINGS}/db/1.ldb'], b'options')
    check('never the mark', [n for n in sent if 'corrupted' in n], [])
    check('it is said in the log', any(SETTINGS in line for line in a.logs), True)
    save(a.saves, f'sce_bu_{SETTINGS}', b'old spare')
    aged(a.saves / f'sce_bu_{SETTINGS}', -1000)
    check('a spare copy older than that does not go', a.sent()[f'{SETTINGS}/db/1.ldb'], b'options')
    check('nor does the sudden close count as a new save',
          a.rows()[0]['updated_at'] < stamp(time.time() + 500), True)
    save(a.saves, f'sce_bu_{SETTINGS}', b'spare')
    aged(a.saves / f'sce_bu_{SETTINGS}', 1000)
    sent = a.sent()
    check("shadPS4's own spare copy goes when it was made since", sent[f'{SETTINGS}/db/1.ldb'], b'spare')
    check('under the save\'s name', [n for n in sent if 'sce_bu' in n], [])
    save(a.saves, f'sce_bu_{SETTINGS}', b'half', marked=True)
    check('unless that is half-written too', a.sent()[f'{SETTINGS}/db/1.ldb'], b'spare')
    shutil.rmtree(a.saves / f'sce_bu_{SETTINGS}')
    (a.saves / SETTINGS / 'sce_sys/corrupted').unlink()
    save(a.saves, SETTINGS, b'new options')
    check('it syncs again once shadPS4 is done', a.sent()[f'{SETTINGS}/db/1.ldb'], b'new options')
    save(a.saves, WORLD, b'day')
    write(a.saves / WORLD / 'sce_sys/param.sfo', b'')
    save(a.saves, SETTINGS, b'later')
    check('a save with a broken param.sfo counts as half-written',
          a.sent()[f'{WORLD}/db/1.ldb'], b'day 2')

    b = Here(tmp / 'marks-new')
    save(b.saves, WORLD, b'day 1')
    save(b.saves, SETTINGS, b'opt', marked=True)
    check('with nothing to go by, nothing goes: it would vanish elsewhere', b.sent(), None)
    save(b.saves, f'sce_bu_{SETTINGS}', b'spare')
    check('its spare copy will do then', b.sent()[f'{SETTINGS}/db/1.ldb'], b'spare')
    shutil.rmtree(b.saves / f'sce_bu_{SETTINGS}')
    b.zip().write_bytes(b'PK torn')
    check('nor with a damaged zip from before', b.rows(), [])
    b.zip().unlink()
    save(b.saves, f'sce_bu_{SETTINGS}', b'spare')
    m, forgot = b.manager(), []
    m._unit_rom_file = lambda g: {'id': 70 + g['rom_id']}
    m._save_channel_store = lambda: types.SimpleNamespace(forget=forgot.append)
    m._folder_inventory_entries()
    check('a spare copy of unknown age asks before it replaces the server\'s', forgot, [77])
    m._folder_inventory_entries()
    check('once', forgot, [77])
    (b.saves / 'stray/db').mkdir(parents=True)
    write(b.saves / 'stray/db/x', b'x')
    check('a folder that is no save holds nothing up',
          sorted({n.split('/')[0] for n in b.sent()}), [SETTINGS, WORLD])
    check('nor does it go up or stop a restore', b.down(b.zip()), 1)

    # The game was killed, and shadPS4 is about to put an old spare copy back.
    d = Here(tmp / 'marks-spare')
    save(d.saves, WORLD, b'day 5')
    d.rows()
    save(d.saves, WORLD, b'day 6', marked=True)
    save(d.saves, f'sce_bu_{WORLD}', b'day 1')
    aged(d.saves / f'sce_bu_{WORLD}', -1000)
    sync_core.RetroArchInterface._prepare_shadps4(d.base, d.game / 'eboot.bin')
    now = tree(d.saves)
    check('it gets the save synced last instead', now[f'sce_bu_{WORLD}/db/1.ldb'], b'day 5')
    check('the half-written one is left to shadPS4', now[f'{WORLD}/db/1.ldb'], b'day 6')
    kept = d.cache / 'save_backups/ps4'
    check('and both are backed up', sorted(p.read_bytes() for p in kept.glob('*/*/db/1.ldb')),
          [b'day 1', b'day 6'])
    aged(d.saves / f'sce_bu_{WORLD}', -1000)
    sync_core.RetroArchInterface._prepare_shadps4(d.base, d.game / 'eboot.bin')
    check('only when it differs', len(list(kept.iterdir())), 1)
    save(d.saves, f'sce_bu_{WORLD}', b'day 6 too')
    aged(d.saves / f'sce_bu_{WORLD}', 1000)
    sync_core.RetroArchInterface._prepare_shadps4(d.base, d.game / 'eboot.bin')
    check('a newer one stays', tree(d.saves)[f'sce_bu_{WORLD}/db/1.ldb'], b'day 6 too')

    c = Here(tmp / 'marks-only')
    save(c.saves, WORLD, b'half', marked=True)
    check('a lone half-written save is not sent', c.rows(), [])
    good = server_zip(tmp / 'good.zip', {f'{TITLE}/{WORLD}/db/1.ldb': b'server',
                                         f'{TITLE}/{WORLD}/sce_sys/param.sfo': SAVE_SFO})
    check('nor written over', (c.down(good), tree(c.saves)[f'{WORLD}/db/1.ldb']), (0, b'half'))

    e = Here(tmp / 'marks-one')
    save(e.saves, WORLD, b'day 5')
    save(e.saves, SETTINGS, b'options')
    e.rows()
    save(e.saves, WORLD, b'day 9', marked=True)
    check('one with no spare copy is not written over, the rest being whole',
          (e.down(good), tree(e.saves)[f'{WORLD}/db/1.ldb']), (0, b'day 9'))
    save(e.saves, f'sce_bu_{WORLD}', b'day 8')
    check('shadPS4 drops it itself when it has one', e.down(good), 1)

    # What another device played, then a sudden close here.
    d = Here(tmp / 'marks-after')
    save(d.saves, WORLD, b'day 1')
    d.rows()
    check('a newer save comes down', d.down(good), 1)
    save(d.saves, WORLD, b'half', marked=True)
    check('what goes up is that one, not the older one packed here',
          d.sent()[f'{WORLD}/db/1.ldb'], b'server')


def refusing(tmp):
    h = Here(tmp / 'refuse')
    save(h.saves, WORLD, b'mine')
    before = tree(h.saves)
    sfo_at = f'{TITLE}/{WORLD}/sce_sys/param.sfo'

    def refused(what, files):
        got = h.down(server_zip(tmp / 'bad.zip', files))
        check(f'refused: {what}', (got, tree(h.saves) == before), (0, True))
    refused("another game's save", {'CUSA99999/W/sce_sys/param.sfo': SAVE_SFO, 'CUSA99999/W/a': b'x'})
    refused("a real PS4's save", {f'{TITLE}/sdimg_{WORLD}': b'x', f'{TITLE}/{WORLD}.bin': b'x'})
    refused('one mixed in with ours', {sfo_at: SAVE_SFO, f'{TITLE}/{WORLD}/a': b'x',
                                      f'{TITLE}/{WORLD}.bin': b'x'})
    refused('a path out of the save', {sfo_at: SAVE_SFO, f'{TITLE}/{WORLD}/../../x': b'x'})
    refused('a save without its param.sfo', {f'{TITLE}/{WORLD}/a': b'x'})
    refused('no save at all', {'readme.txt': b'x'})
    good = server_zip(tmp / 'ok.zip', {sfo_at: SAVE_SFO, f'{TITLE}/{WORLD}/a': b'server' * 50,
                                       f'{TITLE}/{WORLD}/sce_sys/corrupted': b'',
                                       f'{TITLE}/sce_bu_{WORLD}/a': b'x'})
    raw = bytearray(good.read_bytes())
    raw[raw.index(b'server' * 50) + 3] ^= 0xFF
    (tmp / 'damaged.zip').write_bytes(raw)
    check('refused: a damaged zip', (h.down(tmp / 'damaged.zip'), tree(h.saves) == before), (0, True))

    m = h.manager()
    m._stage_save = lambda op, staged, *a: bool(staged.write_bytes(good.read_bytes()))
    op = {'rom_id': 7, 'file_name': 'autosave.zip', 'emulator': 'ps4'}
    check("refused: anything tagged a real PS4's",
          (m._restore_folder_save(op, None, None), tree(h.saves) == before), (False, True))

    shadps4.is_running = lambda: True
    check('nothing is packed while shadPS4 runs', h.rows(), [])
    check('nor restored', (h.down(good), tree(h.saves) == before), (0, True))
    shadps4.is_running = lambda: False

    write(h.game / 'sce_sys/param.sfo', b'')
    check('nor when the game can not say which it is', (h.down(good), h.rows()), (0, []))
    game(h.game)

    save(h.saves, f'sce_bu_{WORLD}', b'spare of mine')
    check('the right save lands', h.down(good), 1)
    check('without the mark, or a spare copy to undo it', sorted(tree(h.saves)),
          [f'{WORLD}/a', f'{WORLD}/sce_sys/param.sfo'])
    kept = list((h.cache / 'save_backups/ps4').rglob('1.ldb'))
    check('what was here is kept', sorted(p.read_bytes() for p in kept), [b'mine', b'spare of mine'])


def failing(tmp):
    h = Here(tmp / 'fail')
    save(h.saves, WORLD, b'mine')
    before = tree(h.saves)
    good = server_zip(tmp / 'good2.zip', {f'{TITLE}/{WORLD}/a': b'server',
                                          f'{TITLE}/{WORLD}/sce_sys/param.sfo': SAVE_SFO})
    real_write, real_rename = Path.write_bytes, os.rename

    def full(self, data):
        if '.ludo-part' in str(self):
            raise OSError(28, 'No space left on device')
        return real_write(self, data)
    with mock.patch.object(Path, 'write_bytes', full):
        check('a full disk leaves the old save', (h.down(good), tree(h.saves) == before), (0, True))
    with mock.patch.object(shadps4.shutil, 'copytree', side_effect=OSError(28, 'full')):
        check('no backup, no restore', (h.down(good), tree(h.saves) == before), (0, True))

    def stuck(src, dst):
        if '.ludo-part' in str(src):
            raise OSError(5, 'I/O error')
        return real_rename(src, dst)
    with mock.patch.object(shadps4.os, 'rename', stuck):
        check('so does a swap that fails', (h.down(good), tree(h.saves) == before), (0, True))
    check('and nothing is left beside it', [p.name for p in h.saves.parent.iterdir()], [TITLE])

    # The power went between the two renames.
    os.rename(h.saves, h.saves.with_name(TITLE + '.ludo-old'))
    shadps4.is_running = lambda: True
    shadps4.settle(h.saves)
    check('nothing moves while shadPS4 runs', h.saves.exists(), False)
    shadps4.is_running = lambda: False
    check('the old save comes back', (h.sent() or {}).get(f'{WORLD}/db/1.ldb'), b'mine')
    check('as it was', tree(h.saves), before)
    # Or after them.
    save(h.saves.with_name(TITLE + '.ludo-old'), WORLD, b'older')
    h.rows()
    check('the new one stays when it got in', (tree(h.saves), h.saves.with_name(
        TITLE + '.ludo-old').exists()), (before, False))

    # Or between them, and the game was started before Ludo was.
    os.rename(h.saves, h.saves.with_name(TITLE + '.ludo-old'))
    save(h.saves.with_name(TITLE + '.ludo-part'), WORLD, b'server')
    save(h.saves, WORLD, b'begun anew')
    h.rows()
    check('the old save comes back then too', tree(h.saves), before)
    check('with the new one kept', [p.read_bytes() for p in h.saves.parent.glob(
        '*.ludo-kept-*/*/db/1.ldb')], [b'begun anew'])

    # shadPS4 is started while the save downloads.
    m, up = h.manager(), []
    m._stage_save = lambda op, staged, *a: up.append(1) or bool(
        staged.write_bytes(good.read_bytes()))
    shadps4.is_running = lambda: bool(up)
    check('nothing is swapped under a running game', (m._restore_folder_save(
        {'rom_id': 7, 'file_name': 'autosave.zip'}, None, None), tree(h.saves) == before),
        (False, True))
    shadps4.is_running = lambda: False

    # An unfinished swap that could not be settled is not built upon.
    aside = h.saves.with_name(TITLE + '.ludo-old')
    shutil.copytree(h.saves, aside)
    settle, shadps4.settle = shadps4.settle, lambda _saves: None
    check('no restore over an unsettled one',
          raised(lambda: shadps4.restore(good, h.saves, TITLE, tmp / 'bk')) is not None, True)
    shadps4.settle = settle
    shutil.rmtree(aside)

    write(h.base / 'config.json', b'{"General": {"home_dir": 5}}')
    check('a strange config is said, not a crash',
          (h.rows(), any('Could not read' in line for line in h.logs)), ([], True))
    (h.base / 'config.json').unlink()
    h.logs.clear()

    # A folder that can't be looked at is not an empty one.
    unit = sync_core.unit_channels.Ps4Unit.__new__(sync_core.unit_channels.Ps4Unit)
    unit.m, unit.rom_id = h.manager(), 7
    kept = h.saves.with_name('kept')
    os.rename(h.saves, kept)
    check('no save here', unit.occupied({}), False)
    h.saves.symlink_to(tmp / 'card/gone/saves')
    check('a link to a card that is not in is not "no save"', unit.occupied({}), True)
    check('it is said, not taken for empty',
          (h.rows(), any('Could not read' in line for line in h.logs)), ([], True))
    check('and nothing is written', (h.down(good), h.saves.is_symlink()), (0, True))
    h.saves.unlink()
    os.rename(kept, h.saves)
    savedata = h.saves.parent
    os.rename(savedata, tmp / 'elsewhere')
    savedata.symlink_to(tmp / 'card/savedata')
    h.logs.clear()
    check('nor is a link in place of the whole savedata folder',
          (unit.occupied({}), h.rows(), any('Could not read' in line for line in h.logs)),
          (True, [], True))
    savedata.unlink()
    os.rename(tmp / 'elsewhere', savedata)
    if os.geteuid():
        os.chmod(savedata, 0)
        try:
            check('nor is one Ludo may not open', (unit.occupied({}), h.rows(), h.down(good)),
                  (True, [], 0))
        finally:
            os.chmod(savedata, 0o755)
        os.chmod(h.saves / WORLD / 'db', 0)
        try:
            check('a save it can only half read is not sent', h.rows(), [])
        finally:
            os.chmod(h.saves / WORLD / 'db', 0o755)
    check('all still here', tree(h.saves), before)


def playing(tmp):
    """Play fetches the game's save, passing over a real console's."""
    h = Here(tmp / 'play')
    m = h.manager()
    m.retroarch.save_dirs = {}
    m.retroarch.convert_to_retroarch_filename = lambda name, *a: name
    m.parent_window = None
    good = io.BytesIO()
    server_zip(good, {f'{TITLE}/{WORLD}/a': b'server', f'{TITLE}/{WORLD}/sce_sys/param.sfo': SAVE_SFO})
    rows = [{'id': 5, 'file_name': 'autosave [2026-12-22_21-17-54].zip', 'slot': 'autosave',
             'emulator': 'shadps4', 'content_hash': 'h', 'updated_at': '2026-12-22T21:17:54Z'},
            {'id': 6, 'file_name': 'Game.zip', 'slot': None, 'emulator': 'ps4',
             'content_hash': 'i', 'updated_at': '2026-12-25T10:00:00Z'}]
    m.romm_client = mock.Mock(base_url='http://romm')
    m.romm_client.session.get.return_value = mock.Mock(
        status_code=200, json=lambda: {'user_saves': rows, 'user_states': []})
    fetched = []

    def download(i, kind, target, **k):
        fetched.append(i)
        return bool(Path(target).write_bytes(good.getvalue()))
    m.romm_client.download_save_by_id = download
    m.download_saves_for_specific_game({**m.get_games()[0], 'name': 'G'})
    check("the console's newer save is passed over", fetched, [5])
    check('and ours lands', (h.saves / WORLD / 'a').is_file(), True)


def main():
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        for part in (games, its_launcher, launching, preparing, round_trip, markers, refusing, failing, playing):
            (tmp / part.__name__).mkdir()
            part(tmp / part.__name__)
    print(f"\nFAILED: {', '.join(FAILURES)}" if FAILURES else '\nall passed')
    return 1 if FAILURES else 0


if __name__ == '__main__':
    sys.exit(main())
