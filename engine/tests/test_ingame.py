"""The in-game menu's RetroArch control, against a stand-in that behaves like
RetroArch does: SAVE_STATE writes to the current slot and never answers."""
import os
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from romm_sync_engine import ingame  # noqa: E402


class FakeRetroArch:
    def __init__(self, folder, stem, slot=0, name=None):
        self.folder, self.stem, self.slot = Path(folder), stem, slot
        self.name = name or stem
        self.paused, self.log, self.saves, self.quits = False, [], True, 0
        self.resets, self.confirms = 0, False
        self.position, self.content = 'start', {}
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(('127.0.0.1', 0))
        self.port = self.sock.getsockname()[1]
        self.up = True
        threading.Thread(target=self.run, daemon=True).start()

    def path(self, n):
        return self.folder / f"{self.stem}.state{n or ''}"

    def run(self):
        while True:
            data, addr = self.sock.recvfrom(4096)
            c = data.decode()
            if not self.up:
                continue
            self.log.append(c)
            if c == 'GET_STATUS':
                st = 'PAUSED' if self.paused else 'PLAYING'
                self.sock.sendto(f'GET_STATUS {st} snes,{self.name},crc32=1a2b\n'.encode(), addr)
            elif c == 'VERSION':
                self.sock.sendto(b'1.22.2\n', addr)
            elif c == 'PAUSE_TOGGLE':
                self.paused = not self.paused
            elif c == 'SAVE_STATE' and self.saves:
                f = self.path(self.slot)
                with open(f, 'w') as h:      # truncates first, finishes later
                    h.flush()
                    time.sleep(0.05)
                    h.write(self.position)
                Path(str(f) + '.png').write_bytes(b'pic ' + self.position.encode())
            elif c.startswith('LOAD_STATE_SLOT'):
                f = self.path(int(c.split()[1]))
                self.position = f.read_text() if f.exists() else 'MISSING'
                self.sock.sendto(c.encode(), addr)
            elif c == 'RESET':
                self.resets += 1
                if self.resets >= (2 if self.confirms else 1):
                    self.position = 'start'
            elif c == 'QUIT':
                self.quits += 1
                if self.quits >= 2:
                    self.sock.close()       # its port is free again
                    return


def setup(slot=0, **kw):
    tmp = Path(tempfile.mkdtemp())
    states = tmp / 'states' / 'snes'
    states.mkdir(parents=True)
    ra = FakeRetroArch(states, 'Game v1.0, (USA)', slot, kw.pop('name', None))
    s = ingame.InGame(ra.port, tmp / 'snes' / 'Game v1.0, (USA).sfc', states,
                      'snes9x', tmp / 'log.json')
    return ra, s, states


def names(d):
    return sorted(p.name for p in d.iterdir())


def test_save_never_touches_an_existing_state():
    ra, s, d = setup(slot=0)
    ra.path(0).write_text('mine')
    Path(str(ra.path(0)) + '.png').write_bytes(b'my picture')
    ra.path(3).write_text('mine too')
    (d / 'Other.state').write_text('another game')
    before = ra.path(0).stat().st_mtime_ns
    ra.position = 'level 2'
    made = s.save()
    assert made == ra.path(4) and made.read_text() == 'level 2'
    assert Path(str(made) + '.png').read_bytes() == b'pic level 2'
    assert ra.path(0).read_text() == 'mine'
    assert ra.path(0).stat().st_mtime_ns == before
    assert Path(str(ra.path(0)) + '.png').read_bytes() == b'my picture'
    assert ra.path(3).read_text() == 'mine too'
    assert not (d / ingame.ASIDE).exists()
    assert (d / 'Other.state').read_text() == 'another game'


def test_failed_save_puts_everything_back():
    ra, s, d = setup()
    ra.path(0).write_text('mine')
    before, ra.saves = names(d), False
    old, ingame.SAVE_TIMEOUT = ingame.SAVE_TIMEOUT, 0.3
    try:
        assert s.save() is None
    finally:
        ingame.SAVE_TIMEOUT = old
    assert names(d) == before and ra.path(0).read_text() == 'mine'


