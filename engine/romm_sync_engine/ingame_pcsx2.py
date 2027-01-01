"""PCSX2's running game for the in-game menu: paused and closed as any emulator
of its own (ingame_standalone), and with states, which PCSX2 makes and loads for
a program on the same machine that asks over its PINE socket.

Tried on PCSX2 v2.9.269:

  * PINE is on for this run only, by the settings file Ludo starts PCSX2 with.
  * It answers OK before anything is done, and also when nothing will be: the
    file is what tells that a state was made, and that one can be loaded has to
    be known beforehand.
  * A stopped PCSX2 doesn't answer, so the game runs on for the moment a state
    takes (0.2 s).
  * Started on a state it won't take, it closes. Asked to load it while it
    runs, it goes on without. So a launch that continues does the latter.
"""
import contextlib
import logging
import os
import re
import shutil
import socket
import struct
import time
import zipfile
from pathlib import Path

from .ingame import SAVE_TIMEOUT, StateNotes
from .ingame_standalone import Standalone

VERSION, SAVE, LOAD, SERIAL, CRC = 0x8, 0x9, 0xA, 0xC, 0xD

# The slots PCSX2 shows in its own menus.
OWN_SLOTS = range(1, 11)
# Where the position before a load is kept: out of their way.
BEFORE_SLOT = 90
# A memory card written this much later than a state has moved on without it.
CARD_AHEAD = 60


def _header(path):
    """(state format, the PCSX2 that wrote it), or None for no whole state."""
    try:
        with zipfile.ZipFile(path) as z:
            raw = z.read('PCSX2 Savestate Version.id')
        return struct.unpack('<I', raw[:4])[0], \
            raw[4:].split(b'\0')[0].decode('utf-8', 'replace')
    except (OSError, KeyError, ValueError, struct.error, zipfile.BadZipFile,
            NotImplementedError):
        return None


def _fits(state, running):
    """PCSX2's own rule: the same major format, and none newer than itself."""
    return state >> 16 == running >> 16 and state <= running


