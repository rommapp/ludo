"""Pause and quit a game that runs in an emulator of its own.

Such an emulator takes no commands, so pausing is stopping its process, and
quitting is a signal. Both are all or nothing, which shapes this module:

  * A stopped game must never stay so because Ludo is gone. A guard process
    holds it, and lets go when its pipe from Ludo closes.
  * A stopped game drops out of an online match: one that is online is left
    running, or let go again within half a second.
  * Several of these end on the spot when told to, whatever they were writing.
    So a quit lets the game run on until its saves have been still for a while.
"""
import logging
import os
import signal
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from . import proc_watch, shell

# Saves untouched for this long are finished ones; the game runs meanwhile.
QUIET = 1.5
# A game that never stops writing is closed all the same.
QUIET_LIMIT = 10.0
# Time to close by itself before it is ended.
CLOSE_LIMIT = 8.0
# Where a cemuhook motion server (DSU) listens.
MOTION_PORT = 26760
# How long a game stays stopped for a menu that doesn't show up.
UNSEEN_LIMIT = 10.0

# What makes each close, tried on the real ones. Eden answers SIGTERM with "Are
# you sure?" and stays; SIGINT ends it with no question. Xenia hears both and
# does nothing. For the others SIGTERM is a clean close, or the same as the end.
QUIT_SIGNAL = {'eden': signal.SIGINT, 'xenia': signal.SIGHUP}
# These have no answer of their own to any signal. SDL catches SIGTERM and INT
# for them (RPCS3: once a controller is set up) and nothing comes of it: no use
# waiting long.
QUIT_TIME = {'rpcs3': 2.0, 'vita3k': 2.0}
# Asks GitHub for its news at every start and keeps the connection: a web page
# is not a match.
WEB_IS_NOT_PLAY = {'vita3k'}

# Holds the processes until stdin says or closes: Ludo gone counts as "go on".
_GUARD = '''
import os, signal, sys
pids = [int(p) for p in sys.argv[1:]]
def tell(sig):
    for p in pids:
        try: os.kill(p, sig)
        except OSError: pass
for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
    signal.signal(s, lambda *a: sys.exit())
try:
    tell(signal.SIGSTOP)
    os.write(1, b"1")
    os.read(0, 1)
finally:
    tell(signal.SIGCONT)
'''


def newest_change(roots):
    """When anything below these folders last changed; 0 with nothing there."""
    newest, todo = 0.0, [str(r) for r in roots]
    while todo:
        folder = todo.pop()
        try:
            newest = max(newest, os.stat(folder).st_mtime)
            with os.scandir(folder) as entries:
                for e in entries:
                    if e.is_dir(follow_symlinks=False):
                        todo.append(e.path)
                    else:
                        newest = max(newest, e.stat(follow_symlinks=False).st_mtime)
        except OSError:
            continue
    return newest


def wait_quiet(roots, quiet=QUIET, limit=QUIET_LIMIT):
    """Wait until these saves have been still for `quiet` seconds, watched for
    at least that long. False when they never were."""
    began = still_since = time.monotonic()
    seen, took = newest_change(roots), 0.0
    while time.monotonic() - began < limit:
        if time.monotonic() - still_since >= quiet:
            return True
        # A folder that takes long to look through is looked at less often.
        time.sleep(max(0.1, 2 * took))
        looked = time.monotonic()
        now = newest_change(roots)
        took = time.monotonic() - looked
        if now != seen:
            seen, still_since = now, time.monotonic()
    return False


def close(pids, kind, limit=None):
    """Tell the emulator to quit; end it if it won't. `pids()` lists what is
    left of it. True once nothing is."""
    if limit is None:
        limit = QUIT_TIME.get(kind, CLOSE_LIMIT)
    for sig, seconds in ((QUIT_SIGNAL.get(kind, signal.SIGTERM), limit),
                         (signal.SIGKILL, 2.0)):
        for pid in pids():
            try:
                os.kill(pid, sig)
            except OSError as e:
                logging.debug(f"[ingame] could not signal {kind} ({pid}): {e}")
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if not pids():
                return True
            time.sleep(0.05)
        logging.info(f"[ingame] {kind} is still open {seconds:.0f} s after signal {int(sig)}")
    return not pids()


