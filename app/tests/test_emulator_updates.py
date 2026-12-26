"""Updates of emulators and cores: the list, the daily toast and the run."""
import asyncio
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from ludo_app import emulator_updates
from ludo_app.backend import LudoBackend
from ludo_app.host import HostProfile
from romm_sync_engine.process_lock import ProcessLock
from romm_sync_engine.updates import REASONS, CheckFailed, failure


def item(name, group='cores'):
    return {'id': f'{group}:{name}', 'group': group, 'name': name,
            'current': '1', 'latest': '2', 'size': 0}


class Source:
    def __init__(self, group, *names):
        self.group, self.names = group, list(names)
        self.offline, self.broken, self.updated, self.on_update = False, set(), [], None
        self.older = []

    def check(self):
        if self.offline:
            raise CheckFailed('offline')
        return [item(n, self.group) for n in self.names]

    def update(self, it, progress):
        if self.on_update:
            self.on_update(it)
        progress(50, 1, 2)
        if it['name'] in self.broken:
            return failure('No space left on device')
        self.updated.append(it['name'])
        self.older.append(it['name'])
        return {'success': True}

    def rollbacks(self):
        return [{**item(n, self.group), 'current': '2', 'latest': '1', 'size': 9, 'since': 0} for n in self.older]

    def rollback(self, it, progress):
        if it['name'] in self.broken:
            return failure('No space left on device')
        self.older.remove(it['name'])
        return {'success': True}

    def forget(self, it):
        self.older.remove(it['name'])


@pytest.fixture
def env(monkeypatch, tmp_path):
    toasts = []
    monkeypatch.setattr(emulator_updates, 'machine_cache_dir', lambda: tmp_path)
    monkeypatch.setattr(emulator_updates.previous, 'machine_cache_dir', lambda: tmp_path)
    monkeypatch.setattr(emulator_updates, 'GAME_POLL', 0.01)
    monkeypatch.setattr(emulator_updates, 'OFFLINE_PAUSES', (0.01, 0.01))
    rows = []
    monkeypatch.setattr(emulator_updates, '_record_activity',
                        lambda kind, title, detail='': rows.append((kind, str(title), str(detail))))
    monkeypatch.setattr(emulator_updates, 'push_notification',
                        lambda kind, title, body, **k: toasts.append((str(title), str(body))))
    b = LudoBackend(host=HostProfile('1.0.0', '-x86_64.AppImage', Path('/tmp/rt'), 'desktop'))
    saved = {}
    b._settings = SimpleNamespace(
        get=lambda s, k, d='': saved.get((s, k), d),
        set=lambda s, k, v: saved.__setitem__((s, k), v))
    b._auto_sync = SimpleNamespace(game_running=False)
    detected = []
    b._retroarch = SimpleNamespace(refresh_installation=lambda: detected.append(1),
                                    _host_subprocess_env=lambda: {})
    cores, apps = Source('cores', 'snes9x', 'mgba'), Source('apps', 'RPCS3')

    def fresh():
        u = emulator_updates.EmulatorUpdates(b)
        u._sources = lambda: [apps, cores]
        u._processes = None         # not what runs on this machine
        return u
    b._emulator_updates = fresh()
    return SimpleNamespace(b=b, u=b._emulator_updates, cores=cores, apps=apps,
                           toasts=toasts, rows=rows, fresh=fresh, detected=detected)


def names(u):
    return [i['name'] for i in u.items]


def finish(u):
    for _ in range(200):
        if not u.run['active'] and not any(
                t.name == 'emulator-updates' for t in threading.enumerate()):
            return
        time.sleep(0.01)
    raise AssertionError('the run never ended')


def test_list_survives_a_restart_and_a_source_offline(env):
    assert env.u.state()['stale']
    assert env.u.check()
    assert names(env.fresh()) == ['RPCS3', 'snes9x', 'mgba']
    env.apps.offline, env.cores.names = True, ['mgba']
    assert not env.u.check()
    state = env.u.state()
    assert names(env.u) == ['mgba', 'RPCS3']
    assert state['failed_groups'] == ['apps']
    # One of a source's sites down: only what came from it is kept as it was.
    env.apps.check = lambda: (_ for _ in ()).throw(
        CheckFailed('down', [item('Cemu', 'apps')], {'apps:RPCS3'}))
    assert not env.u.check()
    assert sorted(names(env.u)) == ['Cemu', 'RPCS3', 'mgba']


