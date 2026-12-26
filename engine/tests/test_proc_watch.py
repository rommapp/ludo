#!/usr/bin/env python3
"""One /proc pass finds RetroArch, Eden and Cemu, and stays cheap while idle.

The monitor used to run three whole-table scans every second (psutil for
RetroArch, two /proc walks for Eden and Cemu) -- 15-43% of a handheld core with
nothing running. proc_watch does one pass reading one file per process, reads a
command line only for a process it has not judged before, re-checks just the
known PIDs while a game runs, and spaces idle looks out. None of that may cost
a close event, a zombie, or the matching rules the old checks had.
"""
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from romm_sync_engine import paths, proc_watch  # noqa: E402
from romm_sync_engine.sync_core import AutoSyncManager  # noqa: E402

paths.set_app_id('ludo')

FAILURES = []


def check(label, got, want):
    ok = got == want
    print(f"{'ok  ' if ok else 'FAIL'} {label}: got={got!r} want={want!r}")
    if not ok:
        FAILURES.append(label)


class FakeProc:
    """A /proc tree on disk: <pid>/stat and <pid>/cmdline."""

    def __init__(self):
        self.root = tempfile.mkdtemp(prefix='fakeproc-')
        os.makedirs(os.path.join(self.root, 'self'))
        proc_watch._PROC = self.root

    def add(self, pid, comm, argv=(), state='S', start=100, kthread=False):
        d = os.path.join(self.root, str(pid))
        os.makedirs(d, exist_ok=True)
        flags = 0x00200000 if kthread else 0x00400000
        # pid (comm) state ppid pgrp session tty tpgid flags ... starttime(22)
        fields = [state, '1', '1', '1', '0', '-1', str(flags)] + ['0'] * 12 + [str(start), '0']
        with open(os.path.join(d, 'stat'), 'w') as f:
            f.write(f"{pid} ({comm}) " + ' '.join(fields) + "\n")
        with open(os.path.join(d, 'cmdline'), 'wb') as f:
            f.write(b''.join(a.encode() + b'\0' for a in argv))

    def kill(self, pid):
        d = os.path.join(self.root, str(pid))
        for n in os.listdir(d):
            os.remove(os.path.join(d, n))
        os.rmdir(d)


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


RA_ARGV = ['/app/retrodeck/components/retroarch/bin/retroarch', '-L',
           '/app/retrodeck/components/retroarch/rd_extras/cores/ppsspp_libretro.so',
           '/roms/psp/Pangya.chd', '--appendconfig', '/home/deck/ludo-launch.cfg']


def counting_cmdline():
    calls = []
    real = proc_watch._read_cmdline

    def read(pid):
        calls.append(pid)
        return real(pid)
    proc_watch._read_cmdline = read
    return calls, lambda: setattr(proc_watch, '_read_cmdline', real)