def _comes_from(pid, ancestor):
    seen = set()
    while pid > 1 and pid not in seen:
        if pid == ancestor:
            return True
        seen.add(pid)
        try:
            with open(f'/proc/{pid}/stat', 'rb') as f:
                pid = int(f.read().rsplit(b')', 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            return False
    return False


def _is_kind(pid, comm, kind):
    """Is this process that emulator itself? Its name can say so, or be one that
    many AppImages share (PCSX2's is "AppRun"): then the program it runs does.

    Never an AppImage's other process, which serves the files the emulator runs
    from and often has the better name: stopping that pauses nothing, and
    ending it pulls them from under a running game.
    """
    exe = proc_watch.read_exe(pid)
    if exe.lower().endswith('.appimage'):
        return False
    if kind == 'rpcs3':
        return proc_watch.is_rpcs3(comm, proc_watch._read_cmdline(pid), exe)
    return kind in (proc_watch.classify_comm(comm),
                    proc_watch.classify_comm(os.path.basename(exe)))


def processes(kind, launched=None, since=0):
    """The processes that are this emulator. With `launched`, the pid it was
    started as, only those: the player may have another one open. When none
    comes from it any more, those started after it, `since` (start_time)."""
    found = []
    try:
        pids = [int(d) for d in os.listdir('/proc') if d.isdigit()]
    except OSError:
        return []
    for pid in pids:
        try:
            if os.stat(f'/proc/{pid}').st_uid != os.getuid():
                continue
        except OSError:
            continue
        stat = proc_watch._read_stat(pid)
        if stat and not proc_watch._dead(stat[1]) and stat[2] >= since \
                and _is_kind(pid, stat[0], kind):
            found.append(pid)
    if launched:
        found = [p for p in found if _comes_from(p, launched)] or found
    return sorted(found)


def start_time(pid):
    stat = proc_watch._read_stat(pid)
    return stat[2] if stat else 0


def online(pids, web=True):
    """Is there a connection to another machine? Without `web`, one to a web
    server doesn't count."""
    try:
        import psutil
        for pid in pids:
            p = psutil.Process(pid)
            conns = getattr(p, 'net_connections', None) or p.connections
            for c in conns(kind='inet'):
                if c.raddr and c.status in ('ESTABLISHED', 'NONE') \
                        and not c.raddr[0].startswith(('127.', '::ffff:127.')) \
                        and c.raddr[0] != '::1' and (web or c.raddr[1] != 443):
                    return True
    except Exception as e:
        logging.debug(f"[ingame] connections not known: {e}")
    return False


def _udp_table(pid):
    """(port, bytes waiting to be read, inode) of the machine's UDP sockets, as
    this process's network has them."""
    for name in ('udp', 'udp6'):
        try:
            with open(f'/proc/{pid}/net/{name}') as f:
                lines = f.read().splitlines()[1:]
        except OSError:
            continue
        for line in lines:
            c = line.split()
            yield int(c[1].rsplit(':', 1)[1], 16), int(c[4].split(':')[1], 16), c[9]


def hears_from_outside(pids):
    """Is mail piling up for these stopped processes? Many matches are played
    over UDP without a connection, and a socket alone says nothing: Cemu has one
    open all the time."""
    try:
        for pid in pids:
            table = list(_udp_table(pid))
            # A motion server on this machine sends to emulators all the time.
            if any(port == MOTION_PORT for port, _, _ in table):
                return False
            waiting = {f'socket:[{inode}]' for _, size, inode in table if size}
            if not waiting:
                continue
            for fd in os.scandir(f'/proc/{pid}/fd'):
                try:
                    if os.readlink(fd.path) in waiting:
                        return True
                except OSError:
                    continue
    except OSError as e:
        logging.debug(f"[ingame] sockets not known: {e}")
    return False


def gamescope_picture(pids, timeout=3):
    """Gaming Mode's own picture of the game, without anything on top of it, or
    None. There an emulator's window can't be read the usual way."""
    ctl = shutil.which('gamescopectl')
    if not ctl:
        return None
    for pid in pids:
        try:
            env = dict(e.split(b'=', 1) for e in
                       Path(f'/proc/{pid}/environ').read_bytes().split(b'\0') if b'=' in e)
        except OSError:
            continue
        where = {k: os.fsdecode(env[k.encode()]) for k in
                 ('GAMESCOPE_WAYLAND_DISPLAY', 'XDG_RUNTIME_DIR') if env.get(k.encode())}
        if len(where) < 2:
            continue
        with tempfile.TemporaryDirectory(prefix='ludo-shot-') as d:
            path = Path(d) / 'game.png'
            end = time.monotonic() + timeout
            try:
                subprocess.run([ctl, 'screenshot', str(path)], env={'PATH': os.defpath, **where},
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=timeout)
                # It answers at once and writes the file after that.
                while time.monotonic() < end:
                    if path.exists() and (raw := path.read_bytes()).endswith(b'IEND\xaeB`\x82'):
                        return raw
                    time.sleep(0.02)
            except (OSError, subprocess.SubprocessError) as e:
                logging.debug(f"[ingame] no picture from gamescope: {e}")
        return None
    return None


class Standalone:
    """The running game, as the menu sees it. Same calls as ingame.InGame,
    without states: these emulators can't be asked for one."""

    can_save = can_restart = synced = False
    port = None
    discs = ()
    disc = 0

    def __init__(self, kind, launched_pid=None, save_roots=()):
        self.kind = kind
        self.save_roots = [Path(r) for r in save_roots]
        self._launched = launched_pid
        self._since = start_time(launched_pid) if launched_pid else 0
        self._guard = None
        self._unseen = None
        self._lock = threading.RLock()

    def pids(self):
        return processes(self.kind, self._launched, self._since)

    def answers(self):
        return bool(self.pids())

    def status(self):
        return ('PAUSED' if self._guard else 'PLAYING') if self.pids() else ''

    def freeze(self):
        """Stop the game where it is. False when it isn't there, or is online."""
        with self._lock:
            if self._guard:
                return True
            pids = self.pids()
            if not pids or online(pids, self.kind not in WEB_IS_NOT_PLAY):
                return False
            try:
                exe, env = shell.python()
                guard = subprocess.Popen(
                    [exe, '-I', '-S', '-c', _GUARD, *map(str, pids)], env=env,
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE)
            except OSError as e:
                logging.warning(f"[ingame] could not pause {self.kind}: {e}")
                return False
            self._guard = guard
            # Lets go again if no menu ever comes up to say pause().
            self._unseen = threading.Timer(UNSEEN_LIMIT, self.thaw)
            self._unseen.daemon = True
            self._unseen.start()
            return guard.stdout.read(1) == b'1'

    def thaw(self):
        with self._lock:
            self._seen()
            guard, self._guard = self._guard, None
            if guard:
                guard.stdin.close()
                guard.wait(5)
                guard.stdout.close()

    def _seen(self):
        timer, self._unseen = self._unseen, None
        if timer:
            timer.cancel()

    def pause(self):
        """The menu is up. The game has been paused since it was asked for, or
        isn't at all (online)."""
        with self._lock:
            self._seen()
            if self._guard and hears_from_outside(self.pids()):
                logging.info(f"[ingame] {self.kind} is online: not paused")
                self.thaw()
            return self._guard is not None

    def resume(self, covered=False):
        self.thaw()
        return True

    def screenshot(self, timeout=3):
        """The game's picture, or None. Stopped first, so that it shows the
        very moment the game carries on from."""
        self.freeze()
        raw = gamescope_picture(self.pids(), timeout)
        if raw:
            return raw
        try:
            exe, env = shell.python()
            shot = subprocess.run(
                [exe, '-I', '-S', str(Path(__file__).with_name('window_shot.py')),
                 self.kind], env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=timeout)
            return shot.stdout if shot.returncode == 0 and shot.stdout else None
        except (OSError, subprocess.SubprocessError) as e:
            logging.debug(f"[ingame] no picture: {e}")
            return None

    def states(self):
        return []

    def quit(self):
        with self._lock:
            self.thaw()
            if not wait_quiet(self.save_roots):
                logging.warning(f"[ingame] {self.kind} never stopped writing its saves")
            return close(self.pids, self.kind)

    def wait_gone(self, timeout=10.0):
        """After quit: True once none of it is left."""
        end = time.monotonic() + timeout
        while self.pids():
            if time.monotonic() >= end:
                return False
            time.sleep(0.05)
        return True

    def watch_end(self):
        """However long it is played: True once it is gone, False at once when
        it isn't there."""
        pids = self.pids()
        while any(_still(pid) for pid in pids):
            time.sleep(0.5)
        return bool(pids)


def _still(pid):
    stat = proc_watch._read_stat(pid)
    return bool(stat) and not proc_watch._dead(stat[1])