def test_put_back_after_a_crash_keeps_both():
    ra, s, d = setup()
    aside = d / ingame.ASIDE
    aside.mkdir()
    (aside / ra.path(0).name).write_text('mine')
    (aside / (ra.path(0).name + '.png')).write_bytes(b'my picture')
    (aside / ra.path(2).name).write_text('two')
    ra.path(0).write_text('the new one')
    (aside / 'new').write_text('unfiled')
    s.put_back()
    found = {p.read_text() for p in d.glob('*.state*') if p.suffix != '.png'}
    assert found == {'mine', 'two', 'the new one', 'unfiled'}
    assert ra.path(0).read_text() == 'the new one'
    assert not aside.exists()


def test_only_the_menus_own_saves_are_recycled():
    ra, s, d = setup()
    ra.path(0).write_text('mine')
    for i in range(ingame.KEEP_SAVES + 3):
        ra.position = f'p{i}'
        assert s.save()
    held = {p.read_text() for p in d.glob('*.state*') if p.suffix != '.png'}
    assert held == {'mine'} | {f'p{i}' for i in range(3, ingame.KEEP_SAVES + 3)}
    # One the player wrote over with RetroArch's own key is the player's again.
    s.states()
    oldest = min((x for x in s.states() if x['here']), key=lambda x: x['time'])
    Path(oldest['path']).write_text('saved by hand')
    ra.position = 'last'
    s.save()
    assert Path(oldest['path']).read_text() == 'saved by hand'


def test_load_keeps_the_position_and_can_go_back():
    ra, s, d = setup()
    ra.path(1).write_text('old place')
    ra.position = 'here'
    assert s.load(1) and ra.position == 'old place'
    kept = [x for x in s.states() if x['before_loading']]
    assert len(kept) == 1 and Path(kept[0]['path']).read_text() == 'here'
    # Not the newest file: resuming means the state that was loaded.
    newest = max((p for p in d.glob('*.state*') if p.suffix != '.png'),
                 key=lambda p: p.stat().st_mtime)
    assert newest == ra.path(1)
    # Back to it: the position left now becomes the kept one.
    ra.position = 'old place, further'
    assert s.load(kept[0]['slot']) and ra.position == 'here'
    kept = [x for x in s.states() if x['before_loading']]
    assert [Path(x['path']).read_text() for x in kept] == ['old place, further']
    assert len(names(d)) == 3   # state, kept state, its picture


def test_nothing_loads_when_the_position_cannot_be_kept():
    ra, s, d = setup()
    ra.path(1).write_text('old place')
    ra.position, ra.saves = 'here', False
    old, ingame.SAVE_TIMEOUT = ingame.SAVE_TIMEOUT, 0.3
    try:
        assert s.load(1) is False and ra.position == 'here'
        assert s.load(7) is False
    finally:
        ingame.SAVE_TIMEOUT = old


def test_pause_asks_before_toggling():
    ra, s, _ = setup()
    ra.paused = True
    assert s.pause() and ra.paused and 'PAUSE_TOGGLE' not in ra.log
    assert s.resume() and not ra.paused
    assert s.resume() and not ra.paused


def test_only_our_own_pause_is_undone_behind_the_menu():
    ra, s, _ = setup()
    ra.paused = True                # for want of the focus: it stays so
    assert s.pause() and s.resume(covered=True)
    assert 'PAUSE_TOGGLE' not in ra.log
    ra.paused = False
    assert s.pause() and ra.paused
    assert s.resume(covered=True) and not ra.paused
    assert ra.log.count('PAUSE_TOGGLE') == 2
    s.resume(covered=True)
    assert ra.log.count('PAUSE_TOGGLE') == 2


def test_the_focus_and_our_toggle_at_once_leave_no_game_paused():
    """RetroArch un-pauses when it gets the focus, and until then ignores being
    told to. Both in the same moment made it un-pause and pause again."""
    for late in range(6):               # the focus comes with this toggle
        ra, s, _ = setup()
        ra.paused, toggles, send = True, [], s._send

        def deliver(command):
            if command != 'PAUSE_TOGGLE':
                return send(command)
            toggles.append(command)
            if len(toggles) == late + 1:
                ra.paused = False       # the focus, just before it
            if len(toggles) > late:
                send(command)
        s._send = deliver
        assert s.resume() and not ra.paused, late
    # The focus alone is enough: nothing is toggled then.
    ra, s, _ = setup()
    ra.paused = True
    threading.Timer(0.12, lambda: setattr(ra, 'paused', False)).start()
    assert s.resume() and not ra.paused and 'PAUSE_TOGGLE' not in ra.log


