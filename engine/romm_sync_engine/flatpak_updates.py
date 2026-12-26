"""Newer versions of the emulators installed as flatpaks.

The deployed commit is compared with the one its remote offers, app by app:
`flatpak remote-ls --updates` would ask every remote on the machine, and one
that is down makes it fail for all of them. An app the user holds back with
`flatpak mask` is left alone.

Items have the shape updates.py describes.
"""
import codecs
import fnmatch
import logging
import os
import re
import select
import shutil
import subprocess
import time
from pathlib import Path

from .emulator_build import FLATPAK_ROOTS
from .retrodeck_xemu import APP_ID as RETRODECK
from .updates import CheckFailed, UpdateFailed, failure, gather

log = logging.getLogger(__name__)

GROUP = 'apps'
RETROARCH = 'org.libretro.RetroArch'

_UNITS = {'bytes': 1, 'kB': 10**3, 'MB': 10**6, 'GB': 10**9}
_PERCENT = re.compile(r'(\d{1,3})\s*%')
_STEP = re.compile(r'(\d+)\s*/\s*(\d+)')
# RetroDECK is a few GB: a slow connection is not a failure.
_TIME_LIMIT = 4 * 3600
# It redraws its progress all the time: this long without a word, it hangs.
_SILENCE_LIMIT = 30 * 60


def scope(app_id):
    """'--user' or '--system', whichever `flatpak run` starts, or None."""
    for root in FLATPAK_ROOTS:
        if (Path(root).expanduser() / 'app' / app_id).exists():
            return '--user' if root.startswith('~') else '--system'
    return None


def progress_in(line):
    """(step, of how many, percent of that step) in a line flatpak prints, None
    for what it doesn't say. With one operation it leaves the steps out."""
    percent, step = _PERCENT.search(line), _STEP.search(line)
    of = max(1, int(step.group(2))) if step else None
    return (min(int(step.group(1)), of) if step else None, of,
            min(100, int(percent.group(1))) if percent else None)


def system_allowed(env):
    """May this process update apps installed for the whole system? Decky's may
    not: it runs outside the desktop session, and nobody would see the password
    asked for. Asked first, so that gigabytes aren't fetched for nothing."""
    try:
        return not any(subprocess.run(
            ['pkcheck', '--action-id', f'org.freedesktop.Flatpak.{action}',
             '--process', str(os.getpid())],
            capture_output=True, timeout=10, env=env).returncode
            for action in ('app-update', 'runtime-update'))
    except (OSError, subprocess.SubprocessError):
        return True         # no way to know: flatpak will say


def _fields(text):
    """`flatpak info`'s "  Name: value" lines."""
    return {k.strip(): v.strip() for k, _, v in
            (line.partition(':') for line in text.splitlines()) if v.strip()}


def _bytes(text):
    m = re.match(r'([\d.]+)\s*(\w+)', (text or '').replace('\xa0', ' '))
    return int(float(m.group(1)) * _UNITS.get(m.group(2), 0)) if m else 0


