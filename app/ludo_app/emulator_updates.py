"""Updates for the emulators and cores Ludo plays with.

One place that knows what can be updated, looks once a day, tells the user, and
installs what they pick, one at a time in the background. What is newer and how
it is installed is each source's business (romm_sync_engine.core_updates and
its siblings), and so is going back to the version before: see
romm_sync_engine.updates.
"""
import json
import logging
import os
import threading
import time

from romm_sync_engine import crashes, previous, proc_watch
from romm_sync_engine.core_updates import CoreUpdates
from romm_sync_engine.flatpak_updates import RETROARCH, FlatpakUpdates, system_allowed
from romm_sync_engine.i18n_msg import Msg, msg_fields
from romm_sync_engine.paths import app_id, machine_cache_dir
from romm_sync_engine.process_lock import ProcessLock
from romm_sync_engine.standalone_updates import StandaloneUpdates
from romm_sync_engine.sync_core import _record_activity, push_notification
from romm_sync_engine.updates import CheckFailed, Interrupted, failure

CHECK_EVERY = 24 * 3600
# After Ludo starts, so the check never competes with loading the library.
FIRST_CHECK_AFTER = 120
# After one that didn't reach everything; twice as long each further time.
RETRY_AFTER = 3600
# Many of these are nightly builds: without this, every day brings a toast.
ANNOUNCE_AGAIN = 7 * 24 * 3600
# How often to look whether the game that was open has closed.
CLOSED_POLL = 15
# How often a run on hold looks whether the game is still open.
GAME_POLL = 5
# Seconds before trying again without a network, for a whole run.
OFFLINE_PAUSES = (10, 20, 30)

# Why an update failed, for the toast and the activity row, in the page's words.
WHY = {
    'space': Msg('emuUpdates.noSpace', 'Not enough free space on the disk'),
    'damaged': Msg('emuUpdates.damaged', 'The download was damaged. Try again.'),
    'unusable': Msg('emuUpdates.unusable',
                    "Not supported by Ludo yet: old version kept"),
    'gone': Msg('emuUpdates.gone', 'It is no longer installed'),
    'offline': Msg('emuUpdates.offline',
                   'The download site did not answer. Check the connection, or try '
                   'again later.'),
    'system': Msg('emuUpdates.system', 'Update it in Desktop Mode (Discover)'),
    '': Msg('emuUpdates.other', 'Something went wrong. Try again; '
                                'the details are in ~/.config/ludo/debug.log'),
}

NO_OLDER = Msg('emuUpdates.noOlder', 'The older version is no longer there')

IDLE = {'active': False, 'id': '', 'name': '', 'percent': None,
        'bytes_done': 0, 'bytes_total': 0, 'position': 0, 'count': 0,
        'failed': [], 'waiting': False,
        'back': False}      # to the version before


def _why(code, back):
    return NO_OLDER if back and code == 'gone' else WHY.get(code, WHY[''])


def _is_core(item):
    return item['group'] == CoreUpdates.group


def _versions(item):
    if _is_core(item):      # only days, which say little out of the page
        return Msg('engine.toast.retroarchCore', 'RetroArch core')
    return f"{item['current']} → {item['latest']}" if item['current'] else item['latest']


def _for_log(item):
    """An item, for the log."""
    return f"{item['id']} ({item['current'] or 'unknown'} -> {item['latest']})"


def _saved_items(value):
    return [i for i in value if isinstance(i, dict)
            and all(isinstance(i.get(k), str)
                    for k in ('id', 'group', 'name', 'current', 'latest'))
            ] if isinstance(value, list) else []


def _number(value):
    return value if isinstance(value, (int, float)) else 0


def _updated(item):
    return Msg('engine.toast.updateInstalled', f"{item['name']} updated", name=item['name'])


def _open_after(item):
    return Msg('emuUpdates.openAfter', f"Open {item['name']} once afterwards to finish "
                                       'its update.', name=item['name'])