def test_matching():
    fp = FakeProc()
    fp.add(2, 'kthreadd', kthread=True)
    fp.add(10, 'systemd', ['/usr/lib/systemd/systemd'])
    fp.add(11, 'retroarch', RA_ARGV)
    fp.add(12, 'eden', ['/usr/bin/eden'])
    fp.add(13, 'Cemu', ['/app/bin/Cemu'])
    fp.add(14, 'xemu', ['/app/retrodeck/components/xemu/bin/xemu'])
    fp.add(15, 'rpcs3', ['/app/retrodeck/components/rpcs3/bin/rpcs3'])
    fp.add(16, 'Ryujinx', ['/app/bin/Ryujinx'])
    fp.add(17, 'pcsx2-qt', ['/tmp/.mount_pcsx2/usr/bin/pcsx2-qt'])
    # The AppImage's runtime, named after the file, cut to 15 characters.
    fp.add(18, 'pcsx2-Qt.AppIm', ['/home/deck/Applications/pcsx2-Qt.AppImage'])
    fp.add(19, 'armsx2-qt', ['/tmp/.mount_armsx2/usr/bin/armsx2-qt'])
    fp.add(20, 'ARMSX2-3.0.5-Li', ['/home/u/Applications/ARMSX2-3.0.5-Linux-arm64.AppImage'])
    w = proc_watch.ProcWatch(own_app_id='ludo', self_pid=1)
    found = w.scan()
    check('retroarch by name', found['retroarch'], {11})
    check('eden by name prefix', found['eden'], {12})
    check('cemu by name prefix, any case', found['cemu'], {13})
    check('xemu by name', found['xemu'], {14})
    check('RPCS3 by name', found['rpcs3'], {15})
    check('Ryujinx by name', found['ryujinx'], {16})
    check('PCSX2, ARMSX2 and their AppImages by name prefix, any case', found['pcsx2'],
          {17, 18, 19, 20})

    # RPCS3's AppImage: its runtime, and the program under a name many share.
    fp = FakeProc()
    game = ['--no-gui', '--fullscreen', '/saves/retroarch/content/G']
    def wrapped(pid, exe, args=()):
        fp.add(pid, 'AppRun.wrapped', ['/tmp/.mount_x/AppRun.wrapped', *args])
        os.symlink(exe, os.path.join(fp.root, str(pid), 'exe'))
    fp.add(60, 'rpcs3.AppImage', ['/home/u/Applications/rpcs3.AppImage', *game])
    fp.add(61, 'rpcs3-v0.0.44-2', ['/home/u/rpcs3-v0.0.44-20769_linux64.AppImage'])
    wrapped(62, '/tmp/.mount_x/usr/bin/rpcs3', game)
    wrapped(63, '/tmp/.mount_y/usr/bin/other-app')
    wrapped(64, '/tmp/.mount_x/usr/bin/rpcs3', ['--headless', '--installpkg', '/p'])
    fp.add(65, 'rpcs3', ['/app/bin/rpcs3', '--headless', '--installfw', '/f'])
    fp.add(66, 'rpcs3.AppImage', ['/a/rpcs3.AppImage', '--appimage-extract', 'usr/bin/rpcs3'])
    found = proc_watch.ProcWatch(own_app_id='ludo', self_pid=1).scan()
    check('RPCS3 through its AppImage, not another app nor an install',
          (found['rpcs3'], found['retroarch']), ({60, 61, 62}, set()))

    fp = FakeProc()
    fp.add(20, 'retroarch', RA_ARGV, state='Z')
    fp.add(21, 'eden', state='Z')
    fp.add(22, 'cemu', state='X')
    found = proc_watch.ProcWatch(own_app_id='ludo', self_pid=1).scan()
    check('zombies are not emulators', [found[k] for k in proc_watch.KINDS],
          [set()] * len(proc_watch.KINDS))

    fp = FakeProc()
    fp.add(30, 'EmuThread', RA_ARGV)                     # PPSSPP renamed the thread
    fp.add(31, 'bwrap', ['bwrap', '--args', '42', 'retroarch', '-L', 'core.so'])
    fp.add(32, 'flatpak', ['flatpak', 'run', 'org.libretro.RetroArch', '-L', 'x.so', 'rom'])
    found = proc_watch.ProcWatch(own_app_id='ludo', self_pid=1).scan()
    check('renamed thread, bwrap and flatpak wrappers count', found['retroarch'], {30, 31, 32})

    fp = FakeProc()
    argv = ['-L', '/h/.config/retroarch/cores/cemu_libretro.so', '/h/Ludo/roms/wiiu/G.wua']
    fp.add(35, 'RetroArch-Linux', ['/h/Applications/RetroArch-Linux-x86_64.AppImage', *argv])
    fp.add(36, 'AppRun', ['/tmp/.mount_RetroA/AppRun', *argv])
    found = proc_watch.ProcWatch(own_app_id='ludo', self_pid=1).scan()
    check('an AppImage playing a game from our own folder counts', found['retroarch'], {35, 36})

    fp = FakeProc()
    fp.add(40, 'grep', ['grep', 'retroarch', 'content_history.lpl'])
    fp.add(41, 'bash', ['bash', '-c', 'echo retroarch --verbose'])
    fp.add(42, 'python3', ['python3', '-m', 'ludo_app', '--retroarch-content'])
    fp.add(43, 'ludo', ['/opt/ludo/ludo', '--retroarch-content', 'x.so'])
    fp.add(44, 'retroarch', RA_ARGV)
    found = proc_watch.ProcWatch(own_app_id='ludo', self_pid=44).scan()
    check('shells, greps, our own app and our own pid are not RetroArch',
          found['retroarch'], set())

    fp = FakeProc()
    fp.add(50, 'weird) (name', ['x'])
    fp.add(51, 'eden (2)', ['eden'])
    found = proc_watch.ProcWatch(self_pid=1).scan()
    check('a name holding parens and spaces parses', found['eden'], {51})