def test_toast_once_a_week(env):
    env.u.check()
    env.u.announce()
    env.u.announce()
    env.fresh().announce()
    assert env.toasts == [('Updates in Settings ▸ Emulators', 'RPCS3, snes9x, mgba')]
    # Something new is told at once, alone.
    env.apps.names.append('Cemu')
    env.u.check()
    env.u.announce()
    assert env.toasts[1:] == [('Updates in Settings ▸ Emulators', 'Cemu')]
    # A nightly installed today has another build tomorrow: not another toast.
    env.u.start(['apps:RPCS3'])
    finish(env.u)
    env.toasts.pop()
    env.u.check()
    env.u.announce()
    assert len(env.toasts) == 2
    env.u._announced = {k: v - 8 * 86400 for k, v in env.u._announced.items()}
    env.cores.names = list('abcd')
    env.u.check()
    env.u.announce()
    assert env.toasts[2:] == [('Updates in Settings ▸ Emulators', 'RPCS3, Cemu and 4 RetroArch cores')]


def test_run_installs_what_was_picked_and_keeps_what_failed(env):
    env.u.check()
    env.cores.broken = {'mgba'}
    assert asyncio.run(env.b.update_emulators(['cores:mgba', 'apps:RPCS3']))['success']
    finish(env.u)
    assert env.apps.updated == ['RPCS3'] and env.cores.updated == []
    assert names(env.u) == ['snes9x', 'mgba']
    assert env.detected == [1]
    assert env.u.run['failed'] == [{'id': 'cores:mgba', 'group': 'cores', 'name': 'mgba', 'why': 'space',
                                    'message': 'Not enough free space on the disk',
                                    'message_key': 'emuUpdates.noSpace'}]
    assert env.toasts == [('RPCS3 updated', '1 → 2'),
                          ('mgba could not be updated', 'Not enough free space on the disk')]
    # The same is kept in Recent Activity, toasts or not.
    assert env.rows == [('emulator_update', 'RPCS3 updated', '1 → 2'),
                        ('error', 'mgba could not be updated', 'Not enough free space on the disk')]

    # New cores need no new look at what is installed.
    env.u.start(['cores:snes9x'])
    finish(env.u)
    assert env.cores.updated == ['snes9x'] and env.detected == [1]


def test_no_update_while_playing(env):
    env.u.check()
    env.b._auto_sync.game_running = True
    assert env.u.start(['apps:RPCS3']) == {'success': False, 'reason': 'playing'}
    env.b._auto_sync.game_running = False
    # A game started during the run: it holds, and goes on once that is closed.
    tries = []

    def play(it):
        tries.append(it['name'])
        env.u._game_checked_at = 0
        env.b._auto_sync.game_running = len(tries) == 1
    env.apps.on_update = play
    env.u.start([i['id'] for i in env.u.items])
    for _ in range(200):
        if env.u.run['waiting']:
            break
        time.sleep(0.01)
    assert env.u.run['waiting'] and env.apps.updated == [] and env.toasts == []
    assert env.u.start(['cores:mgba']) == {'success': False, 'reason': 'busy'}
    env.b._auto_sync.game_running = False
    finish(env.u)
    assert tries == ['RPCS3', 'RPCS3'] and names(env.u) == []
    assert env.toasts == [('3 updates installed', 'RPCS3, snes9x, mgba')]


def test_activity_is_written_before_waiting_for_a_game(env):
    env.u.check()
    env.u._game_checked_at = time.monotonic() + 60       # not seen before the end

    def play(it):
        env.b._auto_sync.game_running = True
    env.apps.on_update = play
    env.u.start(['apps:RPCS3'])
    for _ in range(200):
        if env.rows:
            break
        time.sleep(0.01)
    time.sleep(0.05)
    assert len(env.rows) == 1 and env.toasts == []
    env.b._auto_sync.game_running = False
    finish(env.u)
    assert env.toasts == [('RPCS3 updated', '1 → 2')]


