"""Pause, save, load, restart and quit the RetroArch game that is running.

What the in-game menu does, over RetroArch's network commands. Three facts
about those commands shape this module:

  * SAVE_STATE has no answer and writes to whatever slot RetroArch is on, which
    nothing can ask for. So the game's own states are moved out of the way
    first, the new file is awaited, and it is then given a number nothing else
    uses. A menu save can't overwrite a state, whatever the slot was.
  * A save is finished when RetroArch closes the file, never earlier. Nothing
    is reported as saved, and nothing can be uploaded, before that.
  * PAUSE_TOGGLE is only a toggle: ask GET_STATUS before and after.
"""
import ctypes
import json
import logging
import os
import re
import shutil
import socket
import subprocess
import struct
import threading
import time
from pathlib import Path

from . import shell

# Menu saves kept on this device per game; past it the oldest one's number is
# used again. States made with RetroArch's own keys are never counted or reused.
KEEP_SAVES = 10
SAVE_TIMEOUT = 20.0
ASIDE = '.ludo-aside'
# Slot 0 is the bare name: RetroArch never reads a ".state0".
_STATE_TAIL = re.compile(r'^\.state([1-9]\d*)?$', re.IGNORECASE)

IN_CLOSE_WRITE = 0x08


class _Closed:
    """Files closed after writing in some folders (inotify)."""

    def __init__(self, dirs):
        self._libc = ctypes.CDLL(None, use_errno=True)
        self._fd = self._libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
        if self._fd < 0:
            raise OSError('inotify is not available')
        self._dirs = {}
        self._seen = []     # closed files not yet asked about, oldest first
        for d in dirs:
            self.add(d)

    def add(self, folder):
        wd = self._libc.inotify_add_watch(
            self._fd, os.fsencode(str(folder)), IN_CLOSE_WRITE)
        if wd >= 0:
            self._dirs[wd] = Path(folder)

    def wait(self, wanted, timeout):
        """The first closed file `wanted(path)` accepts, or None."""
        end = time.monotonic() + timeout
        while True:
            self._read()
            while self._seen:
                path = self._seen.pop(0)
                if wanted(path):
                    return path
            if time.monotonic() >= end:
                return None
            time.sleep(0.002)

    def _read(self):
        try:
            buf = os.read(self._fd, 65536)
        except BlockingIOError:
            return
        i = 0
        while i < len(buf):
            wd, mask, _cookie, n = struct.unpack_from('iIII', buf, i)
            name = os.fsdecode(buf[i + 16:i + 16 + n].rstrip(b'\0'))
            i += 16 + n
            if mask & IN_CLOSE_WRITE and wd in self._dirs:
                self._seen.append(self._dirs[wd] / name)

    def close(self):
        try:
            os.close(self._fd)
        except OSError:
            pass


# Stops the game when told to, and lets it go by itself after 3 s, or when Ludo
# is gone. Told nothing, it does nothing.
_GUARD = '''
import os, select, signal, sys
pid = int(sys.argv[1])
if not os.read(0, 1):
    sys.exit()
try:
    os.kill(pid, signal.SIGSTOP)
    os.write(1, b"1")
    select.select([0], [], [], 3)
finally:
    os.kill(pid, signal.SIGCONT)
'''


# Waits next to a paused game. Its pipe closing without "release" means Ludo is
# gone, and nobody would ever un-pause it.
_KEEPER = '''
import os, socket, sys, time
if b"release" not in os.read(0, 64):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(1)
    to = ("127.0.0.1", int(sys.argv[1]))
    for _ in range(5):
        try:
            s.sendto(b"GET_STATUS", to)
            if b" PAUSED " not in s.recv(4096):
                break
            s.sendto(b"PAUSE_TOGGLE", to)
        except OSError:
            break
        time.sleep(0.2)
'''