class Pcsx2(StateNotes, Standalone):
    def __init__(self, launched_pid, save_roots, states_dir, log_file=None,
                 card=None, loads=True):
        super().__init__('pcsx2', launched_pid, save_roots)
        self.states_dir = Path(states_dir)
        self.log_file = Path(log_file) if log_file else None
        self.card = Path(card) if card else None
        self._loads = loads
        self._game = ''         # "<serial> (<crc>)", as its states are named
        self._version = ''

    # ── Asking ──────────────────────────────────────────────────────────────

    def _ask(self, op, arg=b'', timeout=0.5):
        """PCSX2's answer without its first byte (0 for OK), or None."""
        pids = self.pids()
        for pid in pids:
            for path in self._sockets(pid):
                try:
                    with socket.socket(socket.AF_UNIX) as s:
                        s.settimeout(timeout)
                        s.connect(path)
                        body = bytes([op]) + arg
                        s.sendall(struct.pack('<I', len(body) + 4) + body)
                        got = b''
                        while len(got) < 4 or len(got) < struct.unpack('<I', got[:4])[0]:
                            more = s.recv(4096)
                            if not more:
                                break
                            got += more
                    if len(got) > 4 and got[4] == 0:
                        return got[5:]
                except (OSError, struct.error):
                    continue
        return None

    @staticmethod
    def _sockets(pid):
        """Where this PCSX2 listens, reached through its own view of the files:
        a Flatpak's folder for it isn't there for anybody else."""
        try:
            env = Path(f'/proc/{pid}/environ').read_bytes().split(b'\0')
        except OSError:
            return []
        folder = next((os.fsdecode(e[16:]) for e in env
                       if e.startswith(b'XDG_RUNTIME_DIR=')), '') or '/tmp'
        try:
            here = f'/proc/{pid}/root{folder}'
            return [f'{here}/{n}' for n in os.listdir(here) if n.startswith('pcsx2.sock')]
        except OSError:
            return []

    def _text(self, op):
        got = self._ask(op)
        return got[4:].split(b'\0')[0].decode('utf-8', 'replace') if got else ''

    def _look(self):
        """Note which game runs. False while there is none to ask about."""
        serial, crc = self._text(SERIAL), self._text(CRC)
        if not serial or not crc.strip('0'):
            return False
        self._game = f'{serial} ({crc.upper()})'
        self._version = self._text(VERSION).removeprefix('PCSX2').strip()
        return True

    @property
    def game_id(self):
        """As its settings for one game are named."""
        return self._game

    @property
    def can_save(self):
        return self._loads and bool(self._game)

    def status(self):
        now = super().status()
        # A stopped one can't answer; what it said before holds.
        if now == 'PLAYING' and self._loads:
            self._look()
        return now

    @contextlib.contextmanager
    def _awake(self):
        """Let the paused game run for as long as an order takes."""
        with self._lock:
            held = self._guard is not None
            self.thaw()
            try:
                yield
            finally:
                if held and self.freeze():
                    self._seen()        # the menu is up all along

    # ── States ──────────────────────────────────────────────────────────────

    def _number(self, name):
        m = re.fullmatch(re.escape(self._game) + r'\.(\d+)\.p2s', name)
        return int(m[1]) if m and self._game else None

    def _file(self, number):
        return self.states_dir / f'{self._game}.{number:02d}.p2s'

    def _used_numbers(self):
        try:
            return {self._number(n) for n in os.listdir(self.states_dir)} - {None}
        except OSError:
            return set()

    def _free_number(self, kind='menu'):
        used = self._used_numbers()
        slots = range(BEFORE_SLOT, 256) if kind == 'before' else \
            [*OWN_SLOTS, *range(OWN_SLOTS.stop, BEFORE_SLOT)]
        return next((n for n in slots if n not in used), None)

    def states(self):
        """This game's states, newest first."""
        with self._lock:
            records, out = self._records(), []
            for n in self._used_numbers():
                f = self._file(n)
                head = _header(f)
                if head is None:
                    continue
                note = self._made_here(f, records) or {}
                out.append({'slot': n, 'path': str(f), 'time': note.get('time') or f.stat().st_mtime,
                            'picture': str(f), 'before_loading': note.get('kind') == 'before',
                            'here': bool(note), 'head': head})
            # The running PCSX2's format, if it has made one of these.
            mine = next((s['head'][0] for s in out if s['head'][1] == self._version), None)
            for s in out:
                head = s.pop('head')
                s['other_core'] = mine is not None and not _fits(head[0], mine)
            return sorted(out, key=lambda s: s['time'], reverse=True)

    def read_picture(self, path):
        try:
            with zipfile.ZipFile(path) as z:
                return z.read('Screenshot.png')
        except (KeyError, zipfile.BadZipFile, NotImplementedError) as e:
            raise OSError(f'no picture in {path}: {e}') from e

    def save(self, kind='menu'):
        """Make a state in a slot of its own. Its path, or None."""
        with self._awake():
            return self._save(kind)

    def _save(self, kind):
        if not self._look():
            return None
        number = self._number_for(kind)
        if number is None:
            return None
        path = self._file(number)

        def seen():
            try:
                st = path.stat()
                return st.st_ino, st.st_mtime_ns, st.st_size
            except OSError:
                return None
        before = seen()
        if self._ask(SAVE, bytes([number])) is None:
            return None
        end = time.monotonic() + SAVE_TIMEOUT
        while time.monotonic() < end:
            # Written under another name and then renamed; read all the same.
            if seen() not in (None, before) and _header(path):
                self._record(path, kind=kind, time=time.time())
                return path
            if not self.pids():
                break
            time.sleep(0.02)
        logging.warning(f"[ingame] PCSX2 made no state in slot {number}")
        return None

    def load(self, slot):
        """Load a state, keeping where the player was as a state first. False
        when it can't be loaded or the position couldn't be kept."""
        with self._awake():
            if not self._look():
                return False
            path, copy = self._file(int(slot)), None
            head = _header(path)
            if head is None:
                return False
            note = self._made_here(path, self._records())
            if note and note.get('kind') == 'before':
                # The save below takes its place: load it from a copy.
                slot = self._free_number('before')
                if slot is None:
                    return False
                copy = self._file(slot)
                shutil.copy2(path, copy)
            try:
                kept = self._save('before')
                mine = _header(kept) if kept else None
                if mine is None:
                    return False
                if not _fits(head[0], mine[0]):
                    logging.info(f"[ingame] slot {slot} is from {head[1]}, "
                                 f"which {mine[1]} can't load")
                    return False
                if self._ask(LOAD, bytes([int(slot)])) is None:
                    return False
                time.sleep(0.4)
                return bool(self.pids())
            finally:
                if copy is not None:
                    copy.unlink(missing_ok=True)

    def load_newest(self):
        """For a launch that continues: load the newest state. False while the
        game hasn't started, True once there is nothing left to do."""
        with self._lock:
            if not self._loads:
                return True
            if not self._look():
                return False
            newest = next((s for s in self.states() if not s['before_loading']), None)
            if newest is None:
                return True
            try:
                if self.card and self.card.stat().st_mtime > newest['time'] + CARD_AHEAD:
                    logging.info("[ingame] not continuing from the state: the "
                                 "memory card is newer")
                    return True
            except OSError:
                pass
            self._ask(LOAD, bytes([newest['slot']]))
            logging.info(f"[ingame] continuing from slot {newest['slot']}")
            return True