def test_the_log_tells_the_whole_story(env, caplog):
    caplog.set_level('INFO')
    env.cores.broken = {'mgba'}
    env.u.check()
    env.u.start(['apps:RPCS3', 'cores:mgba'])
    finish(env.u)
    env.u.start(['apps:RPCS3'])
    said = [r.getMessage() for r in caplog.records]
    for part in ('checked in ', '1/2 apps:RPCS3 (1 -> 2): started', 'apps:RPCS3 (1 -> 2): done in ',
                 'cores:mgba (1 -> 2): failed, space: No space left', 'apps:RPCS3 not started: nothing'):
        assert any(part in s for s in said), part
    assert all(s.startswith('[EMU-UPDATE] ') for s in said)


def test_a_running_emulator_is_seen_without_sync(env, monkeypatch):
    env.u._processes = SimpleNamespace(poll=lambda: {'retroarch': False, 'eden': True})
    env.u.check()
    assert env.u.start(['apps:RPCS3'])['reason'] == 'playing'
    # Nor does it take an emulator: any game Steam runs counts.
    env.u._processes = SimpleNamespace(poll=lambda: {})
    monkeypatch.setattr(emulator_updates.proc_watch, 'steam_game_running', lambda: True)
    assert env.u.start(['apps:RPCS3'])['reason'] == 'playing'


def test_installed_during_a_check_stays_off_the_list(env):
    env.u.check()
    found = env.cores.check

    def slow():
        items = found()
        assert env.u.start(['cores:mgba'])['success']
        finish(env.u)
        return items
    env.cores.check = slow
    env.u.check()
    assert names(env.u) == ['RPCS3', 'snes9x']


def test_one_run_on_the_machine(env):
    env.u.check()
    other = env.fresh()
    lock = ProcessLock(emulator_updates.machine_cache_dir() / 'emulator_updates.lock')
    assert lock.acquire()
    assert other.start(['apps:RPCS3']) == {'success': False, 'reason': 'elsewhere'}
    assert not other.run['active']
    lock.release()
    # Free again after a run, whichever Ludo asks next.
    for u, what in ((other, 'apps:RPCS3'), (env.u, 'cores:mgba')):
        assert u.start([what])['success']
        finish(u)


def test_only_downloaded_games_count(env):
    env.b._available_games = [
        {'platform': 'SNES', 'platform_slug': 'snes', 'is_downloaded': True, 'local_path': '/r/a.sfc'},
        {'platform': 'NES', 'platform_slug': 'nes', 'is_downloaded': False, 'local_path': None}]
    assert env.u._downloaded_games() == [('SNES', 'snes', '/r/a.sfc')]


def test_daily_check(env, monkeypatch):
    class Stop:
        """threading.Event: each wait() is one turn, then it is set."""
        def __init__(self, turns):
            self.turns, self.waits = turns, []

        def wait(self, seconds):
            self.waits.append(seconds)
            self.turns -= 1
            return self.turns < 0

    looks = []
    check = env.u.check
    monkeypatch.setattr(env.u, 'check', lambda: looks.append(1) or check())
    asyncio.run(env.b.set_emulator_update_check(False))
    env.u.loop(Stop(2))
    assert not looks and not env.u.state()['auto_check']
    asyncio.run(env.b.set_emulator_update_check(True))
    env.u.loop(Stop(3))
    assert len(looks) == 1 and len(env.toasts) == 1
    # A game opened while it looked: the toast comes once it is closed.
    env.u.checked_at, env.u._announced = 0, {}
    monkeypatch.setattr(env.u, 'check', lambda: check() and setattr(
        env.b._auto_sync, 'game_running', True) is None)
    env.u.loop(Stop(2))
    assert len(env.toasts) == 1
    env.b._auto_sync.game_running = False
    env.u.loop(Stop(1))
    assert len(env.toasts) == 2
    # Offline: again in an hour, then in two, not at every turn.
    looks.clear()
    monkeypatch.setattr(env.u, 'check', lambda: looks.append(1) or check())
    env.u.checked_at, env.apps.offline, env.cores.offline = 0, True, True
    env.u.loop(Stop(3))
    assert len(looks) == 1 and not env.u.state()['stale']
    for hours, more in ((1, 1), (1, 0), (2, 1)):
        env.u._tried_at = time.monotonic() - hours * 3600
        before = len(looks)
        env.u.loop(Stop(1))
        assert len(looks) - before == more