def test_a_paused_game_goes_on_when_ludo_is_gone():
    ra, s, _ = setup()
    s.keeper = True
    assert s.pause() and ra.paused
    s._kept.stdin.close()           # what the end of Ludo's process does
    s._kept.wait(5)
    assert not ra.paused
    s._kept = None
    assert s.pause() and s.resume() and not ra.paused
    assert s._kept is None
    ra.log.clear()
    time.sleep(0.3)
    assert not ra.log               # let go, it has nothing to say


def test_helpers_get_a_real_python_inside_deckys_bundle():
    from romm_sync_engine import shell
    assert shell.python() == (sys.executable, None)
    was = dict(os.environ)
    sys._MEIPASS = '/tmp/_MEI1'
    os.environ['LD_LIBRARY_PATH'] = '/tmp/_MEI1'
    try:
        exe, env = shell.python()
        assert exe == '/usr/bin/python3' and 'LD_LIBRARY_PATH' not in env and env['PATH']
    finally:
        del sys._MEIPASS
        os.environ.clear(), os.environ.update(was)


def comes_to(pid, stopped, within=3.0):
    """A signal is taken a moment after it was sent."""
    end = time.monotonic() + within
    while True:
        now = Path(f'/proc/{pid}/stat').read_text().split()[2] == 'T'
        if now == stopped or time.monotonic() > end:
            return now == stopped
        time.sleep(0.01)


def test_a_core_that_renames_retroarch_is_still_it():
    import subprocess
    from romm_sync_engine import sync_core
    _, s, _ = setup()
    game = subprocess.Popen(['/x/bin/retroarch', '-c', 'import time; time.sleep(30)', '--appendconfig',
                             '/x/romm-sync-launch.cfg', str(s.content)], executable=sys.executable)
    try:
        end = time.monotonic() + 3
        while s._find_pid() is None and time.monotonic() < end:
            time.sleep(0.02)
        assert s._find_pid() == game.pid
        ra = sync_core.RetroArchInterface.__new__(sync_core.RetroArchInterface)
        assert ra.emulator_process_running()
    finally:
        game.kill()
        game.wait()


def test_a_frozen_game_is_let_go():
    import subprocess
    _, s, _ = setup()
    game = subprocess.Popen(['sleep', '30'])
    stopped = lambda want: comes_to(game.pid, want)
    s._find_pid = lambda: game.pid
    old = ingame._GUARD
    try:
        assert s.freeze() and stopped(True)
        s.thaw()
        assert stopped(False)
        assert s.freeze() and stopped(True)
        s._guard.stdin.close()             # as when Ludo dies
        assert stopped(False)
        s._guard = None
        ingame._GUARD = old.replace('[], 3)', '[], 0.2)')
        assert s.freeze()
        assert stopped(False), 'nobody ever let go'
        s.thaw()
    finally:
        ingame._GUARD = old
        game.kill()


def test_the_game_stops_as_soon_as_its_picture_is_there():
    import subprocess
    _, s, _ = setup()
    s.screenshot_dir = s.states_dir / 'shots'
    game = subprocess.Popen(['sleep', '30'])
    s._find_pid = lambda: game.pid
    s._shape = 1.5
    send, at_shot = s._send, []

    def shoot(command):
        send(command)
        if command == 'SCREENSHOT':
            # Everything slow is done, and the game still runs to take it.
            at_shot.append((s._guard is not None, comes_to(game.pid, False, 0)))
            (s.screenshot_dir / f'{s.stem}-1.png').write_bytes(b'picture')
    s._send = shoot
    kept = ingame.shutil.which
    ingame.shutil.which = lambda n: None
    try:
        assert s.screenshot() == b'picture' and at_shot == [(True, True)]
        guard = s._guard
        assert comes_to(game.pid, True) and s.freeze() and s._guard is guard
        s.thaw()
        assert comes_to(game.pid, False)
        # No picture came: it is left running, and nobody holds it.
        s._send = lambda c: None
        assert s.screenshot(timeout=0.1) is None and comes_to(game.pid, False)
        guard = s._guard
        s.thaw()
        assert guard.poll() is not None and comes_to(game.pid, False)
    finally:
        ingame.shutil.which = kept
        s.thaw()
        game.kill()
        game.wait()