def test_same_rules_as_old_check():
    """Every process the old psutil check judged, the scanner judges alike."""
    import types
    cases = [('retroarch', RA_ARGV), ('EmuThread', RA_ARGV),
             ('python3', ['python3', '-m', 'ludo_app', '--retroarch-content']),
             ('flatpak', ['flatpak', 'run', 'org.libretro.RetroArch', '-L', 'x.so']),
             ('sway', ['sway']), ('bwrap', ['bwrap', 'retroarch'])]
    for name, argv in cases:
        fake = types.ModuleType('psutil')

        class P:
            info = {'pid': 4242, 'name': name, 'cmdline': argv, 'status': 'sleeping'}
        fake.process_iter = lambda attrs: iter([P()])
        for err in ('NoSuchProcess', 'AccessDenied', 'ZombieProcess'):
            setattr(fake, err, type(err, (Exception,), {}))
        saved = sys.modules.get('psutil')
        sys.modules['psutil'] = fake
        try:
            old = AutoSyncManager.__new__(AutoSyncManager).is_retroarch_running()
        finally:
            if saved is not None:
                sys.modules['psutil'] = saved
        fp = FakeProc()
        fp.add(4242, name, argv)
        new = bool(proc_watch.ProcWatch(own_app_id='ludo', self_pid=1).scan()['retroarch'])
        check(f'same verdict as before for {name} {argv[:3]}', new, old)


def test_cmdline_read_once():
    fp = FakeProc()
    for pid in range(100, 160):
        fp.add(pid, f'daemon{pid}', [f'/usr/bin/daemon{pid}'])
    fp.add(2, 'kworker/0:1', kthread=True)
    calls, restore = counting_cmdline()
    try:
        w = proc_watch.ProcWatch(self_pid=1)
        w.scan()
        first = len(calls)
        w.scan()
        w.scan()
        check('first scan reads each user process cmdline once', first, 60)
        check('later scans read no cmdline for processes already judged', len(calls), first)
        fp.kill(100)
        fp.add(100, 'daemon100', ['/usr/bin/daemon100'], start=999)   # PID reused
        w.scan()
        check('a reused PID is judged again', len(calls), first + 1)
    finally:
        restore()


def test_poll_cheap_while_running():
    fp = FakeProc()
    for pid in range(100, 140):
        fp.add(pid, f'd{pid}', [f'/d{pid}'])
    clock = Clock()
    w = proc_watch.ProcWatch(own_app_id='ludo', clock=clock, self_pid=1)
    up = w.poll()
    check('idle: nothing up', up, {'retroarch': False, 'eden': False, 'cemu': False, 'xemu': False,
                                'rpcs3': False, 'ryujinx': False, 'xenia': False,
                                'pcsx2': False, 'vita3k': False})
    check('idle: every poll is a full scan', (w.poll(), w.full_scans)[1], 2)
    check('idle interval is slower', w.next_interval(False), proc_watch.IDLE_INTERVAL)

    fp.add(200, 'flatpak', ['flatpak', 'run', 'org.libretro.RetroArch', '-L', 'x.so'])
    fp.add(201, 'retroarch', RA_ARGV)
    clock.t += 1
    check('launch seen', w.poll()['retroarch'], True)
    scans = w.full_scans
    for _ in range(5):
        clock.t += 1
        w.poll()
    check('running: known PIDs only, no full scans', w.full_scans, scans)
    check('running interval is 1s', w.next_interval(True), proc_watch.ACTIVE_INTERVAL)
    clock.t += proc_watch.RUNNING_RESCAN
    fp.add(300, 'eden', ['eden'])
    up = w.poll()
    check('a periodic full scan still notices a second emulator', up['eden'], True)
    check('...and that was a full scan', w.full_scans, scans + 1)

    # The wrapper exits but RetroArch itself carries on: not a close.
    fp.kill(200)
    clock.t += 1
    check('wrapper gone, emulator still up', w.poll()['retroarch'], True)

    # RetroArch quits: reported on the very next tick, not after a rescan wait.
    fp.kill(201)
    clock.t += 1
    scans = w.full_scans
    up = w.poll()
    check('close seen on the next tick', up['retroarch'], False)
    check('close confirmed by a full scan first', w.full_scans, scans + 1)
    check('eden unaffected', up['eden'], True)

    # A PID recycled by something else is not the emulator coming back.
    fp.kill(300)
    fp.add(300, 'bash', ['bash'], start=555)
    clock.t += 1
    check('recycled PID is not eden', w.poll()['eden'], False)

    # A zombie left by an unreaped child closes the session too.
    fp.add(400, 'cemu', ['cemu'])
    clock.t += 1
    check('cemu up', w.poll()['cemu'], True)
    fp.add(400, 'cemu', ['cemu'], state='Z')
    clock.t += 1
    check('cemu turned zombie = closed', w.poll()['cemu'], False)


def test_steam_game():
    fp = FakeProc()
    game = ['/home/u/.local/share/Steam/ubuntu12_32/reaper', 'SteamLaunch', 'AppId=620', '--', 'x']
    fp.add(400, 'reaper', ['reaper', 'something', 'else'])
    fp.add(401, 'python3', game)
    check('no Steam game', proc_watch.steam_game_running(), False)
    fp.add(402, 'reaper', game, state='Z')
    check('one that has ended', proc_watch.steam_game_running(), False)
    fp.add(403, 'reaper', game)
    check('a Steam game', proc_watch.steam_game_running(), True)
    fp.kill(403)
    # Ludo as a Steam shortcut: the reaper is above this very process.
    fp.add(1, 'reaper', game)
    fp.add(os.getpid(), 'python3')
    check('Ludo itself started from Steam', proc_watch.steam_game_running(), False)