def test_what_only_the_desktop_can_update(env, monkeypatch):
    allowed, asked = [False], []
    monkeypatch.setattr(emulator_updates, 'system_allowed',
                        lambda e: asked.append(1) or allowed[0])
    env.b._retroarch._host_subprocess_env = lambda: {}
    env.cores.names = []
    env.apps.check = lambda: [{**item('RPCS3', 'apps'), 'system': True}]
    env.u.check()
    assert [i['desktop_only'] for i in env.u.state()['items']] == [True]
    env.u.announce()
    env.u.state()
    assert env.toasts == [] and len(asked) == 1
    # Not marked as told: the desktop's own Ludo still has to.
    assert env.u._announced == {}
    env.cores.names = ['mgba']
    env.u.check()
    env.u.announce()
    assert env.toasts.pop() and list(env.u._announced) == ['cores:mgba']
    # The other Ludo on the device may, and is asked again at each check.
    allowed[0] = True
    env.u.check()
    env.u.announce()
    assert [i['desktop_only'] for i in env.u.state()['items']] == [False, False]
    assert env.toasts == [('Updates in Settings ▸ Emulators', 'RPCS3')]


def test_the_other_ludo_on_the_device(env):
    env.u.check()
    other = env.fresh()
    env.u.start(['apps:RPCS3'])
    finish(env.u)
    env.toasts.clear()
    assert [i['name'] for i in other.state()['items']] == ['snes9x', 'mgba']
    other.announce()
    env.u.announce()
    assert env.toasts == [('Updates in Settings ▸ Emulators', 'snes9x, mgba')]


def test_a_file_that_makes_no_sense(env):
    file = emulator_updates.machine_cache_dir() / 'emulator_updates.json'
    for text in ('[]', '{', '{"items": [1, {"id": "x"}], "checked_at": "now", "announced": [2]}',
                 '{"items": {}, "checked_at": %d}' % (time.time() + 9e6)):
        file.write_text(text)
        u = env.fresh()
        assert u.state()['stale'] and u.state()['items'] == []
        u.announce()


def test_two_checks_at_once_are_one(env):
    looks, go = [], threading.Event()
    found = env.apps.check
    env.apps.check = lambda: looks.append(1) or go.wait(5) and found()
    said = []
    both = [threading.Thread(target=lambda: said.append(env.u.check())) for _ in range(2)]
    for t in both:
        t.start()
    time.sleep(0.05)
    go.set()
    for t in both:
        t.join()
    assert len(looks) == 1 and said == [True, True]


def test_not_done_while_the_library_loads(env):
    env.b._library_progress = {'loaded': 1, 'total': 9}
    env.u.check()
    assert env.u.state()['stale'] and not env.u.checked_at
    env.b._library_progress = None
    env.u.check()
    assert env.u.checked_at


def test_what_is_done_is_written_down_before_a_hold(env):
    env.u.check()

    def play(it):
        env.u._game_checked_at = 0
        env.b._auto_sync.game_running = True
    env.cores.on_update = play
    env.u.start(['apps:RPCS3', 'cores:snes9x', 'cores:mgba'])
    for _ in range(200):
        if env.u.run['waiting']:
            break
        time.sleep(0.01)
    assert env.rows == [('emulator_update', 'RPCS3 updated', '1 → 2')]
    env.cores.on_update = None
    env.b._auto_sync.game_running = False
    finish(env.u)
    # The cores share a row, and one toast tells it all.
    assert env.rows[1:] == [('emulator_update', '2 updates installed', 'snes9x, mgba')]
    assert env.toasts == [('3 updates installed', 'RPCS3, snes9x, mgba')]