class Flatpak:
    """The flatpak command, with ``env`` as the host's environment."""

    def __init__(self, env):
        # Its output is read, so not in the user's language.
        self._env = {**env, 'LC_ALL': 'C', 'LANGUAGE': 'C'}

    def _run(self, *args):
        try:
            return subprocess.run(['flatpak', *args], capture_output=True, text=True,
                                  stdin=subprocess.DEVNULL, timeout=60, env=self._env)
        except (OSError, subprocess.SubprocessError) as e:
            raise CheckFailed(f'flatpak: {e}')

    def commit(self, app_id, flag):
        return self._run('info', flag, '--show-commit', app_id).stdout.strip()

    def _masked(self, app_id, flag):
        for line in self._run('mask', flag).stdout.splitlines():
            pattern = line.strip().removeprefix('app/').split('/')[0]
            if pattern and fnmatch.fnmatchcase(app_id, pattern):
                return True
        return False

    def newer(self, app_id):
        """{'current', 'latest', 'size'} when ``app_id`` has an update, or None.
        Raises CheckFailed when its remote doesn't answer."""
        flag = scope(app_id)
        if not flag:
            return None
        if not shutil.which('flatpak', path=self._env.get('PATH')):
            log.info("[EMU-UPDATE] %s: no flatpak command here", app_id)
            return None         # a container that shares the home folder
        here = _fields(self._run('info', flag, app_id).stdout)
        origin, ref = here.get('Origin'), here.get('Ref')
        commit = self.commit(app_id, flag)
        if not (origin and ref and commit):
            log.warning("[EMU-UPDATE] %s: flatpak info says nothing of use", app_id)
            return None
        if self._masked(app_id, flag):
            log.info("[EMU-UPDATE] %s left alone: held back by flatpak mask", app_id)
            return None
        r = self._run('remote-info', flag, origin, ref)
        there = _fields(r.stdout)
        if r.returncode or not there.get('Commit'):
            if origin.endswith('-origin'):
                return None     # installed from a file: nowhere to update from
            raise CheckFailed(f'{app_id}: {r.stderr.strip()[-200:]}')
        if there['Commit'] == commit:
            return None
        old, new = here.get('Version', ''), there.get('Version', '')
        if old == new or not new:
            # The same version packaged again, or none given: tell the days.
            days = [d.get('Date', '')[:10] for d in (here, there)]
            old, new = (f'{v} ({day})' if v and day else v or day
                        for v, day in zip((old, new), days))
        return {'current': old, 'latest': new, 'size': _bytes(there.get('Download Size')),
                **({'system': True} if flag == '--system' else {})}

    def update(self, app_id, progress):
        """Update ``app_id``. progress(percent or None)."""
        flag = scope(app_id)
        before = self.commit(app_id, flag) if flag else ''
        if not flag:
            return failure(UpdateFailed('gone', 'It is no longer installed.'))
        if not before:
            return failure('flatpak info does not know it.')
        if flag == '--system' and not system_allowed(self._env):
            return failure(UpdateFailed('system', 'It has to be updated from the desktop.'))
        # Not --noninteractive, which prints no progress. With no input to read
        # a question ends the command instead of holding it.
        try:
            proc = subprocess.Popen(
                ['flatpak', 'update', flag, '-y', '--app', app_id],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL, env=self._env)
        except OSError as e:
            return failure(f'Could not run flatpak: {e}')
        said, best, code, gave_up = [], None, None, None
        try:
            for text in self._lines(proc):
                if text:
                    said = [*said[-20:], text]
                    step, of, percent = progress_in(text)
                    if percent is not None:
                        # Each step (the runtime, the app) counts from 0 again.
                        best = max(best or 0, int(
                            ((step or 1) - 1 + percent / 100) / (of or 1) * 100))
                progress(best)
            code = proc.wait(timeout=60)
        except (UpdateFailed, subprocess.TimeoutExpired) as e:
            self._stop(proc)
            gave_up = e
        except BaseException:       # Interrupted: flatpak undoes a half update
            self._stop(proc)
            raise
        # An app can be updated while something else (its runtime) failed.
        after = self.commit(app_id, flag)
        if after and after != before:
            return {'success': True}
        if gave_up:
            return failure(gave_up)
        log.info("[EMU-UPDATE] flatpak (exit %s) said: %s", code,
                 ' | '.join(t for t in said if progress_in(t)[2] is None))
        if code == 0:
            # Either updated outside Ludo since the list was made, or its remote
            # didn't answer: flatpak calls both "nothing to do".
            try:
                if not self.newer(app_id):
                    return {'success': True, 'unchanged': True}
            except CheckFailed as e:
                return failure(e)
        # The last line only says that there were errors, above.
        error = next((t for t in reversed(said) if 'error' in t.lower()
                      and 'one or more errors' not in t.lower()), '')
        r = failure(error or f'flatpak did not update it (exit {code}).')
        if not r['why'] and any('remote fetch error' in t for t in said):
            r['why'] = 'offline'    # what it goes on to miss is a consequence
        return r

    @staticmethod
    def _lines(proc):
        """What ``proc`` prints, line by line, and '' each second it is silent."""
        started = heard = time.monotonic()
        decode, line = codecs.getincrementaldecoder('utf-8')('replace').decode, ''
        while True:
            now = time.monotonic()
            if now - started > _TIME_LIMIT or now - heard > _SILENCE_LIMIT:
                raise UpdateFailed('', f'flatpak given up: {now - started:.0f} s, '
                                       f'the last {now - heard:.0f} without a word')
            if not select.select([proc.stdout], [], [], 1)[0]:
                if proc.poll() is not None:
                    break       # something it started still holds its output
                yield ''
                continue
            chunk = os.read(proc.stdout.fileno(), 4096)
            if not chunk:
                break
            heard = now
            # The progress line is redrawn over itself, so it ends in \r, not \n.
            *lines, line = re.split(r'[\r\n]', line + decode(chunk))
            yield from [t for t in map(str.strip, lines) if t] or ['']
        if line.strip():
            yield line.strip()

    @staticmethod
    def _stop(proc):
        proc.terminate()
        try:
            proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


class FlatpakUpdates:
    """RetroDECK, and RetroArch as a flatpak: the apps the cores run in."""
    group = GROUP
    APPS = ((RETRODECK, 'RetroDECK'), (RETROARCH, 'RetroArch'))

    def __init__(self, env):
        self._flatpak = Flatpak(env)

    def check(self):
        return gather({f'flatpak:{app_id}': lambda app_id=app_id, name=name:
                       self._item(app_id, name) for app_id, name in self.APPS})

    def _item(self, app_id, name):
        newer = self._flatpak.newer(app_id)
        return newer and {'id': f'flatpak:{app_id}', 'group': self.group,
                          'name': name,
                          # RetroDECK moves its own files the first time it opens.
                          'open_after': app_id == RETRODECK, **newer}

    def update(self, item, progress):
        return self._flatpak.update(item['id'].split(':', 1)[1], progress)
