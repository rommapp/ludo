"""Linking the rpcs3 core's dev_hdd0 and standalone RPCS3's.

Run with `python3 engine/tests/test_ps3_link.py`.
"""
import json
import os
import struct
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

sys.path.insert(0, str(Path(__file__).resolve().parent))

from romm_sync_engine import ps3_install as pi, ps3_link as pl  # noqa: E402
import test_ps3_saves as ps3  # noqa: E402

FAILURES = []
USER = 'home/00000001'


def check(name, got, want):
    ok = got == want
    print('ok  ' if ok else 'FAIL', name, '' if ok else f'\n   got  {got!r}\n   want {want!r}')
    if not ok:
        FAILURES.append(name)


def write(path, data=b'x', when=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    if when:
        os.utime(path, (when, when))


def first_start(drive):
    """What an RPCS3 leaves behind when it has only been opened."""
    write(drive / 'game/TEST12345/USRDIR/EBOOT.BIN')
    write(drive / 'game/\uff04locks/x')
    write(drive / f'{USER}/localusername', b'User')
    for d in ('savedata', 'exdata', 'trophy'):
        (drive / USER / d).mkdir(parents=True, exist_ok=True)


def tree(top):
    return {str(p.relative_to(top)): p.read_bytes() for p in sorted(top.rglob('*')) if p.is_file()}


def aside(drive):
    return sorted(drive.parent.glob('dev_hdd0.before-link-*'))


def refused(call):
    try:
        call()
    except (pl.LinkError, OSError) as e:
        return str(e)
    return ''


def pair(tmp, name):
    return tmp / name / 'core/dev_hdd0', tmp / name / 'own/dev_hdd0'


def one_side(tmp):
    core, own = pair(tmp, 'new')
    own.parent.mkdir(parents=True)
    check('neither has started', pl.plan(core, own)['state'], 'ready')
    pl.link(core, own)
    write(core / 'game/BCES00001/a', b'1')
    check('one drive from the start', (os.readlink(core), tree(own)),
          (str(own), {'game/BCES00001/a': b'1'}))
    check('linked', pl.plan(core, own), {'state': 'linked'})
    check('again: nothing to do', (pl.link(core, own), aside(core)), (own, []))

    core, own = pair(tmp, 'core empty')
    first_start(core)
    first_start(own)
    write(own / 'game/BCES00569/a')
    before = tree(own)
    check('the core was only opened', pl.plan(core, own)['state'], 'ready')
    pl.link(core, own)
    check('it links to RPCS3', (core.resolve(), tree(own)), (own.resolve(), before))
    check('its folder is set aside', [sorted(tree(a)) for a in aside(core)],
          [['game/TEST12345/USRDIR/EBOOT.BIN', 'game/\uff04locks/x', f'{USER}/localusername']])

    core, own = pair(tmp, 'own empty')
    first_start(own)
    write(core / f'{USER}/exdata/X.rap')
    write(own / f'{USER}/trophy/NPWR1/T', b't')
    pl.link(core, own)
    check('a licence is enough to be the one that stays', own.resolve(), core.resolve())
    check('trophies are brought along', (core / f'{USER}/trophy/NPWR1/T').read_bytes(), b't')


def both(tmp):
    core, own = pair(tmp, 'both')
    sd = USER + '/savedata'
    write(own / 'game/BCES00569/v', b'own')
    write(own / f'{sd}/A-1/D', b'same')
    write(own / f'{sd}/B-1/D', b'own', 1000)
    write(own / f'{sd}/C-1/D', b'own')
    write(core / 'game/BCES00569/v', b'core')
    write(core / 'game/BCES00511/v', b'core')
    write(core / f'{sd}/A-1/D', b'same')
    write(core / f'{sd}/B-1/D', b'core', 2000)
    write(core / f'{sd}/B-1/E', b'more', 1500)
    write(core / f'{sd}/C-1/D', b'core')
    write(core / f'{sd}/N-1/D', b'new')
    write(core / f'{USER}/exdata/L.rap', b'l')
    before = tree(core), tree(own)
    what = pl.plan(core, own)
    check('asked first', (what['state'], [c['name'] for c in what['conflicts']]),
          ('ask', ['B-1', 'C-1']))
    check('each side says when it was played',
          [(c['own'], c['core']) for c in what['conflicts']][0], (1000.0, 2000.0))
    check('a save left undecided stops it', bool(refused(
        lambda: pl.link(core, own, {f'{sd}/B-1': 'core'}))), True)

    real, pl.shutil.disk_usage = pl.shutil.disk_usage, lambda p: type('U', (), {'free': 10})
    picks = {f'{sd}/B-1': 'core', f'{sd}/C-1': 'own'}
    check('no room', 'space' in refused(lambda: pl.link(core, own, picks)), True)
    pl.shutil.disk_usage = real
    check('nothing was touched so far', (tree(core), tree(own)), before)

    # Cut short at every step in turn, then done for good.
    put, cuts = pl._put, 0

    def cut_after(n):
        def putting(*a, **k):
            nonlocal n
            if n == 0:
                raise OSError('cut')
            n -= 1
            put(*a, **k)
        return putting
    everything = {b'own', b'core', b'same', b'more', b'new', b'l'}
    for n in range(12):
        pl._put = cut_after(n)
        what = pl.plan(core, own)
        try:
            pl.link(core, own, {c['id']: picks[c['id']] for c in what['conflicts']})
            break
        except (pl.LinkError, OSError):
            cuts += 1
            here = set(tree(core).values()) | set(tree(own).values())
            check(f'cut after {n}: nothing is lost', everything - here, set())
    pl._put = put
    check('it was cut, and still got there', (cuts > 0, core.resolve()), (True, own.resolve()))
    check('RPCS3 has it all, its own version of a game first', tree(own), {
        'game/BCES00569/v': b'own', 'game/BCES00511/v': b'core',
        f'{sd}/A-1/D': b'same', f'{sd}/B-1/D': b'core', f'{sd}/B-1/E': b'more',
        f'{sd}/C-1/D': b'own', f'{sd}/N-1/D': b'new', f'{USER}/exdata/L.rap': b'l'})
    old = tree(aside(core)[0])
    check('the saves not picked are kept aside',
          (old[f'{pl.REPLACED}/{sd}/B-1/D'], old[f'{sd}/C-1/D']), (b'own', b'core'))


def again(tmp):
    """The same save chosen from the core twice, and an emulator started late."""
    core, own = pair(tmp, 'again')
    save = USER + '/savedata/B-1'
    write(own / save / 'D', b'own')
    write(core / save / 'D', b'core')
    write(core / 'game/BCES00511/v')
    write(core / pl.REPLACED / save / 'D', b'first time')
    seen = []
    check('a game was started during the copy', bool(refused(lambda: pl.link(
        core, own, {save: 'core'}, lambda: True, lambda *a: seen.append(a)))), True)
    check('...so nothing is linked', core.is_symlink(), False)
    check('...and both sides have what they had', (seen, (core / 'game/BCES00511/v').exists(),
          (own / save / 'D').read_bytes()), ([], True, b'own'))
    pl.link(core, own, {save: 'core'}, moved=lambda *a: seen.append(a))
    check('each game that moved is told', seen, [('BCES00511', core, own, None)])
    old = tree(aside(core)[0])
    check('both replaced saves are kept', (old[f'{pl.REPLACED}/{save}/D'], old[f'{pl.REPLACED}/{save}-2/D']),
          (b'first time', b'own'))


def game(drive, version, files, title='BCES00569'):
    for name, data in {**files, 'PARAM.SFO': ps3.param_sfo(APP_VER=version)}.items():
        write(drive / 'game' / title / name, data)


def trophies(unlocked, of=3):
    """A TROPUSR.DAT as RPCS3 writes it, with a table of each kind."""
    four = b''.join(struct.pack('>4I', 4, 0x50, i, 0) + bytes(0x50) for i in range(of))
    six = b''.join(struct.pack('>4I2I', 6, 0x60, i, 0, i, int(i < unlocked)) + bytes(0x58)
                   for i in range(of))
    at = 0x30 + 2 * 0x20
    return (struct.pack('>4I', 0x818F54AD, 0x10000, 2, 0) + bytes(32)
            + struct.pack('>4I2Q', 4, 0x50, 1, of, at, 0)
            + struct.pack('>4I2Q', 6, 0x60, 1, of, at + len(four), 0) + four + six)


def across(call):
    """``call``, as if the core's drive and RPCS3's were on two disks."""
    def crossing(a, b, **k):
        if ('/core/' in str(a)) != ('/core/' in str(b)):
            raise OSError(18, 'Invalid cross-device link')
        return call(a, b, **k)
    return crossing


def one_game(tmp):
    """A game in both: the newer version, with the DLC of either."""
    real = pl.os.rename, pl.os.link
    for disks in ('one disk', 'two disks'):
        if disks == 'two disks':
            pl.os.rename, pl.os.link = map(across, real)
        try:
            for newer in ('core', 'own'):
                where = f'{newer} newer, {disks}'
                core, own = pair(tmp, where)
                ver = {'core': '01.05', 'own': '01.05', newer: '02.17'}
                for name, drive in (('core', core), ('own', own)):
                    game(drive, ver[name], {'USRDIR/EBOOT.BIN': name.encode(),
                                            f'USRDIR/dlc/{name}.edat': name.encode()})
                    (drive / 'game/BCES00569/USRDIR' / f'empty-{name}').mkdir()
                before, seen = {'core': tree(core), 'own': tree(own)}, []
                pl.link(core, own, moved=lambda *a: seen.append(a))
                got = own / 'game/BCES00569'
                check(f'{where}: the newer game, with the DLC of both', tree(got), {
                    'PARAM.SFO': ps3.param_sfo(APP_VER='02.17'),
                    'USRDIR/EBOOT.BIN': newer.encode(),
                    'USRDIR/dlc/core.edat': b'core', 'USRDIR/dlc/own.edat': b'own'})
                check('...its empty folders too', (got / f'USRDIR/empty-{newer}').is_dir(), True)
                check('...told so', seen, [('BCES00569', core, own, newer == 'core')])
                check('...the core\'s is whole in the folder set aside',
                      tree(aside(core)[0]), before['core'])
                kept = own.parent / pl.KEPT
                check('...and RPCS3\'s beside its drive, if it lost',
                      tree(kept / 'BCES00569') if kept.exists() else None,
                      {k.removeprefix('game/BCES00569/'): v for k, v in before['own'].items()}
                      if newer == 'core' else None)
                check('...nothing half-made is left',
                      [p for p in own.rglob('*') if p.name.startswith(pl._PARTIAL)], [])
        finally:
            pl.os.rename, pl.os.link = real

    # Cut short while the files are brought, on either side.
    for newer in ('core', 'own'):
        core, own = pair(tmp, f'cut {newer}')
        game(core, '02.17' if newer == 'core' else '01.05', {'a': b'core', 'b': b'c'})
        game(own, '02.17' if newer == 'own' else '01.05', {'a': b'own', 'z': b'o'})
        before, (rename, link) = tree(own), real
        pl.os.link = lambda *a, **k: (_ for _ in ()).throw(OSError('no links'))
        copy2 = pl.shutil.copy2

        def full(src, dst, **k):
            write(Path(dst), b'half')
            raise OSError(28, 'No space left on device')
        pl.shutil.copy2 = full
        try:
            check(f'{newer} newer, disk full: said', 'No space' in refused(
                lambda: pl.link(core, own)), True)
        finally:
            pl.os.link, pl.shutil.copy2 = link, copy2
        check('...and the game is as it was', (tree(own), core.is_symlink()), (before, False))
        check('...nor while an emulator runs', (bool(refused(
            lambda: pl.link(core, own, running=lambda: True))),
            tree(own)['game/BCES00569/a']), (True, b'own'))
        pl.link(core, own)
        check('...then it goes', {k: v for k, v in tree(own / 'game/BCES00569').items()
                                  if k != 'PARAM.SFO'},
              {'a': newer.encode(), 'b': b'c', 'z': b'o'})

    # A file on one side where the other has a folder.
    core, own = pair(tmp, 'shapes')
    game(core, '01.00', {'x/deep': b'1', 'y': b'2'})
    game(own, '01.01', {'x': b'file', 'y/deep': b'3'})
    pl.link(core, own)
    got = tree(own / 'game/BCES00569')
    check('a file against a folder: the newer stays', (got['x'], got['y/deep'], len(got)),
          (b'file', b'3', 3))


def in_child(call, stop_at):
    """Run ``call`` in a process that dies, with no clean-up, at the
    ``stop_at``-th change it makes to a disk. True if it got to its end."""
    pid = os.fork()
    if pid:
        return os.waitpid(pid, 0)[1] == 0
    left = [stop_at]

    def dying(real):
        def step(*a, **k):
            left[0] -= 1
            if left[0] < 0:
                os._exit(9)
            return real(*a, **k)
        return step
    for name in ('rename', 'link', 'mkdir', 'symlink', 'unlink', 'rmdir'):
        setattr(os, name, dying(getattr(os, name)))
    try:
        call()
    finally:
        os._exit(0 if left[0] >= 0 else 9)


def killed(tmp):
    """Killed at each step in turn, then done again: always the same end."""
    save, cup = f'{USER}/savedata/BCES00001-S', f'{USER}/trophy/NPWR1_00'

    def drives(name):
        core, own = pair(tmp, name)
        game(core, '02.00', {'a': b'core', 'dlc/core': b'c'})
        game(own, '01.00', {'a': b'own', 'dlc/own': b'o'})
        game(core, '01.00', {'b': b'core', 'dlc/core': b'c'}, 'BCES00002')
        game(own, '02.00', {'b': b'own', 'dlc/own': b'o'}, 'BCES00002')
        game(core, '01.00', {'c': b'core'}, 'BCES00003')
        write(core / 'game' / pl.MARKS / 'BCES00003_v01.00', b'')
        for drive, side, n in ((core, b'core', 2), (own, b'own', 1)):
            write(drive / save / 'D', side)
            write(drive / save / 'E', b'e')
            write(drive / cup / 'TROPUSR.DAT', trophies(n))
            rec = drive.parents[1] / 'rec'
            for title in ('BCES00569', 'BCES00002', 'BCES00003'):
                if not (drive / 'game' / title).exists():
                    continue
                name = side.decode()
                pi._write_manifest(rec, drive, title, pi._manifest(
                    ['PARAM.SFO', f'dlc/{name}'], [], [name],
                    pl._version(drive / 'game' / title)))
        return core, own, pl.Link(core, own, rec / 'link.json', lambda: False, rec / 'lock',
                                  lambda *a: pi.moved(rec, *a)), rec

    def result(own, rec):
        known = [pi.manifest(rec, own, t) for t in ('BCES00569', 'BCES00002', 'BCES00003')]
        return tree(own), [(k.get('update'), sorted(k.get('dlc', [])), k.get('files'))
                           for k in known]
    core, own, link, rec = drives('not killed')
    link.answer(True, {save: 'core'})
    want = result(own, rec)
    check('both DLC, the save picked and the most trophies', (
        {k: v for k, v in want[0].items() if 'SFO' not in k and 'TROP' not in k},
        pl._unlocked(own / cup), want[1]), (
        {'game/BCES00569/a': b'core', 'game/BCES00569/dlc/core': b'c', 'game/BCES00569/dlc/own': b'o',
         'game/BCES00002/b': b'own', 'game/BCES00002/dlc/core': b'c', 'game/BCES00002/dlc/own': b'o',
         'game/BCES00003/c': b'core', f'game/{pl.MARKS}/BCES00003_v01.00': b'', f'{save}/D': b'core',
         f'{save}/E': b'e'},
        2, [('02.00', ['core', 'own'], ['PARAM.SFO', 'dlc/core', 'dlc/own'])] * 2
        + [('01.00', ['core'], ['PARAM.SFO', 'dlc/core'])]))
    real = os.rename, os.link, pl._one_disk
    for disks in ('one disk', 'two disks'):
        if disks == 'two disks':
            os.rename, os.link = map(across, real[:2])
            pl._one_disk = lambda path, folder: False
        try:
            bad, n = every_step(drives, result, want, save, disks)
        finally:
            os.rename, os.link, pl._one_disk = real
        check(f'{disks}, killed at each of {n} steps: nothing lost, and the same end',
              (bad, n > 40), ([], True))


def every_step(drives, result, want, save, disks):
    """([what went wrong], how many steps there are)."""
    bad, n = [], 0
    while True:
        core, own, link, rec = drives(f'killed {n}, {disks}')
        done = in_child(lambda: link.answer(True, {save: 'core'}), n)
        everything = [v for top in (core.parent, own.parent) for v in tree(top).values()]
        if not {b'core', b'own', b'c', b'o', trophies(1), trophies(2)} <= set(everything):
            bad.append((n, 'lost'))
        asked = link.check()
        if asked:
            halves = [d for d in (core, own) if (d / save).exists() and len(tree(d / save)) != 2]
            if halves:
                bad.append((n, 'asked about half a save'))
            link.answer(True, {c['id']: 'core' for c in asked['conflicts']})
        if result(own, rec) != want or core.resolve() != own.resolve():
            bad.append((n, 'another end'))
        if done:
            return bad, n
        n += 1


def failing(tmp):
    """A failure leaves both sides as they were, and nothing in the way."""
    def drives(name):
        core, own = pair(tmp, name)
        for title in ('BCES00001', 'BCES00002'):
            game(core, '02.00', {'a': b'core'}, title)
            game(own, '01.00', {'a': b'own'}, title)
        return core, own, (tree(core), tree(own))
    def half(own):
        return list(own.rglob('.ludo-*'))

    core, own, before = drives('second fails')
    real, calls = pl._join, []

    def second(*a):
        calls.append(a)
        real(*a)
        if len(calls) == 2:
            raise OSError(28, 'No space left on device')
    pl._join = second
    try:
        said = refused(lambda: pl.link(core, own))
    finally:
        pl._join = real
    check('the second game fails: nothing is left of the first', (
        'No space' in said, half(own), (tree(core), tree(own))), (True, [], before))

    core, own, before = drives('leftover')
    write(own / 'game' / (pl._PARTIAL + 'BCES00009') / 'big', bytes(1000))
    seen, real = [], pl._check_room
    pl._check_room = lambda room: (seen.extend(half(own)), real(room))
    try:
        pl.link(core, own)
    finally:
        pl._check_room = real
    check('what an earlier try left is gone before room is looked for', (seen, half(own)), ([], []))

    core, own, before = drives('kept')
    write(own.parent / pl.KEPT, b'a file in its place')
    told = []
    check('no place for the backup: said', bool(refused(
        lambda: pl.link(core, own, moved=lambda *a: told.append(a)))), True)
    check('...before anything changes', (told, half(own), (tree(core), tree(own))), ([], [], before))

    save = f'{USER}/savedata/BCES00001-S'
    core, own = pair(tmp, 'save fails')
    write(core / save / 'D', b'core')
    write(own / save / 'D', b'own')
    real, pl.shutil.copytree = pl.shutil.copytree, lambda *a, **k: (_ for _ in ()).throw(OSError('unreadable'))
    try:
        check('the save picked can\'t be read: said',
              'unreadable' in refused(lambda: pl.link(core, own, {save: 'core'})), True)
    finally:
        pl.shutil.copytree = real
    check('...and RPCS3\'s is still in its place', (own / save / 'D').read_bytes(), b'own')


def linked_folders(tmp):
    """Games on a card, through a link of the user's."""
    core, own = pair(tmp, 'card')
    game(core, '02.00', {'a': b'core'})
    game(own, '01.00', {'a': b'own'})
    card = tmp / 'card/sd'
    card.mkdir()
    os.rename(own / 'game', card / 'game')
    (own / 'game').symlink_to(card / 'game')

    core2, own2 = pair(tmp, 'one on a card')
    game(core2, '02.00', {'a': b'core'})
    game(own2, '01.00', {'a': b'own', 'mine': b'm'})
    os.rename(own2 / 'game/BCES00569', own2.parent / 'moved')
    (own2 / 'game/BCES00569').symlink_to('../../moved')
    pl.link(core2, own2)
    check('a game that is a link: joined', {k: v for k, v in tree(own2 / 'game/BCES00569').items()
                                           if k != 'PARAM.SFO'}, {'a': b'core', 'mine': b'm'})
    core3, own3 = pair(tmp, "the core's on a card")
    write(own3 / 'game/BCES00001/v')
    game(core3.parent / 'sd', '01.00', {'a': b'core'})
    (core3 / 'game').mkdir(parents=True)
    (core3 / 'game/BCES00569').symlink_to('../../sd/game/BCES00569')
    real, pl._one_disk = pl._one_disk, lambda path, folder: 'BCES00569' not in str(path)
    try:
        pl.link(core3, own3)
    finally:
        pl._one_disk = real
    check('a game on a card is moved as the link it is', (
        (own3 / 'game/BCES00569').is_symlink(), (own3 / 'game/BCES00569/a').read_bytes()),
        (True, b'core'))
    kept = own2.parent / pl.KEPT / 'BCES00569'
    check('...and its backup still leads to it', (kept / 'a').read_bytes(), b'own')

    pl.link(core, own)
    check('a game folder that is a link stays one', (os.readlink(own / 'game'), (
        card / 'game/BCES00569/a').read_bytes()), (str(card / 'game'), b'core'))


def empty_save(tmp):
    core, own = pair(tmp, 'empty save')
    save = f'{USER}/savedata/BCES00001-S'
    write(core / save / 'D', b'core')
    (own / save).mkdir(parents=True)
    write(own / 'game/BCES00001/v')
    check('a save folder without files is not a save', pl.plan(core, own)['conflicts'], [])
    (own / save / 'sub').mkdir()
    pl.link(core, own)
    check('...and takes the one there is', (own / save / 'D').read_bytes(), b'core')


def saves_only(tmp):
    """RPCS3 was never started: save sync alone has made its drive."""
    core, own = pair(tmp, 'saves only')
    write(own / f'{USER}/savedata/BCES00001-S/D')
    game(core, '01.00', {'a': b'core'})
    write(core / 'game' / pl.MARKS / 'BCES00569_v01.00', b'')
    pl.link(core, own)
    check('a drive without a game folder', sorted(p.name for p in (own / 'game').iterdir()),
          ['BCES00569', pl.MARKS])


def links_inside(tmp):
    """A folder of a game that the user keeps elsewhere, through a link."""
    for newer in ('core', 'own'):
        for linked in ('core', 'own'):
            core, own = pair(tmp, f'{newer} newer, {linked} linked')
            for name, drive in (('core', core), ('own', own)):
                game(drive, '02.00' if name == newer else '01.00',
                     {'USRDIR/EBOOT.BIN': name.encode(), f'USRDIR/{name}.edat': name.encode()})
                if name == linked:
                    at = drive / 'game/BCES00569/USRDIR'
                    os.rename(at, drive.parent / 'sd')
                    at.symlink_to('../../../sd')
            pl.link(core, own)
            at = own / 'game/BCES00569/USRDIR'
            check(f"{newer} newer, {linked}'s is a link: joined all the same",
                  {p.name: p.read_bytes() for p in at.iterdir()},
                  {'EBOOT.BIN': newer.encode(), 'core.edat': b'core', 'own.edat': b'own'})


def unreadable(tmp):
    """What can't be read is said, never taken for nothing."""
    def closed(folder, call):
        folder.chmod(0)
        try:
            return call()
        finally:
            folder.chmod(0o755)
    core, own = pair(tmp, 'unreadable')
    save = f'{USER}/savedata/BCES00001-S'
    for drive in (core, own):
        write(drive / save / 'D', drive.parent.name.encode())
    for drive in (core, own):
        check("a save that can't be read stops the link",
              closed(drive / save, lambda: pl.plan(core, own)['state']), 'unavailable')
    core, own = pair(tmp, 'unreadable game')
    game(core, '02.00', {'USRDIR/a': b'core'})
    game(own, '01.00', {'USRDIR/a': b'own'})
    before = tree(own)
    check('a game that can\'t be read: said', bool(closed(
        core / 'game/BCES00569/USRDIR', lambda: refused(lambda: pl.link(core, own)))), True)
    check('...and nothing changes', tree(own), before)


def cut_install(tmp):
    """An install cut short on either side is put back, then joined."""
    for side in ('core', 'own'):
        core, own = pair(tmp, f'cut install {side}')
        game(core, '02.00', {'a': b'core', 'core': b'c'})
        game(own, '01.00', {'a': b'own', 'own': b'o'})
        drive = core if side == 'core' else own
        old = pl.beside(drive) / pl.WORK / 'old/BCES00569'
        old.parent.mkdir(parents=True)
        os.rename(drive / 'game/BCES00569', old)
        pl.link(core, own)
        got = tree(own / 'game/BCES00569')
        check(f"an install cut short in {side}'s drive", (got['a'], got.get('core'), got.get('own')),
              (b'core', b'c', b'o'))


def one_left(tmp):
    """A swap was cut short, and the core is gone since."""
    core, own = pair(tmp, 'one left')
    game(own, '01.00', {'a': b'own'})
    game(own, '02.00', {'a': b'joined'}, pl._READY + 'BCES00569')
    pl.finish(None, own)
    check('the game there stays', (tree(own)['game/BCES00569/a'], list(own.rglob('.ludo-*'))),
          (b'own', []))
    game(own, '02.00', {'a': b'joined'}, pl._READY + 'BCES00002')
    pl.finish(None, own)
    check('...but one already moved away is replaced',
          tree(own)['game/BCES00002/a'], b'joined')


def left_behind(tmp):
    """Cut short, then "Keep separate": no copy of a game stays for good."""
    core, own = pair(tmp, 'left behind')
    for drive in (core, own):
        game(drive, '01.00', {'a': drive.parent.name.encode()})
    write(own / 'game' / (pl._PARTIAL + 'BCES00569') / 'big')
    pl.Link(core, own, tmp / 'left.json', lambda: False, tmp / 'lock').check()
    check('what was half-made goes at the next check', list(own.rglob('.ludo-*')), [])


def most_trophies(tmp):
    check('trophies are counted', [pl._unlocked(tmp / 'nowhere')], [0])
    for core_has, own_has, want in ((3, 1, 3), (1, 2, 2), (0, 0, 0)):
        core, own = pair(tmp, f'trophies {core_has}-{own_has}')
        at = f'{USER}/trophy/NPWR00001_00'
        for drive, n in ((core, core_has), (own, own_has)):
            write(drive / at / 'TROPUSR.DAT', trophies(n))
            write(drive / at / 'side', drive.parent.name.encode())
            write(drive / 'game/BCES00001/v')
        pl.link(core, own)
        check(f'{core_has} against {own_has}: the set with more',
              (pl._unlocked(own / at), (own / at / 'side').read_bytes()),
              (want, b'core' if core_has > own_has else b'own'))
        old = aside(core)[0]
        lost = old / pl.REPLACED / at if core_has > own_has else old / at
        check('...the other is kept', pl._unlocked(lost), min(core_has, own_has))


def other_disk(tmp):
    """A rename across disks fails; what is copied stays aside as well."""
    core, own = pair(tmp, 'disks')
    sd = USER + '/savedata'
    write(own / f'{sd}/B-1/D', b'own')
    write(core / f'{sd}/B-1/D', b'core')
    write(core / 'game/BCES00511/v', b'core')
    real = pl.os.rename

    def rename(a, b):
        if str(core) in str(a) and str(own) in str(b) or str(own) in str(a) and str(core) in str(b):
            raise OSError(18, 'Invalid cross-device link')
        return real(a, b)
    pl.os.rename = rename
    try:
        pl.link(core, own, {f'{sd}/B-1': 'core'})
    finally:
        pl.os.rename = real
    check('across disks', tree(own), {f'{sd}/B-1/D': b'core', 'game/BCES00511/v': b'core'})
    check('...both saves and the game are aside', tree(aside(core)[0]), {
        f'{sd}/B-1/D': b'core', 'game/BCES00511/v': b'core', f'{pl.REPLACED}/{sd}/B-1/D': b'own'})


def missing(tmp):
    core, own = pair(tmp, 'missing')
    write(core / 'game/BCES00511/v')
    check("a disk that isn't plugged in", pl.plan(core, own)['state'], 'unavailable')
    check('...is not replaced', (bool(refused(lambda: pl.link(core, own))), core.is_symlink()),
          (True, False))

    # A folder that can't hold links (exFAT).
    own.mkdir(parents=True)
    before = tree(core), tree(own)
    real = Path.symlink_to
    Path.symlink_to = lambda *a, **k: (_ for _ in ()).throw(PermissionError('no links'))
    try:
        check('no links on this disk: said, before anything moves',
              ('no links' in refused(lambda: pl.link(core, own)), (tree(core), tree(own))),
              (True, before))
    finally:
        Path.symlink_to = real

    core, own = pair(tmp, 'healing')
    write(own / 'game/BCES00001/v')
    link = pl.Link(core, own, tmp / 'rec/link.json', lambda: False, tmp / 'lock')
    check('ready: linked without a word', (link.check(), core.is_symlink()), (None, True))
    check('a good link is left alone', (link.heal(), core.is_symlink()), (False, True))
    own.rename(tmp / 'gone')
    said = json.loads((tmp / 'rec/link.json').read_text())
    (tmp / 'rec/link.json').write_text(json.dumps({**said, 'disk': str(tmp / 'sdcard')}))
    check('its disk is away: the link waits for it', (link.heal(), core.is_symlink()), (False, True))
    (tmp / 'rec/link.json').write_text(json.dumps(said))
    check("the user's own dead link is left alone",
          (pl.Link(core, own, tmp / 'none.json', lambda: False, tmp / 'lock').heal(),
           pl.plan(core, own)['state']), (False, 'unavailable'))
    check('the drive is gone: a folder again', (link.heal(), core.is_symlink(), tree(core)),
          (True, False, {}))
    (tmp / 'gone').rename(own)
    check('it comes back: linked again without asking', pl.plan(core, own)['state'], 'ready')


def out_of_reach(tmp):
    """Saves that can't be seen now are not "no saves"."""
    for side in (0, 1):
        drives = pair(tmp, f'card{side}')
        write(drives[side] / 'game/TEST12345/x')
        write(drives[1 - side] / f'{USER}/savedata/B-1/D')
        (drives[side] / USER).mkdir(parents=True)
        (drives[side] / USER / 'savedata').symlink_to(tmp / 'no card/savedata')
        what = pl.plan(*drives)
        check('savedata on a card that is not in', (what['state'], what.get('path')),
              ('unavailable', str(drives[side] / USER / 'savedata')))
        check('...is not replaced', (bool(refused(lambda: pl.link(*drives))),
              [d.is_symlink() for d in drives]), (True, [False, False]))
    core, own = pair(tmp, 'mounted')
    write(own / 'game/BCES00001/v')
    core.mkdir(parents=True)
    real, pl.os.path.ismount = os.path.ismount, lambda p: str(p) == str(core)
    try:
        check('a drive that is a mount point', pl.plan(core, own)['state'], 'unavailable')
    finally:
        pl.os.path.ismount = real


def cut_copy(tmp):
    """The disk fills up in the middle of a save."""
    core, own = pair(tmp, 'cut copy')
    sd = USER + '/savedata'
    write(core / f'{sd}/BCES00001-S/A', b'a')
    write(core / f'{sd}/BCES00001-S/Z', b'progress')
    write(own / 'game/BCES00511/v')
    before, during, real = tree(own), [], pl.shutil.copytree

    def full(src, dst, **k):
        write(Path(dst) / 'A', b'a')
        during.extend(p.name for p in (own / sd).iterdir())
        raise OSError(28, 'No space left on device')
    pl.shutil.copytree = full
    try:
        check('said', 'No space' in refused(lambda: pl.link(core, own)), True)
    finally:
        pl.shutil.copytree = real
    check('no half of a save is left', (tree(own), list((own / sd).iterdir())), (before, []))
    check('...nor does it pass for one while it is made',
          [n for n in during if n.startswith('BCES00001')], [])


def asking(tmp):
    """When the user is asked, and what an answer does."""
    core, own = pair(tmp, 'asking')
    sfo = ps3.param_sfo(TITLE='Jak and Daxter', TITLE_ID='BCUS98281')
    save = f'{USER}/savedata/BCUS98281-S'
    for side, drive in ((b'core', core), (b'own', own)):
        write(drive / save / 'DATA', side, 1000 if side == b'own' else 2000)
        write(drive / save / 'PARAM.SFO', sfo, 500)
    running = [False]
    link = pl.Link(core, own, tmp / 'asking.json', lambda: running[0], tmp / 'lock')
    want = {'conflicts': [{'id': save, 'name': 'Jak and Daxter', 'own': 1000.0, 'core': 2000.0}]}
    check('asked, by the name of the game', link.check(), want)
    running[0] = True
    check('never while one of them runs', link.check(), None)
    check('...nor on an answer', bool(refused(lambda: link.answer(True, {save: 'own'}))), True)
    running[0] = False
    link.answer(False)
    check('no: not asked at the next launch', (link.check(), core.is_symlink()), (None, False))
    check('...but asked again when RPCS3 is picked again', link.check(again=True), want)
    link.answer(True, {save: 'core'})
    check('yes', ((own / save / 'DATA').read_bytes(), core.is_symlink(), link.check()),
          (b'core', True, None))
    own.rename(tmp / 'lost')
    check('the drive is lost: a new one, still shared',
          (link.check(), core.is_symlink(), core.is_dir()), (None, True, True))
    check('one emulator: nothing to link',
          (pl.Link(core, None, tmp / 'x.json', lambda: False, tmp / 'lock').check(),
           pl.Link(None, own, tmp / 'x.json', lambda: False, tmp / 'lock').check()), (None, None))


def sandboxes(tmp):
    """A flatpak can't see the data of another one."""
    home, old = tmp / 'home', os.environ['HOME']
    os.environ['HOME'] = str(home)
    ra, rp = 'org.libretro.RetroArch', 'net.rpcs3.RPCS3'
    core, own = home / f'.var/app/{ra}/config/dev_hdd0', home / f'.var/app/{rp}/config/dev_hdd0'
    try:
        write(own / 'game/BCES00001/v')
        core.parent.mkdir(parents=True)
        states = [pl.plan(core, own, apps)['state'] for apps in ((ra, rp), ('', rp), (ra, ''))]
        check('RPCS3\'s drive, for a RetroArch that is a flatpak', states,
              ['unavailable', 'ready', 'unavailable'])
        link = pl.Link(core, own, tmp / 'fp.json', lambda: False, tmp / 'lock', apps=(ra, rp))
        check('left apart, without a question', (link.check(), core.is_symlink()), (None, False))
        shared = tmp / 'hdd/dev_hdd0'
        write(shared / 'game/BCES00001/v')
        check('a drive outside of both', pl.plan(core, shared, (ra, rp))['state'], 'ready')
        write(core / 'game/BCES00002/v')
        check('...and one of the core\'s own', pl.plan(core, shared, (ra, rp))['state'], 'ask')
    finally:
        os.environ['HOME'] = old


def refusals(tmp):
    """A file that can't be read, and another Ludo at work."""
    core, own = pair(tmp, 'refusals')
    save = USER + '/savedata/B-1'
    for drive in (core, own):
        write(drive / save / 'D')
    link = pl.Link(core, own, tmp / 'refusals.json', lambda: False, tmp / 'busy')
    real, pl._same = pl._same, lambda a, b: (_ for _ in ()).throw(PermissionError('unreadable'))
    try:
        said = ''
        try:
            link.check()
        except pl.LinkError as e:       # the one error a launch goes on after
            said = str(e)
        check('an unreadable save is a LinkError', 'unreadable' in said, True)
    finally:
        pl._same = real
    other = pl.ProcessLock(tmp / 'busy')
    other.acquire()
    check('another Ludo is at it: no question', link.check(), None)
    check('...and no answer', bool(refused(lambda: link.answer(True, {}))), True)
    other.release()
    link.answer(True, {})
    check('then it goes', core.is_symlink(), True)


def main():
    with tempfile.TemporaryDirectory() as td:
        for test in (one_side, both, again, one_game, killed, failing, linked_folders, empty_save,
                     saves_only, links_inside, unreadable, cut_install, one_left, left_behind,
                     most_trophies, other_disk, missing, out_of_reach, cut_copy, asking,
                     sandboxes, refusals):
            test(Path(td))
    print(f"\nFAILED: {', '.join(FAILURES)}" if FAILURES else '\nall passed')
    return 1 if FAILURES else 0


if __name__ == '__main__':
    sys.exit(main())