def test_a_run_that_cannot_begin_is_a_failure(env, caplog):
    env.u.check()
    env.u._sources = lambda: 1 / 0
    env.u.start(['apps:RPCS3'])
    finish(env.u)
    told = ('RPCS3 could not be updated', 'Something went wrong. Try again; the details are in ~/.config/ludo/debug.log')
    assert env.toasts == [told] and env.rows == [('error', *told)]
    assert 'division by zero' in caplog.text


def test_the_users_words(env):
    env.b.core_label = lambda name: {'snes9x': 'Snes9x'}.get(name, name)
    env.u.check()
    assert names(env.u) == ['RPCS3', 'Snes9x', 'mgba']
    env.u.start(['cores:snes9x'])
    finish(env.u)
    assert env.toasts == [('Snes9x updated', 'RetroArch core')]


def test_reasons_all_have_words():
    assert set(emulator_updates.WHY) == {*REASONS, ''}


def test_a_short_cut_of_the_network_fails_nothing(env):
    env.u.check()
    answers = [failure(CheckFailed('no network'))] * 2
    install = env.apps.update
    env.apps.update = lambda i, p: answers.pop() if answers else install(i, p)
    env.u.start([i['id'] for i in env.u.items])
    finish(env.u)
    assert env.toasts == [('3 updates installed', 'RPCS3, snes9x, mgba')]
    # A site down for good costs its waits once, not for each item.
    env.u.check()
    tries = []
    env.cores.update = lambda i, p: tries.append(i['name']) or failure(CheckFailed('down'))
    env.u.start(['cores:snes9x', 'cores:mgba'])
    finish(env.u)
    assert tries == ['snes9x'] * 3 + ['mgba']
    # A new look clears what the last run left on the rows.
    assert len(env.u.state()['run']['failed']) == 2
    env.u.check()
    assert env.u.state()['run']['failed'] == []


def test_the_other_ludo_writes_during_a_check(env):
    env.u.check()
    other, found = env.fresh(), env.apps.check

    def slow():
        items = found()
        other.announce()
        other.start(['cores:mgba'])
        finish(other)
        return items
    env.apps.check = slow
    env.cores.check = lambda: [item('snes9x'), item('mgba')]
    env.toasts.clear()
    env.u.check()
    env.u.announce()
    assert names(env.u) == ['RPCS3', 'snes9x']
    assert [t for t, _ in env.toasts] == ['Updates in Settings ▸ Emulators', 'mgba updated']


def test_nothing_left_to_update_is_not_an_update(env):
    env.u.check()
    env.apps.update = lambda i, p: {'success': True, 'unchanged': True}
    env.u.start(['apps:RPCS3'])
    finish(env.u)
    assert env.toasts == env.rows == [] and names(env.u) == ['snes9x', 'mgba']


def test_closing_ludo_ends_the_run(env):
    env.u.check()

    def close(it):
        env.u.stop()
    env.apps.on_update = close
    env.u.start([i['id'] for i in env.u.items])
    finish(env.u)
    assert env.apps.updated == env.cores.updated == env.toasts == []
    assert len(env.u.items) == 3 and not env.u.run['failed']


def test_a_check_that_breaks_waits_too(env):
    env.u._sources = lambda: 1 / 0
    with pytest.raises(ZeroDivisionError):
        env.u.check()
    assert not env.u.state()['stale']


def test_what_still_needs_the_user_is_told(env):
    env.apps.check = lambda: [{**item('RetroDECK', 'apps'), 'open_after': True}]
    told = ('RetroDECK updated', 'Open RetroDECK once afterwards to finish its update.')
    for ids, toasts in ((['apps:RetroDECK'], [told]),
                        (['apps:RetroDECK', 'cores:mgba'],
                         [('2 updates installed', 'RetroDECK, mgba'), told])):
        env.u.check()
        env.toasts.clear()
        env.u.start(ids)
        finish(env.u)
        assert env.toasts == toasts