class EmulatorUpdates:
    """One per backend. check() blocks: the RPCs call it off the loop."""

    def __init__(self, backend):
        self._backend = backend
        self._checking = threading.Lock()
        self._lock = threading.Lock()       # items, announced, run
        self.run = dict(IDLE)
        self._processes = (proc_watch.ProcWatch(own_app_id=app_id(), hints=False)
                           if proc_watch.available() else None)
        self._game_checked_at = 0
        self._failed_groups = []
        self._stopping = threading.Event()
        self._previous = []
        self._crashes_since = time.time()
        self._complete = False      # did the last check reach everything?
        self._misses, self._tried_at = 0, 0     # checks in a row that didn't
        self._system_allowed = None
        self._file_seen = None
        self.items, self.checked_at, self._announced = [], 0, {}
        self._load()

    # ── What is kept between two starts ──────────────────────────────────────

    @staticmethod
    def _file():
        return machine_cache_dir() / 'emulator_updates.json'

    def _load(self):
        """Take what is saved, when it isn't what this one saved: the desktop
        app and the Decky plugin share it, and both can be open."""
        try:
            seen = self._file().stat().st_mtime_ns
            if seen == self._file_seen:
                return
            self._file_seen = seen
            saved = json.loads(self._file().read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return
        if isinstance(saved, dict):
            self.items = _saved_items(saved.get('items'))
            self.checked_at = _number(saved.get('checked_at'))
            announced = saved.get('announced')
            self._announced = {k: _number(at) for k, at in announced.items()
                               } if isinstance(announced, dict) else {}

    def _save(self):
        part = self._file().with_name(f'.{self._file().name}.{os.getpid()}')
        try:
            self._file().parent.mkdir(parents=True, exist_ok=True)
            part.write_text(json.dumps({
                'items': self.items, 'checked_at': self.checked_at,
                'announced': self._announced}), encoding='utf-8')
            os.replace(part, self._file())
            self._file_seen = self._file().stat().st_mtime_ns
        except OSError as e:
            logging.warning(f"[EMU-UPDATE] could not save: {e}")
            try:
                part.unlink(missing_ok=True)
            except OSError:
                pass

    # ── Looking ──────────────────────────────────────────────────────────────

    def _sources(self):
        # Built each time: a sync restart replaces the RetroArch interface.
        ra = self._backend._retroarch
        if not ra:
            return []
        env = ra._host_subprocess_env()
        return [FlatpakUpdates(env), StandaloneUpdates(ra.settings, env),
                CoreUpdates(ra, self._downloaded_games())]

    def _downloaded_games(self):
        b = self._backend
        return [(b._platform_name_for(g), b._platform_slug_for(g) or None, g['local_path'])
                for g in list(b._available_games or [])
                if g.get('is_downloaded') and g.get('local_path')]

    def _library_loading(self):
        """The games aren't all known yet, nor then the cores they run on."""
        return bool(self._backend._library_progress or self._backend._defer_library_fetch)

    def _due(self):
        # A date to come is a clock that was wrong: no reason to wait for it.
        if 0 <= time.time() - self.checked_at < CHECK_EVERY:
            return False
        return not self._misses or time.monotonic() - self._tried_at >= min(
            RETRY_AFTER * 2 ** (self._misses - 1), CHECK_EVERY)

    def check(self):
        """Ask every source again; False when one couldn't be, which keeps what
        it had said before. Asked for twice at once, it is done once."""
        if self._checking.acquire(blocking=False):
            self._complete = False
            self._tried_at = time.monotonic()
            self._misses += 1           # until it is known to be complete
            try:
                self._complete = self._check()
            finally:
                self._checking.release()
        else:
            with self._checking:
                pass
        return self._complete

    def _check(self):
        began = time.monotonic()
        self._system_allowed = None
        loading = self._library_loading()
        found, failed, kept = {}, [], []
        with self._lock:
            self._load()
            listed = {i['id'] for i in self.items}
        for source in self._sources():
            try:
                found[source.group] = source.check()
            except CheckFailed as e:
                logging.warning(f"[EMU-UPDATE] {source.group} not all checked: {e}")
                failed.append(source.group)
                if e.unknown is not None:
                    found[source.group] = e.items
                    kept += [i for i in self.items if i['id'] in e.unknown]
            except Exception as e:
                logging.error(f"[EMU-UPDATE] {source.group}: {e}", exc_info=True)
                failed.append(source.group)
        for item in found.get(CoreUpdates.group, []):
            item['name'] = self._backend.core_label(item['name'])
        with self._lock:
            self._load()
            # Installed while this looked, here or by the other Ludo.
            gone = listed - {i['id'] for i in self.items}
            kept += [i for i in self.items
                     if i['group'] in failed and i['group'] not in found]
            # Gone back from while this looked: still on offer.
            left = [i for i in self.items if i.get('held') and i['id'] not in listed]
            gone |= {i['id'] for i in left}
            self.items = [i for i in [i for g in found.values() for i in g] + kept
                          if i['id'] not in gone] + left
            self._failed_groups = failed
            if not self.run['active']:
                self.run['failed'] = []     # as old as the list they were on
            if not failed:
                self._misses = 0
            if not failed and not loading:
                self.checked_at = time.time()
            self._save()
            logging.info(f"[EMU-UPDATE] checked in {time.monotonic() - began:.1f} s: "
                         + (', '.join(map(_for_log, self.items)) or 'nothing to update'))
        return not failed

    def _desktop_only(self):
        """The ids of the updates this process isn't allowed to install."""
        ids = {i['id'] for i in self.items if i.get('system')}
        if ids and self._system_allowed is None:
            ra = self._backend._retroarch
            self._system_allowed = not ra or system_allowed(ra._host_subprocess_env())
            if not self._system_allowed:
                logging.info("[EMU-UPDATE] only from the desktop: " + ', '.join(sorted(ids)))
        return set() if self._system_allowed else ids

    def state(self):
        """Can take a moment: asks once what this process is allowed to do."""
        with self._lock:
            self._load()
        desktop_only = self._desktop_only()
        if not self.run['active']:
            self.previous()
        with self._lock:
            return {'success': True, 'previous': list(self._previous),
                    'items': [{**i, 'desktop_only': i['id'] in desktop_only}
                              for i in self.items],
                    'checked_at': self.checked_at, 'stale': self._due(),
                    'failed_groups': list(self._failed_groups),
                    'auto_check': self.auto_check(), 'run': dict(self.run)}

    # ── The version before ───────────────────────────────────────────────────

    def previous(self):
        """What can go back to the version its last update replaced."""
        found = []
        try:
            sources = self._sources()
        except Exception as e:
            logging.error(f"[EMU-UPDATE] older versions: {e}", exc_info=True)
            sources = []
        for source in sources:
            try:
                found += source.rollbacks()
            except Exception as e:
                logging.error(f"[EMU-UPDATE] {source.group}, older versions: {e}", exc_info=True)
        for item in found:
            if _is_core(item):
                item['name'] = self._backend.core_label(item['name'])
            item['crashed'] = bool(previous.notes(item['id']).get('told'))
        self._previous = found
        return found

    def forget(self, id_):
        """Delete that older version; False when an update is running."""
        lock = None if self.run['active'] else self.exclusive()
        if not lock:
            return False
        try:
            item = next((i for i in self.previous() if i['id'] == id_), None)
            for source in self._sources():
                if item and source.group == item['group']:
                    source.forget(item)
                    logging.info(f"[EMU-UPDATE] {id_}: older version deleted")
        finally:
            lock.release()
        return True

    def tell_crashes(self):
        """A toast when something that can go back crashed since the last look,
        once per version: some emulators crash each time they close."""
        began, older = time.time(), {i['id']: i for i in self.previous()}
        if older and not self.run['active']:
            for kind, core, at in crashes.since(self._crashes_since,
                                            self._backend._retroarch._host_subprocess_env()):
                ids = ([f'core:{core}', f'flatpak:{RETROARCH}'] if kind == 'retroarch'
                       else [f'standalone:{kind}', *(['standalone:armsx2'] if kind == 'pcsx2' else [])])
                item = next((older[i] for i in ids if i in older), None)
                # One from before the update was the older version's.
                if not item or item['crashed'] or at < item['since']:
                    continue
                item['crashed'] = True
                logging.info(f"[EMU-UPDATE] {item['id']} crashed: told it can go back")
                previous.note(item['id'], **{**previous.notes(item['id']), 'told': True})
                title = Msg('engine.toast.emulatorCrashed', f"{item['name']} crashed",
                            name=item['name'])
                body = Msg('engine.toast.canGoBack', 'If it happens again, go back to the older '
                           'version in Settings ▸ Emulators')
                _record_activity('error', title, body)
                push_notification('emulator_updates', title, body,
                                  action={'kind': 'emulator_updates'})
        # A big program's record takes a while to be written.
        self._crashes_since = began - 60

    def watch_crashes(self, stop):
        """Look after each game until ``stop``, and now and then for those
        auto-sync, which can be off, didn't see."""
        was_playing, looked = False, time.monotonic()
        while not stop.wait(CLOSED_POLL):
            playing = bool(getattr(self._backend._auto_sync, 'game_running', False))
            closed, was_playing = was_playing and not playing, playing
            if playing or not closed and time.monotonic() - looked < 600:
                continue
            looked = time.monotonic()
            try:
                self.tell_crashes()
            except Exception as e:
                logging.error(f"[EMU-UPDATE] looking for crashes: {e}", exc_info=True)

    # ── Once a day ───────────────────────────────────────────────────────────

    def auto_check(self):
        try:
            return self._backend._settings.get(
                'Notifications', 'emulator_updates', 'true') != 'false'
        except Exception:
            return True

    def set_auto_check(self, enabled):
        self._backend._settings.set('Notifications', 'emulator_updates',
                                    'true' if enabled else 'false')

    def _playing(self):
        """What plays, for the log, or ''."""
        # auto-sync's own flag stands still while sync isn't running, offline
        # for one, so the emulators are looked for here.
        if self._processes:
            return (', '.join(k for k, on in self._processes.poll().items() if on)
                    or ('a Steam game' if proc_watch.steam_game_running() else ''))
        return 'a game' if getattr(self._backend._auto_sync, 'game_running', False) else ''

    def loop(self, stop):
        """Look once a day until ``stop``, never while a game runs."""
        wait = FIRST_CHECK_AFTER
        while not stop.wait(wait):
            wait = 600
            try:
                if (not self.auto_check() or self._playing() or self.run['active']
                        # The setup wizard may be on screen, too.
                        or self._library_loading()):
                    continue
                with self._lock:
                    self._load()
                if self._due():
                    self.check()
                # A game opened during the check: told at a later turn.
                if not self._playing():
                    self.announce()
            except Exception as e:
                logging.error(f"[EMU-UPDATE] daily check: {e}", exc_info=True)

    def seen(self):
        """The list is on the user's screen: no toast to repeat it."""
        with self._lock:
            self._load()
            self._mark_announced(self.items, time.time())

    def _announced_lately(self, id_, now):
        return 0 <= now - self._announced.get(id_, 0) <= ANNOUNCE_AGAIN

    def _mark_announced(self, items, now):
        # All of them, so what is on the list today isn't tomorrow's toast.
        # The recent ones stay once installed: a nightly is back next day.
        self._announced = {
            **{k: at for k, at in self._announced.items() if self._announced_lately(k, now)},
            **{i['id']: now for i in items}}
        self._save()

    def announce(self):
        """One toast for everything not told about in the last week. What can
        only be updated from the desktop is left to the desktop's own."""
        now, desktop_only = time.time(), self._desktop_only()
        with self._lock:
            self._load()
            # Nor marked as told: the desktop's own reads the same list.
            ours = [i for i in self.items if i['id'] not in desktop_only]
            due = [i for i in ours if not i.get('held')
                   and not self._announced_lately(i['id'], now)]
            if not due:
                return
            self._mark_announced(ours, now)
        logging.info(f"[EMU-UPDATE] toast for {', '.join(i['id'] for i in due)}")
        push_notification(
            'emulator_updates',
            Msg('engine.toast.updatesAvailable', 'Updates in Settings ▸ Emulators'),
            self._summary(due), action={'kind': 'emulator_updates'})

    @staticmethod
    def _summary(items):
        cores = [i['name'] for i in items if _is_core(i)]
        names = [i['name'] for i in items if not _is_core(i)]
        if len(cores) <= 2:
            return ', '.join(names + cores)
        n = len(cores)
        if not names:
            return Msg('engine.toast.coreUpdates', f'{n} RetroArch cores', count=n)
        joined = ', '.join(names)
        return Msg('engine.toast.emulatorAndCoreUpdates',
                   f'{joined} and {n} RetroArch cores', names=joined, count=n)

    # ── Installing ───────────────────────────────────────────────────────────

    def start(self, ids, back=False):
        """Install these updates in the background; state() tells how far. With
        ``back``, the versions from before their last update instead."""
        reason = self._start(ids, back)
        if reason:
            logging.info(f"[EMU-UPDATE] {', '.join(ids or [])} not started: {reason}")
            return {'success': False, 'reason': reason}
        return {'success': True}

    @staticmethod
    def exclusive():
        """The lock to hold while writing emulators or cores, to be released, or
        None when it is taken: the desktop app and the Decky plugin can both be
        open, and two at once would write the same files."""
        machine_cache_dir().mkdir(parents=True, exist_ok=True)
        lock = ProcessLock(machine_cache_dir() / 'emulator_updates.lock')
        return lock if lock.acquire() else None

    def _start(self, ids, back):
        """Why not, or ''."""
        older = self.previous() if back and not self.run['active'] else []
        with self._lock:
            self._load()
            if self.run['active']:
                return 'busy'
            if self._playing():
                return 'playing'
            wanted = set(ids or [])
            todo = [i for i in (older if back else self.items) if i['id'] in wanted]
            if not todo:
                return 'nothing'
            lock = self.exclusive()
            if not lock:
                return 'elsewhere'
            self.run = {**IDLE, 'failed': [], 'active': True, 'count': len(todo),
                        'back': back}
        try:
            threading.Thread(target=self._install, args=(todo, lock), daemon=True,
                             name='emulator-updates').start()
        except RuntimeError:        # no thread to be had
            lock.release()
            self._step(active=False)
            raise
        return ''

    def _install(self, todo, lock):
        done, failed, back = [], self.run['failed'], self.run['back']
        new_done, new_failed = [], []       # not in Recent Activity yet

        def write_down():
            for title, body, bad in self._outcome(new_done, new_failed, back):
                _record_activity('error' if bad else 'emulator_update', title, body)
            new_done.clear()
            new_failed.clear()
        try:
            try:
                sources = {s.group: s for s in self._sources()}
            except Exception as e:
                logging.error(f"[EMU-UPDATE] nothing can be updated: {e}", exc_info=True)
                sources = {}
            pauses = iter(OFFLINE_PAUSES)
            for n, item in enumerate(todo, 1):
                logging.info(f"[EMU-UPDATE] {n}/{len(todo)} {_for_log(item)}: started")
                began = time.monotonic()
                self._step(id=item['id'], name=item['name'], position=n)
                r = self._update_one(sources, item, pauses, write_down)
                if self._stopping.is_set():
                    logging.info("[EMU-UPDATE] stopped: Ludo is closing")
                    break
                if r.get('unchanged'):
                    logging.info(f"[EMU-UPDATE] {item['id']}: nothing left to update")
                    self._drop(item)
                elif r['success']:
                    # The list can be a day old: what was installed is newer still.
                    item = {**item, 'latest': r.get('latest') or item['latest']}
                    logging.info(f"[EMU-UPDATE] {_for_log(item)}: done in "
                                 f"{time.monotonic() - began:.1f} s")
                    done.append(item)
                    new_done.append(item)
                    if back:
                        self._went_back(item)
                    else:
                        self._drop(item)
                else:
                    logging.warning(f"[EMU-UPDATE] {_for_log(item)}: failed, "
                                    f"{r['why'] or 'unknown'}: {r['message']}")
                    why = _why(r['why'], back)
                    entry = {'id': item['id'], 'group': item['group'], 'name': item['name'],
                             'why': r['why'], 'message': str(why), **msg_fields('message', why)}
                    new_failed.append(entry)
                    with self._lock:
                        failed.append(entry)
                    if r['why'] == 'gone' and not back:
                        self._drop(item)
                # At once, for a shutdown to lose nothing. The cores share a
                # row: there can be dozens, and the feed keeps only ten.
                if not _is_core(item):
                    write_down()
            write_down()
            if not all(map(_is_core, done)):
                # A new RetroDECK brings its own cores, in another folder.
                try:
                    self._backend._retroarch.refresh_installation()
                except Exception as e:
                    logging.warning(f"[EMU-UPDATE] detecting again: {e}")
        finally:
            lock.release()
            self._step(active=False)
        self._wait_for_game()
        if self._stopping.is_set():
            return
        for title, body, bad in self._outcome(done, failed, back):
            push_notification('emulator_updates', title, body, critical=bad,
                              action={'kind': 'emulator_updates'})

    def _update_one(self, sources, item, pauses, on_hold):
        """The source's answer. Begins again after a game interrupted it, and
        after each of ``pauses`` when offline: a Deck just woken up has no
        network for a moment. The run shares them, so a dead site costs it a
        minute, not one per item."""
        while True:
            self._step(percent=None, bytes_done=0, bytes_total=0)
            self._wait_for_game(on_hold)
            if self._stopping.is_set():
                return failure('Ludo is closing')
            try:
                source = sources[item['group']]
                r = (source.rollback if self.run['back'] else source.update)(item, self._progress)
            except Interrupted:
                logging.info(f"[EMU-UPDATE] {item['id']} interrupted")
                continue
            except Exception as e:
                logging.error(f"[EMU-UPDATE] {item['id']}: {e}", exc_info=True)
                r = failure(e)
            pause = next(pauses, None) if r.get('why') == 'offline' else None
            if pause is None:
                return r
            logging.info(f"[EMU-UPDATE] {item['id']}: offline, again in {pause} s: {r['message']}")
            self._stopping.wait(pause)

    def stop(self):
        """Ludo closes: give up what is being downloaded, and its partial file."""
        self._stopping.set()

    def _drop(self, item):
        with self._lock:
            self._load()
            self.items = [i for i in self.items if i['id'] != item['id']]
            self._save()

    def _went_back(self, item):
        """Its newer version is on offer again, only not pressed on the user:
        that is for the next one."""
        with self._lock:
            self._load()
            listed = next((i for i in self.items if i['id'] == item['id']), None)
            if listed:
                listed['current'] = item['latest']
            else:
                self.items.append({**item, 'current': item['latest'], 'latest': item['current'],
                                   'held': True})
            self._save()

    def _step(self, **values):
        with self._lock:
            self.run.update(values)

    def _wait_for_game(self, on_hold=lambda: None):
        held = ''
        while (what := self._playing()) and not self._stopping.is_set():
            if not held:
                held = what
                logging.info(f"[EMU-UPDATE] on hold: {what} is open")
                on_hold()
            self._step(waiting=True)
            self._stopping.wait(GAME_POLL)
        if held:
            logging.info("[EMU-UPDATE] going on")
        self._step(waiting=False)

    def _progress(self, percent, done=0, total=0):
        if self._stopping.is_set():
            raise Interrupted
        if time.monotonic() - self._game_checked_at > 1:
            self._game_checked_at = time.monotonic()
            if self._playing():
                # Nothing is replaced under a game, nor its connection taken.
                raise Interrupted
        self._step(percent=percent, bytes_done=done, bytes_total=total)

    def _outcome(self, done, failed, back=False):
        """What a run did, as (title, text, whether it is bad news)."""
        if back:        # one at a time
            return ([(Msg('engine.toast.wentBack', f"{i['name']}: older version back",
                          name=i['name']), _versions(i), False) for i in done]
                    + [(Msg('engine.toast.goBackFailed', f"{f['name']} could not go back to its "
                            'older version', name=f['name']), _why(f['why'], back), True)
                       for f in failed])
        messages = []
        if len(done) == 1:
            i = done[0]
            messages.append((_updated(i), _open_after(i) if i.get('open_after') else _versions(i),
                             False))
        elif done:
            messages.append((Msg('engine.toast.updatesInstalled', f'{len(done)} updates installed',
                                 count=len(done)), self._summary(done), False))
            # It still needs the user, whose list no longer shows it.
            messages += [(_updated(i), _open_after(i), False) for i in done if i.get('open_after')]
        if len(failed) == 1:
            f = failed[0]
            messages.append((Msg('engine.toast.updateFailed', f"{f['name']} could not be updated",
                                 name=f['name']), WHY.get(f['why'], WHY['']), True))
        elif failed:
            messages.append((Msg('engine.toast.updatesFailed', f'{len(failed)} updates failed',
                                 count=len(failed)),
                             WHY['space'] if any(f['why'] == 'space' for f in failed)
                             else self._summary(failed), True))
        return messages