def test_expect_launch():
    fp = FakeProc()
    clock = Clock()
    w = proc_watch.ProcWatch(own_app_id='ludo', clock=clock, self_pid=1)
    proc_watch._expect_until = 0.0
    check('not expecting by default', w.next_interval(False), proc_watch.IDLE_INTERVAL)
    proc_watch.expect_launch()
    check('a launch on its way speeds the tick up', w.next_interval(False),
          proc_watch.ACTIVE_INTERVAL)
    proc_watch._expect_until = time.monotonic() - 1
    check('and stops expecting after the window', w.next_interval(False),
          proc_watch.IDLE_INTERVAL)

    fp.add(500, 'flatpak', ['flatpak', 'run', 'org.libretro.RetroArch', '-L', 'x.so'])
    w.poll()       # last full scan is now; the hint must be adopted without one
    proc_watch.expect_launch(500)
    scans = w.full_scans
    clock.t += 1
    check('a PID Ludo spawned is tracked at once', w.poll()['retroarch'], True)
    check('...without a full scan', w.full_scans, scans)


class ScriptedWatch:
    """Stands in for ProcWatch: replays a list of (retroarch, eden, cemu, xemu,
    rpcs3, ryujinx, xenia, pcsx2, vita3k)."""

    def __init__(self, steps, done):
        self.steps, self.done, self.i = steps, done, 0

    def poll(self):
        step = self.steps[min(self.i, len(self.steps) - 1)]
        self.i += 1
        if self.i >= len(self.steps) + 2:
            self.done.set()
        return dict(zip(proc_watch.KINDS, step))

    def next_interval(self, running):
        return 0.001


def test_monitor_loop():
    """Close events, game events and the network query, end to end."""
    from romm_sync_engine import sync_core
    idle = (0,) * 9
    # Each emulator alone for one tick, the first for two, then idle.
    one = [tuple(int(i == k) for i in range(len(idle))) for k in range(len(idle))]
    steps = [idle, one[0]]
    for up in one:
        steps += [up, idle]
    steps += [idle]
    done = threading.Event()
    m = AutoSyncManager.__new__(AutoSyncManager)
    m.should_stop = done
    m._proc_watch = ScriptedWatch([tuple(map(bool, s)) for s in steps], done)
    m.game_running = False
    m._monitor_beat = 0.0
    logs, syncs, observed, net = [], [], [], []
    m.log = logs.append
    m.trigger_session_save_sync = lambda why, after=None: syncs.append(why)
    m._run_deferred_content_syncs = lambda: None

    class D:
        def clear(self):
            pass
    m.upload_debounce = D()

    class RA:
        def restore_overlaid_settings(self):
            pass

        def find_retroarch_config_dir(self):
            return None
    m.retroarch = RA()
    m.get_retroarch_current_game = lambda: None

    class PS:
        def observe(self, running):
            observed.append(running)
    m.play_sessions = PS()

    def network():
        net.append(1)
        return (False, None)
    m.is_retroarch_network_active = network
    published = []
    real_publish = sync_core._events.publish
    sync_core._events.publish = published.append
    m._start_sync_thread = lambda fn, name: threading.Thread(target=fn, daemon=True).start()
    try:
        m.start_retroarch_monitoring()
        done.wait(5)
        time.sleep(0.05)
    finally:
        sync_core._events.publish = real_publish
    check('close syncs fire for each emulator', syncs,
          ['RetroArch closed', 'Eden closed', 'Cemu closed', 'xemu closed',
           'RPCS3 closed', 'Ryujinx closed', 'Xenia closed', 'PCSX2 closed',
           'Vita3K closed'])
    check('network asked only while RetroArch runs', len(net), 2)
    check('game event on each change only', len(published), 18)
    check('play sessions see every tick', observed[:len(steps)],
          [any(s) for s in steps])


def main():
    real = proc_watch._PROC
    try:
        test_matching()
        test_same_rules_as_old_check()
        test_cmdline_read_once()
        test_poll_cheap_while_running()
        test_steam_game()
        test_expect_launch()
        test_monitor_loop()
    finally:
        proc_watch._PROC = real
    if FAILURES:
        print(f"\nFAILED: {', '.join(FAILURES)}")
        sys.exit(1)
    print("\nall passed")


if __name__ == '__main__':
    main()