def test_cores_done_are_written_down_before_a_hold(env):
    env.u.check()

    def play(it):
        if it['name'] == 'mgba' and not env.rows:
            env.u._game_checked_at = 0
            env.b._auto_sync.game_running = True
    env.cores.on_update = play
    env.u.start(['cores:snes9x', 'cores:mgba'])
    for _ in range(200):
        if env.rows:
            break
        time.sleep(0.01)
    assert env.rows == [('emulator_update', 'snes9x updated', 'RetroArch core')] and env.u.run['waiting']
    env.b._auto_sync.game_running = False
    finish(env.u)
    assert env.cores.updated == ['snes9x', 'mgba']


@pytest.mark.parametrize('busy', ['playing', 'running', 'loading', 'setup'])
def test_no_daily_check_then(env, busy):
    if busy == 'playing':
        env.b._auto_sync.game_running = True
    elif busy == 'running':
        env.u.run['active'] = True
    elif busy == 'loading':
        env.b._library_progress = {'loaded': 1, 'total': 2}
    else:
        env.b._defer_library_fetch = True
    waits = []
    env.u.loop(SimpleNamespace(wait=lambda s: waits.append(s) or len(waits) > 2))
    assert waits == [emulator_updates.FIRST_CHECK_AFTER, 600, 600]
    assert env.u.items == env.toasts == []


def test_a_source_that_breaks_spares_the_others(env):
    env.u.check()

    def broken(*a):
        raise RuntimeError('unexpected')
    env.apps.check = env.apps.update = broken
    env.u.check()
    assert sorted(names(env.u)) == ['RPCS3', 'mgba', 'snes9x']
    env.u.start(['apps:RPCS3', 'cores:mgba'])
    finish(env.u)
    assert env.cores.updated == ['mgba'] and [f['name'] for f in env.u.run['failed']] == ['RPCS3']
    # Nothing holds the lock afterwards.
    lock = ProcessLock(emulator_updates.machine_cache_dir() / 'emulator_updates.lock')
    assert lock.acquire()
    lock.release()


def test_gone_leaves_the_list_and_the_version_installed_is_told(env):
    env.u.check()
    env.apps.update = lambda i, p: failure('no longer there', 'gone')
    env.u.start(['apps:RPCS3'])
    finish(env.u)
    assert names(env.u) == ['snes9x', 'mgba']
    env.apps.update = lambda i, p: {'success': True, 'latest': '3'}
    env.u.check()
    env.u.start(['apps:RPCS3'])
    finish(env.u)
    assert env.toasts[-1] == ('RPCS3 updated', '1 → 3')


def test_the_page_asks_for_a_check(env):
    r = asyncio.run(env.b.emulator_updates(True))
    assert [i['name'] for i in r['items']] == ['RPCS3', 'snes9x', 'mgba'] and not r['stale']
    env.u.announce()        # on screen already
    assert env.toasts == []


def test_the_real_sources_can_be_built(env, monkeypatch):
    env.b._retroarch = SimpleNamespace(settings=env.b._settings, _host_subprocess_env=lambda: {})
    u = emulator_updates.EmulatorUpdates(env.b)
    assert {s.group for s in u._sources()} == {'apps', 'standalone', 'cores'}


def test_a_core_is_not_downloaded_during_a_run(env):
    got = []
    env.b._retroarch.download_core = lambda c: got.append(c) or {'success': True}
    lock = env.u.exclusive()
    assert not asyncio.run(env.b.download_core('mgba'))['success'] and got == []
    lock.release()
    assert asyncio.run(env.b.download_core('mgba'))['success'] and got == ['mgba']
    # Free again, for a run to start.
    env.u.check()
    assert env.u.start(['cores:mgba'])['success']
    finish(env.u)


