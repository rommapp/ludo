"""Updates of emulators installed as flatpaks, against a stand-in `flatpak`.

Run with `python3 engine/tests/test_flatpak_updates.py`; nothing goes online.
"""
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from romm_sync_engine import flatpak_updates, previous  # noqa: E402
from romm_sync_engine.updates import CheckFailed, Interrupted  # noqa: E402

FAILURES = []
DECK = flatpak_updates.RETRODECK

# Answers from state.json as flatpak 1.18 words it, and writes down each call.
FLATPAK = r'''#!%s
import json, os, sys
file = os.environ['STATE']
s = json.load(open(file))
args = sys.argv[1:]
s['calls'].append(args)
app = next((a for a in args if a.count('.') > 1), '').split('/')
app = app[1] if len(app) > 1 else app[0]
def show(d):
    print('\nRetroDECK - All: in one\n')
    for k, v in d.items():
        print(f'{k:>14}: {v}')
if os.environ.get('LC_ALL') != 'C':
    sys.exit('not in English')
if args[0] == 'info':
    if s['lost'] and s['updated']:
        sys.exit(1)
    here = s['here'][app]
    print(here['Commit']) if '--show-commit' in args else show(here)
elif args[0] == 'remote-info':
    if s['down']:
        print('error: Unable to load summary', file=sys.stderr); sys.exit(1)
    show(s['there'][app])
elif args[0] == 'mask':
    print('\n'.join('  ' + m for m in s['masked']) or 'No masked patterns')
elif args[0] == 'update':
    s['updated'] = True
    # First of all: a stop can come as soon as something is printed.
    import signal, time
    def told(*_):
        open(file + '.told', 'w').close(); os._exit(1)
    signal.signal(signal.SIGTERM, told)
    if s['down']:
        print('F: Warning: Treating remote fetch error as non-fatal since it is already installed'); print('Nothing to update.')
        if s['fails']:
            print('error: The application requires the runtime org.x/49 which was not found')
        json.dump(s, open(file, 'w')); sys.exit(1 if s['fails'] else 0)
    if s['mute']:
        print('Looking for updates…'); sys.stdout.flush(); time.sleep(30)
    for t in ('Updating 1/2…  50%%', 'Updating 2/2…  10%%', 'Updating 2/2… 100%%'):
        sys.stdout.write(t + '\r')
    if s['slow']:
        for n in range(5):
            time.sleep(0.5); print('Installing', flush=True)
    if s['holds']:
        # Still at it when the game starts; ends only if it is told to.
        print('Updating 2/2… 100%%'); sys.stdout.flush()
        time.sleep(30)
    if s['fails']:
        print('\nError: Not enough disk space to complete this operation\nerror: There were one or more errors'); json.dump(s, open(file, 'w')); sys.exit(1)
    to = next((a[9:] for a in args if a.startswith('--commit=')), '')
    s['here'][app].update(s['there'][app], **(s['old'] if to else {}))
    if s['child']:
        import subprocess
        subprocess.Popen(['sleep', '8'])       # keeps the output open
json.dump(s, open(file, 'w'))
''' % sys.executable


def check(label, got, want):
    if got != want:
        FAILURES.append(label)
    print(('ok  ' if got == want else 'FAIL'), label, '' if got == want else f'{got!r} != {want!r}')


