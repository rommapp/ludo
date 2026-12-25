"""Linking the rpcs3 core's dev_hdd0 and standalone RPCS3's.

Run with `python3 engine/tests/test_ps3_link.py`.
"""
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

sys.path.insert(0, str(Path(__file__).resolve().parent))

from romm_sync_engine import ps3_link as pl  # noqa: E402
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
    check('each game that moved is told', seen, [('BCES00511', core, own)])
    old = tree(aside(core)[0])
    check('both replaced saves are kept', (old[f'{pl.REPLACED}/{save}/D'], old[f'{pl.REPLACED}/{save}-2/D']),
          (b'first time', b'own'))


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
        for test in (one_side, both, again, other_disk, missing, out_of_reach, cut_copy, asking,
                     sandboxes, refusals):
            test(Path(td))
    print(f"\nFAILED: {', '.join(FAILURES)}" if FAILURES else '\nall passed')
    return 1 if FAILURES else 0


if __name__ == '__main__':
    sys.exit(main())