def test_gaming_modes_picture_shows_where_the_game_is():
    """RetroArch's own is the game alone, and it may not fill the screen."""
    import subprocess
    from romm_sync_engine import ingame_standalone
    ra, s, _ = setup()
    s.screenshot_dir = s.states_dir / 'shots'
    game = subprocess.Popen(['sleep', '30'])
    stopped = lambda want: comes_to(game.pid, want)
    s._find_pid = lambda: game.pid
    seen, answer = [], [b'whole screen']
    kept = ingame.shutil.which, ingame_standalone.gamescope_picture

    def picture(pids, timeout):
        seen.append((pids, stopped(True)))
        return answer[0]
    ingame.shutil.which = lambda n: '/bin/gamescopectl' if n == 'gamescopectl' else None
    ingame_standalone.gamescope_picture = picture
    try:
        assert s.screenshot() == b'whole screen'
        assert s.game_size is None                  # it isn't the game alone
        assert seen == [([game.pid], True)], seen    # the moment the game goes on from
        assert s.freeze() and stopped(True) and 'SCREENSHOT' not in ra.log
        answer[0] = None                            # none to be had: ask RetroArch
        assert s.screenshot(timeout=0.2) is None
        assert stopped(False) and 'SCREENSHOT' in ra.log
    finally:
        ingame.shutil.which, ingame_standalone.gamescope_picture = kept
        s.thaw()
        game.kill()
        game.wait()


def test_the_games_shape_comes_from_its_own_picture():
    import struct
    _, s, _ = setup()
    s.screenshot_dir = s.states_dir / 'shots'
    send = s._send

    def shoot(command):
        send(command)
        if command == 'SCREENSHOT':
            (s.screenshot_dir / f'{s.stem}-1.png').write_bytes(
                b'\x89PNG\r\n\x1a\n\0\0\0\rIHDR' + struct.pack('>II', 1440, 1080) + b'rest')
    s._send = shoot
    s._guard, s._stopped = object(), True   # frozen: it would never answer
    assert s.game_shape(timeout=0.1) is None
    s._guard, s._stopped = None, False
    assert s.game_shape() == 4 / 3
    assert not list(s.screenshot_dir.iterdir())
    assert s.screenshot() and s.game_size == (1440, 1080)
    s._send = None                      # and isn't asked for again
    assert s.game_shape() == 4 / 3


def test_restart_gets_past_the_confirmation():
    ra, s, _ = setup()
    ra.confirms, ra.position = True, 'level 3'
    assert s.restart()
    time.sleep(0.1)
    assert ra.position == 'start'


def test_another_game_is_left_alone():
    ra, s, _ = setup(name='Something Else')
    assert s.status() == '' and not s.pause() and not s.restart()
    assert not ra.paused


def test_other_core_is_marked():
    ra, s, _ = setup()
    s.save()
    s.core = 'bsnes'
    assert s.states()[0]['other_core']


def test_a_state0_is_not_the_first_slot():
    """RetroArch never reads one, and loads the bare .state instead."""
    ra, s, _ = setup()
    made = s.save()
    stray = made.with_name(s.stem + '.state0')
    stray.write_bytes(b'somebody else')
    assert [x['path'] for x in s.states()] == [str(made)]
    s.save()
    assert stray.read_bytes() == b'somebody else'


def test_a_busy_one_is_not_closed():
    ra, s, _ = setup()
    ra.up = False                   # there, but answering nothing
    assert not s.quit(timeout=1.0)
    ra.up = True


def test_quit_and_discs():
    ra, s, _ = setup()
    assert s.quit() and ra.quits >= 2
    assert s.wait_gone(1)
    tmp = Path(tempfile.mkdtemp())
    (tmp / 'a.m3u').write_text('#EXTM3U\nA (Disc 1).chd\nA (Disc 2).chd|x\n\n')
    assert ingame.playlist_discs(tmp / 'a.m3u') == ['A (Disc 1)', 'A (Disc 2)']
    assert ingame.playlist_discs(tmp / 'a.chd') == []
    ra, s, _ = setup()
    s.discs = ['1', '2', '3']
    assert s.change_disc(2) and s.disc == 2
    assert [c for c in ra.log if c.startswith('DISK')] == [
        'DISK_EJECT_TOGGLE', 'DISK_NEXT', 'DISK_NEXT', 'DISK_EJECT_TOGGLE']
    assert not s.change_disc(3)


if __name__ == '__main__':
    for name, fn in list(globals().items()):
        if name.startswith('test_'):
            fn()
            print('ok', name)