def main():
    with tempfile.TemporaryDirectory() as t:
        root = Path(t)
        os.environ['HOME'] = str(root)
        (root / 'bin').mkdir()
        exe = root / 'bin' / 'flatpak'
        exe.write_text(FLATPAK)
        exe.chmod(0o755)
        os.environ['PATH'] = f"{root / 'bin'}:{os.environ['PATH']}"
        state = root / 'state.json'

        def app(commit, version, date='2026-10-03 14:01:35 +0000', **more):
            return {'Ref': f'app/{DECK}/x86_64/stable', 'Version': version,
                    'Origin': 'flathub', 'Commit': commit, 'Date': date, **more}

        def put(**changes):
            s = {'here': {DECK: app('aaa', '0.10.9b')},
                 'there': {DECK: app('bbb', '0.10.10b', **{'Download Size': '2.6 GB'})},
                 'masked': [], 'down': False, 'fails': False, 'holds': False, 'mute': False, 'calls': [],
                 'lost': False, 'updated': False, 'child': False, 'slow': False,
                 'old': app('aaa', '0.10.9b')}
            s.update(changes)
            state.write_text(json.dumps(s))
        previous.machine_cache_dir = lambda: root / 'cache'
        put()
        updates = flatpak_updates.FlatpakUpdates({**os.environ, 'STATE': str(state)})

        real_scope = flatpak_updates.scope
        flatpak_updates.scope = lambda a: (
            '--user' if a == DECK and (root / '.local').exists() else None)
        check('nothing installed: nothing asked', (updates.check(),
              json.loads(state.read_text())['calls']), ([], []))
        (root / '.local/share/flatpak/app' / DECK).mkdir(parents=True)

        item = {'id': f'flatpak:{DECK}', 'group': 'apps', 'name': 'RetroDECK',
                'current': '0.10.9b', 'latest': '0.10.10b', 'size': 2_600_000_000,
                'open_after': True}
        check('a newer version', updates.check(), [item])
        for older in ('2.6?GB', '2.6\xa0GB'):
            put(there={DECK: app('bbb', '0.10.10b', Download=older)})
            check(f'its size from an older flatpak: {older!a}', updates.check(), [item])
        put(there={DECK: app('aaa', '0.10.9b')})
        check('up to date', updates.check(), [])
        put(there={DECK: app('bbb', '0.10.9b', '2026-12-01 00:00:00 +0000')})
        check('repackaged: the days', [(i['current'], i['latest']) for i in updates.check()],
              [('0.10.9b (2026-10-03)', '0.10.9b (2026-12-01)')])
        put(there={DECK: app('bbb', '')})
        check('no version given: the day', updates.check()[0]['latest'], '2026-10-03')
        for pattern in (DECK, f'app/{DECK}//stable', 'net.retrodeck.*'):
            put(masked=[pattern])
            check(f'held back by {pattern}', updates.check(), [])
        put(masked=['org.other.App'])
        check('another app held back', updates.check(), [item])

        put(down=True)
        try:
            updates.check()
            check('remote down', 'no error', 'CheckFailed')
        except CheckFailed as e:
            check('remote down', 'Unable to load' in str(e), True)
        put(down=True, here={DECK: app('aaa', '1', Origin='retrodeck-origin')})
        check('installed from a file', updates.check(), [])

        put()
        steps = []
        check('update', updates.update(item, steps.append), {'success': True})
        check('one bar for both steps, never backwards', steps, [25, 55, 100])
        check('only that app, in the installation it is in',
              [c for c in json.loads(state.read_text())['calls'] if c[0] == 'update'],
              [['update', '--user', '-y', '--app', DECK]])
        put(fails=True)
        check('its own error', updates.update(item, steps.append),
              {'success': False, 'message': 'Error: Not enough disk space to complete this operation', 'why': 'space'})

        put(here={DECK: app('bbb', '0.10.10b')})
        check('done outside Ludo since', updates.update(item, steps.append),
              {'success': True, 'unchanged': True})

        # flatpak calls it "nothing to do" and exits 0.
        for fails in (False, True):
            put(down=True, fails=fails)
            r = updates.update(item, steps.append)
            check(f'offline is not an update, exit {int(fails)}',
                  (r['success'], r.get('why')), (False, 'offline'))

        put(fails=True, lost=True)
        check('no commit to read is not a new one', updates.update(item, steps.append)['success'], False)

        put(child=True)
        began = time.monotonic()
        r = updates.update(item, steps.append)
        check('done when flatpak is, whoever holds its output',
              (r['success'], time.monotonic() - began < 6), (True, True))

        put(mute=True)
        with mock.patch.object(flatpak_updates, '_SILENCE_LIMIT', 1):
            began = time.monotonic()
            r = updates.update(item, steps.append)
        told = root / 'state.json.told'
        check('a flatpak that hangs is given up, and stopped',
              (r['success'], time.monotonic() - began < 15, told.exists()), (False, True, True))
        told.unlink()

        put(slow=True)
        with mock.patch.object(flatpak_updates, '_SILENCE_LIMIT', 1.5):
            check('one that is slow but talks is not', updates.update(item, steps.append)['success'], True)
        with mock.patch.object(flatpak_updates, '_TIME_LIMIT', 1):
            put(slow=True)
            check('unless it takes for ever', updates.update(item, steps.append)['success'], False)
        told.unlink(missing_ok=True)
        put(mute=True)
        try:
            ticks = []

            def opened(percent):
                ticks.append(percent)
                raise Interrupted
            updates._flatpak.update(DECK, lambda p: opened(p) if ticks else ticks.append(p))
            check('a game stops a silent one', 'went on', 'Interrupted')
        except Interrupted:
            check('a game stops a silent one', ticks, [None, None])

        # In the system's installation, asked from outside the desktop session.
        put()
        scoped, flatpak_updates.scope = flatpak_updates.scope, lambda a: '--system'
        pkcheck = root / 'bin' / 'pkcheck'
        for code, why in ((2, 'system'), ('$(echo "$*" | grep -c runtime-update)', 'system'), (0, None)):
            put()
            pkcheck.write_text(f'#!/bin/sh\nexit {code}\n')
            pkcheck.chmod(0o755)
            check(f'system wide, pkcheck says {code}',
                  updates.update(item, steps.append).get('why'), why)
        put()
        check('one of the whole system is marked', updates.check(), [{**item, 'system': True}])
        flatpak_updates.scope = lambda a: None
        check('removed since', updates.update(item, steps.append)['why'], 'gone')
        flatpak_updates.scope = scoped
        mine, all_ = root / 'mine', root / 'all'
        (all_ / 'app' / 'x.y.Z').mkdir(parents=True)
        with mock.patch.object(flatpak_updates, 'FLATPAK_ROOTS', ('~/mine', str(all_))):
            check('for the whole system', real_scope('x.y.Z'), '--system')
            (mine / 'app' / 'x.y.Z').mkdir(parents=True)
            check('the user\'s own first', real_scope('x.y.Z'), '--user')
            check('neither', real_scope('x.y.A'), None)
        with mock.patch.object(flatpak_updates.shutil, 'which', lambda *a, **k: None):
            check('no flatpak command: nothing, not a failure', updates.check(), [])

        # ── back to the version before ──
        put()
        updates.update(item, steps.append)
        check('RetroDECK moves its files: no way back', updates.rollbacks(), [])
        flatpak, id_ = updates._flatpak, 'standalone:x'
        put()
        flatpak.update(DECK, steps.append, id_)
        old = flatpak.rollback_of(DECK, id_)
        check('since when', 0 <= time.time() - old.pop('since') < 60, True)
        check('what to go back to', old, {'current': '0.10.10b', 'latest': '0.10.9b', 'size': 0})
        put(here={DECK: app('bbb', '0.10.9b', '2026-12-01 00:00:00 +0000')})
        check('the same one packaged again: the days', [
            flatpak.rollback_of(DECK, id_)[k] for k in ('current', 'latest')],
              ['0.10.9b (2026-12-01)', '0.10.9b (2026-10-03)'])
        put(here={DECK: app('bbb', '0.10.10b')}, down=True)
        check('offline', flatpak.rollback(DECK, id_, steps.append)['success'], False)
        check('it is still there to go back to', bool(flatpak.rollback_of(DECK, id_)), True)
        put(here={DECK: app('bbb', '0.10.10b')})
        check('back', flatpak.rollback(DECK, id_, steps.append), {'success': True})
        check('by its commit', json.loads(state.read_text())['calls'][-2],
              ['update', '--user', '-y', '--app', '--commit=aaa', DECK])
        check('only once', (flatpak.rollback_of(DECK, id_),
                            flatpak.rollback(DECK, id_, steps.append)['why']), (None, 'gone'))
        check('the one left is marked', flatpak.newer(DECK, id_).get('held'), True)
        s = json.loads(state.read_text())
        put(here=s['here'], there={DECK: app('ccc', '0.10.11b')})
        check('the next one is not', flatpak.newer(DECK, id_).get('held'), None)
        put()
        with mock.patch.object(flatpak_updates, 'scope', lambda a: '--system'), \
                mock.patch.object(flatpak_updates, 'system_allowed', lambda e: True):
            flatpak.update(DECK, steps.append, id_)
            check('not for the whole system, which takes root', flatpak.rollback_of(DECK, id_), None)

        put(holds=True)

        def game(percent):
            if percent == 100:
                raise Interrupted
        try:
            updates.update(item, game)
            check('a game stops it', 'went on', 'Interrupted')
        except Interrupted:
            check('a game stops flatpak too', (root / 'state.json.told').exists(), True)
    return 1 if FAILURES else 0


if __name__ == '__main__':
    sys.exit(main())