class StateNotes:
    """What the menu remembers of the states it made, in `log_file`: which are
    its own, and may make room for a new one. `core` is what made them."""

    log_file = None
    core = ''

    def _records(self):
        try:
            data = json.loads(self.log_file.read_text(encoding='utf-8'))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError, AttributeError):
            return {}

    def _record(self, path, **info):
        if not self.log_file:
            return
        data = {k: v for k, v in self._records().items() if os.path.exists(k)}
        st = path.stat()
        data[str(path)] = {'size': st.st_size, 'mtime': st.st_mtime,
                           'core': self.core, **info}
        self.log_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.log_file.with_suffix('.tmp')
        tmp.write_text(json.dumps(data), encoding='utf-8')
        os.replace(tmp, self.log_file)

    def _made_here(self, path, records):
        """The menu's note on this state, if it's still the file it wrote."""
        note = records.get(str(path))
        try:
            st = path.stat()
        except OSError:
            return None
        if note and (note.get('size'), note.get('mtime')) == (st.st_size, st.st_mtime):
            return note
        return None

    def _number_for(self, kind):
        """Where the new save goes: a new number, or its own old one."""
        records = self._records()
        mine = []
        for n in self._used_numbers():
            note = self._made_here(self._file(n), records)
            if note:
                mine.append((note.get('time') or 0, n, note.get('kind')))
        same = sorted(m for m in mine if (m[2] == 'before') == (kind == 'before'))
        if len(same) >= (1 if kind == 'before' else KEEP_SAVES):
            return same[0][1]
        return self._free_number(kind)

    def read_picture(self, path):
        return Path(path).read_bytes()


