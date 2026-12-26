"""Which emulators are running, in one cheap look at /proc.

The sync monitor used to answer "is RetroArch / Eden / Cemu up?" with three
separate whole-table scans every second -- psutil reading comm, cmdline and
status for every process, then two more /proc walks for Eden and Cemu. On a
handheld that was 15-43% of a core with nothing running at all.

This module answers all three together:

* A full scan reads ONE file per process, /proc/<pid>/stat, which carries the
  name (comm), the state (for the zombie check) and the start time (to tell a
  reused PID from the process we saw before). The command line is read only
  when the name alone can't decide -- RetroArch inside a flatpak/snap/AppImage
  wrapper, or a core that renamed RetroArch's main thread (PPSSPP does) -- and
  that verdict is cached per process, so a steady system reads no cmdlines.
* Once an emulator is found, its PIDs are remembered and re-checked by reading
  just their own stat file. A full scan runs again only every
  RUNNING_RESCAN seconds (to notice a second emulator) or as soon as every
  remembered PID of an emulator has gone (to confirm a close before announcing
  it -- a wrapper exiting while the real emulator carries on is not a close).

The matching rules are the ones the separate checks used, unchanged:
RetroArch as AutoSyncManager.is_retroarch_running() decided it (plus the
interpreter/shell exclusion RetroArchInterface.emulator_process_running()
already had), Eden and Cemu as emulator_saves._pids_named() did. Zombies are
never running emulators (see _pids_named for why that matters).

Linux only; available() says whether /proc is there. Elsewhere callers keep
their old checks.
"""
import os
import threading
import time
from pathlib import Path

KINDS = ('retroarch', 'eden', 'cemu', 'xemu', 'rpcs3', 'ryujinx', 'xenia', 'pcsx2',
         'vita3k')

# Interpreters and shells are never the emulator, and they are exactly what
# carries "retroarch" in a command line by accident -- a script about
# RetroArch, or a grep for it. Same list as emulator_process_running().
NOT_EMULATORS = frozenset(('python', 'python3', 'bash', 'sh', 'zsh', 'fish',
                           'node', 'grep', 'pgrep', 'ugrep', 'awk', 'sed'))

# Seconds between full scans while an emulator is known to be running.
RUNNING_RESCAN = 10.0
# The monitor's tick while something runs (or a launch is expected), and idle.
ACTIVE_INTERVAL = 1.0
IDLE_INTERVAL = 3.0
# After Ludo launches a game, scan every tick for this long so the emulator is
# seen (and the play session starts) within a second rather than an idle tick.
EXPECT_WINDOW = 60.0

_PF_KTHREAD = 0x00200000

_PROC = '/proc'

_hint_lock = threading.Lock()
_hint_pids = []
_expect_until = 0.0


def expect_launch(pid=None):
    """Ludo is starting a game: every watcher looks hard for the next
    EXPECT_WINDOW seconds. `pid` is the process Ludo spawned, if it did."""
    global _expect_until
    with _hint_lock:
        _expect_until = time.monotonic() + EXPECT_WINDOW
        if pid:
            _hint_pids.append(int(pid))


def available():
    return os.path.isdir(os.path.join(_PROC, 'self'))


def _read_stat(pid):
    """(comm, state, starttime, is_kernel_thread) for `pid`, or None if gone."""
    try:
        with open(f'{_PROC}/{pid}/stat', 'rb') as f:
            raw = f.read()
    except OSError:
        return None
    try:
        # "pid (comm) S ppid ...": comm may itself hold spaces or parens, so
        # split on the LAST ')'.
        close = raw.rindex(b')')
        comm = raw[raw.index(b'(') + 1:close].decode('utf-8', 'replace')
        rest = raw[close + 2:].split()
        state = rest[0].decode('ascii', 'replace')
        flags = int(rest[6])       # field 9
        start = int(rest[19])      # field 22
    except (ValueError, IndexError):
        return None
    return comm, state, start, bool(flags & _PF_KTHREAD)


