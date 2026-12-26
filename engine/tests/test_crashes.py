"""Which emulator crashed, out of what systemd recorded.

Run with `python3 engine/tests/test_crashes.py`; journalctl is stubbed.
"""
import json
import subprocess
import sys
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from romm_sync_engine import crashes  # noqa: E402

FAILURES, TIMES = [], set()


def check(label, got, want):
    if got != want:
        FAILURES.append(label)
    print(('ok  ' if got == want else 'FAIL'), label, '' if got == want else f'{got!r} != {want!r}')


def record(exe, cmdline='', signal='11'):
    return json.dumps({'COREDUMP_EXE': exe, 'COREDUMP_CMDLINE': cmdline, 'COREDUMP_SIGNAL': signal,
                       'COREDUMP_TIMESTAMP': '1798287706000000'})


def found(*lines):
    with mock.patch.object(crashes.subprocess, 'run', return_value=mock.Mock(stdout='\n'.join(lines))):
        got = crashes.since(1.5, {})
    TIMES.update(g[2] for g in got)
    return [g[:2] for g in got]


def main():
    check('RetroArch and its core', found(record(
        '/app/bin/retroarch', '/app/bin/retroarch -L /c/mgba_libretro.so /r/a.gba')), [('retroarch', 'mgba')])
    check('a core with a dash', found(record('/usr/bin/retroarch', '-L /c/hakux-lr_libretro.so')),
          [('retroarch', 'hakux-lr')])
    check('its menu', found(record('/usr/bin/retroarch')), [('retroarch', '')])
    for exe, kind in (('/tmp/.mount_pcsx2Ab/usr/bin/pcsx2-qt', 'pcsx2'),
                      ('/tmp/.mount_rpcs3X/usr/bin/rpcs3 (deleted)', 'rpcs3'),
                      ('/tmp/.mount_Cemu1/usr/bin/Cemu', 'cemu'), ('/x/Ryujinx', 'ryujinx'),
                      ('/app/bin/eden', 'eden')):
        check(exe, found(record(exe, signal='6')), [(kind, '')])
    check('installing for a game is no game', found(record('/x/rpcs3', 'rpcs3 --headless')), [])
    check('asked to stop', found(record('/x/rpcs3', signal='15')), [])
    check('another program', found(record('/usr/bin/firefox', 'firefox retroarch')), [])
    check('nonsense', found('{', '[]', '', json.dumps({'COREDUMP_EXE': [1, 2]}), record('/x/eden')),
          [('eden', '')])
    check('when', TIMES, {1798287706})
    for error in (FileNotFoundError(), subprocess.TimeoutExpired('journalctl', 20)):
        with mock.patch.object(crashes.subprocess, 'run', side_effect=error):
            check(f'no journal: {type(error).__name__}', crashes.since(0, {}), [])
    return 1 if FAILURES else 0


if __name__ == '__main__':
    sys.exit(main())