class InGame(StateNotes):
    """The running RetroArch game, as the menu sees it.

    `content` is the file it was started with and `states_dir` the folder its
    states are in. `log_file` remembers which states the menu made.
    """

    can_restart = synced = True
    # Set by a shell without a helper of its own that un-pauses the game when
    # Ludo is gone (the desktop's pad-grab.py does).
    keeper = False

    def __init__(self, port, content, states_dir, core='', log_file=None,
                 screenshot_dir=None, quit_twice=True, host='127.0.0.1', can_save=True):
        self.host, self.port = host, port
        self.content = Path(content)
        self.stem = self.content.stem
        self.states_dir = Path(states_dir)
        self.core = core or ''
        self.log_file = Path(log_file) if log_file else None
        self.screenshot_dir = Path(screenshot_dir) if screenshot_dir else None
        self.quit_twice = quit_twice
        self.can_save = can_save
        self._guard = None
        self._stopped = False       # by the guard, which may only be waiting
        self._kept = None
        self._closing = None        # its pid, once told to quit
        self._toggled = False       # paused by us, not for want of the focus
        self._shape = self._size = None
        self.shaders = None         # shaders.Shaders, where RetroArch has any
        self.shader_kind = None     # which of its kinds the video driver takes
        self._shader = self._shader_on = None   # the one in use, and on now
        # Of a picture with only the game in it: its size on the screen.
        self.game_size = None
        self.discs = playlist_discs(self.content)
        self.disc = 0
        self._lock = threading.RLock()

    # ── Commands ────────────────────────────────────────────────────────────

    def _send(self, command):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.sendto(command.encode(), (self.host, self.port))

    def _ask(self, command, timeout=0.6):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(timeout)
            try:
                # Connected, so a RetroArch that is gone is refused at once.
                s.connect((self.host, self.port))
                s.send(command.encode())
                return s.recv(8192).decode('utf-8', 'replace').strip()
            except OSError:
                return ''

    def status(self):
        """'PLAYING', 'PAUSED', or '' when this game isn't what is running."""
        answer = self._ask('GET_STATUS') or self._ask('GET_STATUS', 1.0)
        parts = answer.split(' ', 2)
        if len(parts) < 3 or parts[1] not in ('PLAYING', 'PAUSED'):
            return ''
        # "<system>,<name>,crc32=..." — the name can hold commas itself.
        name = parts[2].partition(',')[2]
        name = re.sub(r',crc32=[0-9a-f]*$', '', name, flags=re.IGNORECASE)
        if name and Path(name).name not in (self.stem, self.content.name) \
                and Path(name).stem != self.stem:
            return ''
        return parts[1]

    def answers(self):
        return bool(self._ask('VERSION', 0.4) or self._ask('VERSION', 0.8))

    def _set_paused(self, paused):
        want = 'PAUSED' if paused else 'PLAYING'
        now = ''
        for _ in range(4):
            now = self.status()
            if now in ('', want):
                break
            self._toggle()
        return now == want

    def _toggle(self):
        self._send('PAUSE_TOGGLE')
        self._toggled = not self._toggled
        time.sleep(0.08)

    def freeze(self):
        """Stop RetroArch's process where it is, until thaw(). For the moment
        the menu takes to cover the game: paused, RetroArch draws an icon."""
        if self._guard and self._stopped and self._guard.poll() is None:
            return True
        if not self._ready_to_freeze():
            return False
        try:
            self._guard.stdin.write(b'g')
            self._guard.stdin.flush()
            self._stopped = self._guard.stdout.read(1) == b'1'
        except OSError:
            self._stopped = False
        return self._stopped

    def _ready_to_freeze(self):
        """Everything slow about freeze(): the game runs on meanwhile."""
        if self._guard and not self._stopped and self._guard.poll() is None:
            return True
        self.thaw()
        pid = self._find_pid()
        if not pid:
            return False
        try:
            exe, env = shell.python()
            self._guard = subprocess.Popen(
                [exe, '-I', '-S', '-c', _GUARD, str(pid)], env=env,
                stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        except OSError:
            return False
        return True

    def thaw(self):
        guard, self._guard, self._stopped = self._guard, None, False
        if guard:
            guard.stdin.close()
            guard.wait(2)
            guard.stdout.close()

    def _find_pid(self):
        try:
            import psutil
            for p in psutil.process_iter(['name', 'cmdline', 'uids']):
                cmd = p.info['cmdline'] or []
                # A core can rename the process (PPSSPP does): the program's own
                # name still says what it is.
                if (p.info['name'] == 'retroarch' or cmd and Path(cmd[0]).name == 'retroarch') \
                        and p.info['uids'] and p.info['uids'].real == os.getuid() \
                        and str(self.content) in cmd:
                    return p.pid
        except Exception:
            pass
        return None

    def pause(self):
        with self._lock:
            self.thaw()
            if self.keeper and not self._kept:
                try:
                    exe, env = shell.python()
                    self._kept = subprocess.Popen(
                        [exe, '-I', '-S', '-c', _KEEPER, str(self.port)], env=env,
                        stdin=subprocess.PIPE)
                except OSError as e:
                    logging.warning(f"[ingame] nobody watches the paused game: {e}")
            return self._set_paused(True)

    def resume(self, covered=False):
        """With "Pause when not in focus", RetroArch's default, it stays paused
        while `covered` whatever it is told: only our own pause is undone then,
        and the rest comes with the focus."""
        with self._lock:
            self._let_keeper_go()
            if covered:
                if self._toggled:
                    self._toggle()
                return bool(self.status())
            ok = self._run_on()
            self._toggled = False
            return ok

    def _run_on(self, timeout=4.0):
        """See to it that the game runs. RetroArch un-pauses by itself when it
        gets the focus, and a toggle of ours in that same moment would pause it
        again: it is given time for its own first, after each of ours too, and
        believed only when it is seen running twice."""
        end = time.monotonic() + timeout
        while True:
            patience, now = time.monotonic() + 0.25, self.status()
            while now == 'PAUSED' and time.monotonic() < patience:
                time.sleep(0.02)
                now = self.status()
            if now == 'PLAYING':
                time.sleep(0.1)
                now = self.status()
                if now == 'PLAYING':
                    return True
            if now == '' or time.monotonic() > end:
                logging.warning(f"[ingame] the game didn't go on: {now or 'no answer'}")
                return False
            if now == 'PAUSED':
                self._toggle()

    def _let_keeper_go(self):
        kept, self._kept = self._kept, None
        if kept:
            try:
                kept.stdin.write(b'release')
                kept.stdin.close()
                kept.wait(2)
            except (OSError, subprocess.SubprocessError):
                pass

    def screenshot(self, timeout=1.2):
        """The game's picture as PNG bytes, or None. Leaves no file behind.

        RetroArch's own has only the game in it, not where on the screen that
        was. Gaming Mode's has the whole picture, bars and bezel included; the
        game may fill a smaller part of the screen there than it could.
        """
        from .ingame_standalone import gamescope_picture
        self.game_size = None
        pid = self._find_pid() if shutil.which('gamescopectl') else None
        if pid and self.freeze():
            raw = gamescope_picture([pid], timeout)
            if raw:
                return raw
            self.thaw()     # stopped, it takes none either
        # The game goes on while RetroArch writes the picture; every moment more
        # and what is seen in the menu is further from where it goes on.
        self._ready_to_freeze()
        raw = self._own_picture(timeout, then=self.freeze)
        self.game_size = self._size if raw else None
        return raw

    def game_shape(self, timeout=2.0):
        """Width by height of the game as it is shown, or None. A state's own
        picture is the console's bare pixels, which are rarely square."""
        end = time.monotonic() + timeout
        while self._shape is None and self._stopped:      # takes none until paused
            if time.monotonic() > end:
                return None
            time.sleep(0.05)
        if self._shape is None:
            self._own_picture()
        return self._shape

    # ── Shaders ─────────────────────────────────────────────────────────────

    def shader_in_use(self, path):
        """Told what it was started with; '' for none."""
        if self._shader is None:
            self._shader = self._shader_on = path

    def show_shader(self, path, timeout=12.0):
        """Put it on behind the menu: (PNG bytes, (width, height)) of the game
        with it, or None. RetroArch answers to nothing while it builds one,
        which a big one takes seconds for, and takes the picture after."""
        end = time.monotonic() + 2
        while self._stopped and time.monotonic() < end:     # until it is paused
            time.sleep(0.05)
        with self._lock:
            self._send(f'SET_SHADER {path}')
            self._shader_on = path
            was, size = self._shape, self._size
            try:
                raw = self._own_picture(timeout)
                return (raw, self._size) if raw else None
            finally:
                self._shape, self._size = was or self._shape, size

    def use_shader(self, path):
        with self._lock:
            self._shader = path
            self.put_shader_back()

    def put_shader_back(self):
        """The one in use, after others were looked at."""
        with self._lock:
            if self._shader is not None and self._shader_on != self._shader:
                self._send(f'SET_SHADER {self._shader}')
                self._shader_on = self._shader

    def _own_picture(self, timeout=1.2, then=None):
        if not self.screenshot_dir:
            return None
        with self._lock:
            try:
                self.screenshot_dir.mkdir(parents=True, exist_ok=True)
                dirs = [self.screenshot_dir,
                        self.screenshot_dir / self.content.parent.name]
                watch = _Closed([d for d in dirs if d.is_dir()])
            except OSError:
                return None
            try:
                before = time.time() - 1

                def ours(p):
                    return (p.suffix.lower() == '.png' and p.is_file()
                            and p.name.startswith(self.stem + '-')
                            and p.stat().st_mtime >= before)
                self._send('SCREENSHOT')
                shot = watch.wait(ours, timeout)
                if shot and then:
                    then()
                if shot is None:
                    return None
                data = shot.read_bytes()
                shot.unlink()
                if data[12:16] == b'IHDR':
                    w, h = struct.unpack('>II', data[16:24])
                    self._size = (w, h)
                    self._shape = w / h if h else None
                return data
            except OSError as e:
                logging.debug(f"[ingame] no picture: {e}")
                return None
            finally:
                watch.close()

    # ── States ──────────────────────────────────────────────────────────────

    def _number(self, name):
        """The slot in a state's file name (0 for a bare .state), or None."""
        if not name.startswith(self.stem + '.state'):
            return None
        m = _STATE_TAIL.match(name[len(self.stem):])
        return None if not m else int(m.group(1) or 0)

    def _file(self, number):
        return self.states_dir / f"{self.stem}.state{number or ''}"

    def states(self):
        """This game's states, newest first."""
        with self._lock:
            self.put_back()
            records, out = self._records(), []
            try:
                files = list(self.states_dir.iterdir())
            except OSError:
                return []
            for f in files:
                n = self._number(f.name)
                if n is None or not f.is_file():
                    continue
                st = f.stat()
                if not st.st_size:
                    continue
                note = self._made_here(f, records) or {}
                shot = f.with_name(f.name + '.png')
                out.append({'slot': n, 'path': str(f), 'time': note.get('time') or st.st_mtime,
                            'picture': str(shot) if shot.is_file() else None,
                            'before_loading': note.get('kind') == 'before',
                            'here': bool(note),
                            'other_core': bool(note.get('core') and self.core
                                               and note['core'] != self.core)})
            return sorted(out, key=lambda s: s['time'], reverse=True)

    def put_back(self):
        """Return states a save moved aside. Also undoes one Ludo died in."""
        aside = self.states_dir / ASIDE
        if not aside.is_dir():
            return
        for f in sorted(f for f in aside.iterdir() if f.suffix != '.png'):
            home = self.states_dir / f.name
            if self._number(f.name) is None or home.exists():
                # The save itself, never filed, or one whose name was taken
                # while it was away: nothing is overwritten.
                home = self._file(self._free_number())
            shot = f.with_name(f.name + '.png')
            os.rename(f, home)
            if shot.exists():
                os.rename(shot, home.with_name(home.name + '.png'))
        for shot in aside.iterdir():
            home = self.states_dir / shot.name
            if not home.exists():
                os.rename(shot, home)
        try:
            aside.rmdir()
        except OSError:
            pass

    def _used_numbers(self):
        used = set()
        for d in (self.states_dir, self.states_dir / ASIDE):
            try:
                used |= {self._number(re.sub(r'\.png$', '', f.name)) for f in d.iterdir()}
            except OSError:
                pass
        return used - {None}

    def _free_number(self, kind='menu'):
        used = self._used_numbers()
        return max(used) + 1 if used else 0

    def save(self, kind='menu'):
        """Save a state under a number of its own. Its path, or None."""
        with self._lock:
            self.states_dir.mkdir(parents=True, exist_ok=True)
            self.put_back()
            number = self._number_for(kind)
            watch = _Closed([self.states_dir])
            aside = self.states_dir / ASIDE
            made = shot = None
            try:
                aside.mkdir(exist_ok=True)
                for f in list(self.states_dir.iterdir()):
                    if f.is_file() and self._number(
                            re.sub(r'\.png$', '', f.name)) is not None:
                        os.rename(f, aside / f.name)
                self._send('SAVE_STATE')
                made = watch.wait(lambda p: self._number(p.name) is not None,
                                  SAVE_TIMEOUT)
                if made is not None and not made.stat().st_size:
                    made.unlink()
                    made = None
                if made is not None:
                    want = made.name + '.png'
                    shot = watch.wait(lambda p: p.name == want, 2.0)
                    # Held outside the numbered names until the others are back.
                    parked = self.states_dir / ASIDE / 'new'
                    os.rename(made, parked)
                    if shot is not None:
                        os.rename(shot, aside / 'new.png')
                    made = parked
            finally:
                watch.close()
                new = aside / 'new'
                new_shot = aside / 'new.png'
                target = self._file(number)
                try:
                    if made is None:
                        # Too late to be the save we asked for: whatever is
                        # there now stays, under a number of its own.
                        self.put_back()
                    else:
                        for f in list(aside.iterdir()):
                            if f not in (new, new_shot):
                                os.rename(f, self.states_dir / f.name)
                        os.replace(new, target)
                        target_shot = target.with_name(target.name + '.png')
                        if new_shot.exists():
                            os.replace(new_shot, target_shot)
                        else:
                            target_shot.unlink(missing_ok=True)
                        self.put_back()
                except OSError as e:
                    logging.error(f"[ingame] could not file the save: {e}")
                    raise
            if made is None:
                return None
            now = time.time()
            if kind == 'before':
                # Never the newest: "continue where you left off" means the
                # state that was loaded, not the position it replaced.
                others = [f.stat().st_mtime for f in self.states_dir.iterdir()
                          if f != target and self._number(f.name) is not None]
                if others:
                    os.utime(target, (now, max(others) - 1))
            self._record(target, kind=kind, time=now)
            return target

    def load(self, slot):
        """Load a state, keeping where the player was as a state first.

        False when the state is gone or the position couldn't be kept: then
        nothing is loaded.
        """
        with self._lock:
            path = self._file(int(slot))
            # Held back: saving the position may take a number, never this one.
            if not path.is_file() or not self.status():
                return False
            keep = None
            note = self._made_here(path, self._records())
            if note and note.get('kind') == 'before':
                # Going back to the kept position, which the save below would
                # replace: load it from a copy under a number of its own.
                keep = self._file(self._free_number())
                shutil.copy2(path, keep)
                slot = self._number(keep.name)
            try:
                if self.save('before') is None:
                    return False
                self._ask(f'LOAD_STATE_SLOT {int(slot)}', 2.0)
                time.sleep(0.25)
                return bool(self.status())
            finally:
                if keep is not None:
                    keep.unlink(missing_ok=True)

    # ── The rest ────────────────────────────────────────────────────────────

    def restart(self):
        with self._lock:
            if not self.status():
                return False
            self._send('RESET')
            if self.quit_twice:  # "Confirm Quit/Close/Reset" asks for both
                time.sleep(0.15)
                self._send('RESET')
            time.sleep(0.1)
            return True

    def change_disc(self, index):
        with self._lock:
            index = int(index)
            if not 0 <= index < len(self.discs) or not self.status():
                return False
            if index == self.disc:
                return True
            step = 'DISK_NEXT' if index > self.disc else 'DISK_PREV'
            # Spaced out: presses sent together are lost.
            self._send('DISK_EJECT_TOGGLE')
            time.sleep(0.15)
            for _ in range(abs(index - self.disc)):
                self._send(step)
                time.sleep(0.15)
            self._send('DISK_EJECT_TOGGLE')
            time.sleep(0.15)
            self.disc = index
            return True

    def own_menu(self):
        """RetroArch's own menu, over the running game."""
        with self._lock:
            self._send('MENU_TOGGLE')
            return True

    def quit(self, timeout=10.0):
        """Close RetroArch the way its own Quit does, so it writes the save."""
        with self._lock:
            pid = self._find_pid()
            self._let_keeper_go()
            end = time.monotonic() + timeout
            while time.monotonic() < end:
                self._send('QUIT')
                if self.quit_twice:
                    time.sleep(0.15)
                    self._send('QUIT')
                pause = time.monotonic() + 1.2
                while time.monotonic() < pause:
                    time.sleep(0.15)
                    if self._closed(pid):
                        self._closing = pid
                        return True
            return False

    def _closed(self, pid):
        """Not just busy, which leaves a question unanswered too."""
        if pid and not _alive(pid):
            return True
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(0.6)
            try:
                s.connect((self.host, self.port))
                s.send(b'VERSION')
                s.recv(8192)
                return False
            except TimeoutError:
                return False
            except OSError:     # refused: nobody has the port any more
                return True

    def wait_gone(self, timeout=20.0):
        """After quit: RetroArch stops listening before it has written its
        files. True once its process is gone."""
        if not self._closing:
            time.sleep(1)       # its process was never found; it takes far less
            return True
        end = time.monotonic() + timeout
        while _alive(self._closing):
            if time.monotonic() >= end:
                return False
            time.sleep(0.05)
        return True

    def watch_end(self):
        """However long it is played: True once its process is gone, False at
        once when that can't be told."""
        pid = self._find_pid()
        while pid and _alive(pid):
            time.sleep(0.5)
        return bool(pid)


def _alive(pid):
    try:
        with open(f'/proc/{pid}/stat', encoding='utf-8', errors='replace') as f:
            return f.read().rpartition(')')[2].split()[0] not in ('Z', 'X')
    except (OSError, IndexError):
        return False


def playlist_discs(content):
    """The discs of an .m3u, as shown names. Empty for one disc or none."""
    content = Path(content)
    if content.suffix.lower() not in ('.m3u', '.m3u8'):
        return []
    try:
        lines = content.read_text(encoding='utf-8', errors='replace').splitlines()
    except OSError:
        return []
    discs = [Path(l.strip().split('|', 1)[0]).stem for l in lines
             if l.strip() and not l.strip().startswith('#')]
    return discs if len(discs) > 1 else []