def _read_cmdline(pid):
    try:
        with open(f'{_PROC}/{pid}/cmdline', 'rb') as f:
            raw = f.read()
    except OSError:
        return []
    return [a.decode('utf-8', 'replace') for a in raw.split(b'\0') if a]


def _dead(state):
    return state in ('Z', 'X', 'x')


def classify_comm(comm):
    """The emulator a process name alone proves, None if it proves it is not
    one, or '?' when only the command line can tell."""
    name = comm.strip().lower()
    if name == 'retroarch':
        return 'retroarch'
    if name.startswith('eden'):
        return 'eden'
    if name.startswith(('ryujinx', 'ryubing', 'kenji')):
        return 'ryujinx'
    if name.startswith('cemu'):
        return 'cemu'
    if name.startswith('xenia'):
        return 'xenia'
    if name in ('xemu', 'vita3k'):
        return name
    # pcsx2-qt, or its AppImage's runtime ("pcsx2-Qt.AppIm", the file name
    # cut to 15 characters). ARMSX2 is its ARM fork, and shares its saves.
    if name.startswith(('pcsx2', 'armsx2')):
        return 'pcsx2'
    return '?'


def runs_a_core(cmdline):
    """``-L <a libretro core>`` is on this command line: RetroArch, whatever its
    program is called (an AppImage's is its file name, or AppRun)."""
    return any(flag == '-L' and '_libretro.' in Path(core).name.lower()
               for flag, core in zip(cmdline, cmdline[1:]))


def is_rpcs3(comm, cmdline, exe=''):
    """Is this process an RPCS3 that plays, or shows its window?

    Its AppImage runs it through AppRun.wrapped, a name many AppImages share,
    so then the program itself (``exe``, /proc/<pid>/exe) says which. Installing
    firmware or packages (--headless), or looking inside the AppImage, is no
    game.
    """
    name = comm.strip().lower()
    if not (name.startswith('rpcs3')
            or name == 'apprun.wrapped' and os.path.basename(exe) == 'rpcs3'
            or cmdline and os.path.basename(cmdline[0]).lower() == 'rpcs3'):
        return False
    return not any(a in ('--headless', '--appimage-extract') for a in cmdline[1:])


def read_exe(pid):
    try:
        return os.readlink(f'{_PROC}/{pid}/exe')
    except OSError:
        return ''


def cmdline_is_retroarch(cmdline, comm, own_app_id):
    """AutoSyncManager.is_retroarch_running()'s command-line rules."""
    if not cmdline:
        return False
    # A core may rename RetroArch's main thread (PPSSPP does): the program
    # name still says what it is.
    if Path(cmdline[0]).name.lower() == 'retroarch':
        return True
    if comm.strip().lower() in NOT_EMULATORS:
        return False
    # Before the test for our own name, which a game started from our library
    # folder has on its command line too.
    if runs_a_core(cmdline):
        return True
    cmd = ' '.join(cmdline).lower()
    return ('retroarch' in cmd
            and (not own_app_id or own_app_id not in cmd)
            and ('--menu' in cmd or '--verbose' in cmd or '.so' in cmd
                 or 'content' in cmd or 'bwrap' in cmd))