def test_back_to_the_older_version(env):
    env.u.check()
    assert env.u.state()['previous'] == []
    env.u.start(['apps:RPCS3', 'cores:mgba'])
    finish(env.u)
    older = env.u.state()['previous']
    assert [(i['id'], i['latest'], i['crashed']) for i in older] == [
        ('apps:RPCS3', '1', False), ('cores:mgba', '1', False)]
    env.toasts.clear()
    env.rows.clear()
    assert asyncio.run(env.b.rollback_emulator('apps:RPCS3'))['success']
    finish(env.u)
    assert env.toasts == [('RPCS3: older version back', '2 → 1')]
    assert env.rows == [('emulator_update', 'RPCS3: older version back', '2 → 1')]
    # The version left can be picked again, but isn't pressed on the user.
    left = [i for i in env.u.state()['items'] if i['id'] == 'apps:RPCS3']
    assert [(i['current'], i['latest'], i['held']) for i in left] == [('1', '2', True)]
    env.cores.names = []
    env.apps.check = lambda: left
    env.u.check()
    env.u._announced = {}
    env.u.announce()
    assert len(env.toasts) == 1
    assert env.u.start(['apps:RPCS3'], back=True)['reason'] == 'nothing'

    env.cores.broken = {'mgba'}
    env.u.start(['cores:mgba'], back=True)
    finish(env.u)
    assert env.toasts[1:] == [('mgba could not go back to its older version',
                               'Not enough free space on the disk')]
    assert env.u.run['back'] and env.u.run['failed']
    lock = env.u.exclusive()
    assert not asyncio.run(env.b.forget_previous_version('cores:mgba'))['success']
    lock.release()
    assert asyncio.run(env.b.forget_previous_version('cores:mgba'))['success']
    assert env.u.state()['previous'] == []


def test_going_back_keeps_a_newer_one_on_offer(env):
    env.cores.older = ['mgba']
    env.u.check()
    env.u.start(['cores:mgba'], back=True)
    finish(env.u)
    now = next(i for i in env.u.items if i['id'] == 'cores:mgba')
    assert (now['current'], now['latest'], now.get('held')) == ('1', '2', None)


def test_a_crash_is_told_once(env, monkeypatch):
    seen, asked = [], []
    monkeypatch.setattr(emulator_updates.crashes, 'since',
                        lambda when, e: asked.append(when) or list(seen))
    seen[:] = [('retroarch', 'mgba', 99), ('rpcs3', '', 101)]
    env.u.tell_crashes()
    assert asked == [] and env.toasts == []         # nothing to go back to
    older = [{**item('x'), 'id': i, 'group': g, 'name': n, 'since': 100}
             for i, g, n in (
        ('core:mgba', 'cores', 'mgba'), ('standalone:armsx2', 'standalone', 'ARMSX2'))]
    env.apps.rollbacks = lambda: [dict(i) for i in older]
    env.u.tell_crashes()
    assert env.toasts == [], 'the older version crashed, not this one'
    asked.clear()
    seen[0] = ('retroarch', 'mgba', 101)
    turns = iter([True, False, False])

    def wait(seconds):
        env.b._auto_sync.game_running = next(turns, None)
        return env.b._auto_sync.game_running is None
    env.u.watch_crashes(SimpleNamespace(wait=wait))
    assert len(asked) == 1, 'once, when the game closes'
    assert env.toasts == [('mgba crashed', 'If it happens again, go back to the older version in '
                                           'Settings ▸ Emulators')]
    assert [r[:2] for r in env.rows] == [('error', 'mgba crashed')]
    assert [i['crashed'] for i in env.u.state()['previous']] == [True, False]
    seen.append(('pcsx2', '', 101))
    env.fresh().tell_crashes()
    assert [t[0] for t in env.toasts] == ['mgba crashed', 'ARMSX2 crashed']


def test_going_back_during_a_check_keeps_the_version_on_offer(env):
    env.cores.older, env.cores.names = ['mgba'], []
    found = env.cores.check

    def slow():
        items = found()
        env.u.start(['cores:mgba'], back=True)
        finish(env.u)
        return items
    env.cores.check = slow
    env.u.check()
    assert [i['held'] for i in env.u.items if i['id'] == 'cores:mgba'] == [True]


def test_one_source_that_breaks_hides_no_other_older_version(env):
    env.cores.older = ['mgba']
    env.apps.rollbacks = lambda: 1 / 0
    assert [i['id'] for i in env.u.state()['previous']] == ['cores:mgba']
    env.cores.rollback = lambda i, p: failure('nothing kept', 'gone')
    env.u.start(['cores:mgba'], back=True)
    finish(env.u)
    assert env.toasts == [('mgba could not go back to its older version',
                           'The older version is no longer there')]
