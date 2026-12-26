"""Did an emulator crash? systemd keeps a record of every program that did.

Only what it records is known: a game closed from Steam, or by Ludo, is no
crash, and on a system without systemd-coredump nothing is ever found.
"""
import json
import logging
import os
import re
import subprocess

from .proc_watch import classify_comm

log = logging.getLogger(__name__)

_COREDUMP = 'MESSAGE_ID=fc2e22bc6ee647b6b90729ab34a250b1'
_FIELDS = ('COREDUMP_EXE', 'COREDUMP_CMDLINE', 'COREDUMP_SIGNAL', 'COREDUMP_TIMESTAMP')
# SIGILL, SIGABRT, SIGBUS, SIGFPE and SIGSEGV: not a program asked to stop.
_FATAL = {'4', '6', '7', '8', '11'}


def since(when, env):
    """[(emulator, its core or '', when)] for the crashes since ``when``, in seconds
    since 1970. The emulator is one of proc_watch.KINDS."""
    try:
        said = subprocess.run(
            ['journalctl', _COREDUMP, f'--since=@{int(when)}', '--no-pager', '-q',
             '-o', 'json', f"--output-fields={','.join(_FIELDS)}"],
            capture_output=True, text=True, errors='replace', timeout=20, env=env,
            stdin=subprocess.DEVNULL).stdout
    except (OSError, subprocess.SubprocessError) as e:
        log.info("[EMU-UPDATE] no crash records here: %s", e)
        return []
    found = []
    for line in said.splitlines():
        try:
            record = json.loads(line)
            # One with odd bytes in it comes as a list of numbers.
            exe, cmdline, signal, at = (v if isinstance(v := record.get(k), str) else ''
                                        for k in _FIELDS)
            at = int(at) / 1e6
        except (ValueError, AttributeError):
            continue
        # The program itself: a thread, or an AppImage's wrapper, has the name
        # of something else.
        name = os.path.basename(exe.removesuffix(' (deleted)'))
        kind = 'rpcs3' if name == 'rpcs3' else classify_comm(name)
        if signal not in _FATAL or kind in (None, '?') or '--headless' in cmdline:
            continue
        core = re.search(r'([\w.-]+)_libretro\.so\b', cmdline) if kind == 'retroarch' else None
        found.append((kind, core.group(1) if core else '', at))
    return found