def steam_game_running():
    """Is a game started from Steam open, whatever plays it? Steam runs each
    under its own ``reaper SteamLaunch AppId=...``. The one Ludo itself was
    started under, as a shortcut, doesn't count."""
    ours, pid = set(), os.getpid()
    while pid and pid not in ours:
        ours.add(pid)
        try:
            with open(f'{_PROC}/{pid}/stat', 'rb') as f:
                pid = int(f.read().rsplit(b')', 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            break
    try:
        pids = [int(n) for n in os.listdir(_PROC) if n.isdigit()]
    except OSError:
        return False
    for pid in pids:
        st = _read_stat(pid)
        if st and st[0] == 'reaper' and not _dead(st[1]) and pid not in ours \
                and 'SteamLaunch' in _read_cmdline(pid):
            return True
    return False


class ProcWatch:
    """Remembers what it found so the next look can be cheap. Thread-safe."""

    def __init__(self, own_app_id=None, clock=time.monotonic, self_pid=None, hints=True):
        """``hints``: take the PIDs of expect_launch(). They go to the first to
        ask, so only the sync monitor does."""
        self._hints = hints
        self._app_id = own_app_id
        self._clock = clock
        self._me = self_pid if self_pid is not None else os.getpid()
        self._lock = threading.Lock()
        # kind -> {pid: starttime} of processes last seen as that emulator
        self._tracked = {k: {} for k in KINDS}
        # (pid, starttime, comm) -> an emulator or None, from a cmdline read
        self._cmd_verdicts = {}
        self._last_full = None
        self.full_scans = 0   # for tests and profiling

    # -- launches ---------------------------------------------------------
    def expecting(self):
        return time.monotonic() < _expect_until

    def _judge(self, pid, comm):
        """The emulator a process is when its name can't tell, or None."""
        cmdline = _read_cmdline(pid)
        if is_rpcs3(comm, cmdline, read_exe(pid)):
            return 'rpcs3'
        return 'retroarch' if cmdline_is_retroarch(cmdline, comm, self._app_id) else None

    def _adopt_hints(self):
        """Track the PIDs Ludo spawned itself, so they are checked every tick
        from launch on; the next full scan classifies them for good."""
        with _hint_lock:
            pids = list(_hint_pids)
            _hint_pids.clear()
        for pid in pids:
            st = _read_stat(pid)
            if not st or _dead(st[1]):
                continue
            kind = classify_comm(st[0])
            if kind == '?':
                kind = self._judge(pid, st[0])
            if kind in KINDS:
                with self._lock:
                    self._tracked[kind][pid] = st[2]

    # -- scanning ---------------------------------------------------------
    def scan(self):
        """Full scan. Returns {kind: set(pids)} and replaces what is tracked."""
        found = {k: {} for k in KINDS}
        verdicts = {}
        try:
            entries = os.listdir(_PROC)
        except OSError:
            entries = []
        for name in entries:
            if not name.isdigit():
                continue
            pid = int(name)
            if pid == self._me:
                continue
            st = _read_stat(pid)
            if st is None:
                continue
            comm, state, start, kthread = st
            if _dead(state) or kthread:
                continue
            kind = classify_comm(comm)
            if kind == '?':
                key = (pid, start, comm)
                if key in self._cmd_verdicts:
                    kind = self._cmd_verdicts[key]
                else:
                    kind = self._judge(pid, comm)
                verdicts[key] = kind
            if kind in KINDS:
                found[kind][pid] = start
        with self._lock:
            # Only live processes are kept, so the cache cannot grow without end.
            self._cmd_verdicts = verdicts
            self._tracked = found
            self._last_full = self._clock()
            self.full_scans += 1
        return {k: set(v) for k, v in found.items()}

    def _still_alive(self, pid, start):
        st = _read_stat(pid)
        return st is not None and st[2] == start and not _dead(st[1])

    def poll(self):
        """{kind: bool} for the monitor's tick: cheap while nothing changes.

        Idle (nothing tracked): a full scan -- the caller spaces these out with
        next_interval(). Running: only the remembered PIDs are read, plus a full
        scan every RUNNING_RESCAN seconds, and at once when an emulator's PIDs
        have all gone so a close is confirmed before it is reported.
        """
        if self._hints and _hint_pids:
            self._adopt_hints()
        with self._lock:
            tracked = {k: dict(v) for k, v in self._tracked.items()}
            last = self._last_full
        if not any(tracked.values()) or last is None \
                or self._clock() - last >= RUNNING_RESCAN:
            found = self.scan()
            return {k: bool(found[k]) for k in KINDS}
        alive = {k: {p: s for p, s in tracked[k].items() if self._still_alive(p, s)}
                 for k in KINDS}
        if any(tracked[k] and not alive[k] for k in KINDS):
            found = self.scan()
            return {k: bool(found[k]) for k in KINDS}
        with self._lock:
            self._tracked = alive
        return {k: bool(alive[k]) for k in KINDS}

    def next_interval(self, running):
        return ACTIVE_INTERVAL if (running or self.expecting()) else IDLE_INTERVAL
