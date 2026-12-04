"""The engine imports nothing Decky Loader's Python bundle lacks.

Run with `python3 engine/tests/test_decky_stdlib.py`.

Decky Loader is a PyInstaller bundle holding only the standard library its own
code uses, with the OS's Python paths appended to sys.path for the rest. A
module the bundle lacks is read from /usr/lib64/python3.X of whatever Python
the OS ships: Fedora 45's 3.15 writes `lazy import` in webbrowser.py, Decky's
3.14 refuses the syntax, and `import webbrowser` killed the plugin at load.
Listed here are the modules the engine once imported that way, measured
against Decky 3.3.1's bundle; an import of one of them, at module scope or
inside a function, is a regression. romm_sync_engine.shell has the story.
"""

import re
import shlex
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'engine'))

from romm_sync_engine import shell  # noqa: E402

SOURCES = [ROOT / 'engine' / 'romm_sync_engine', ROOT / 'app' / 'ludo_app',
           ROOT / 'decky_plugin' / 'main.py']
NOT_IN_BUNDLE = ('webbrowser', 'shlex', 'getpass')
IMPORT = re.compile(r'^\s*(?:import\s+(.+)|from\s+([\w.]+)\s+import\b)')
FAILURES = []


def check(cond, msg):
    if not cond:
        FAILURES.append(msg)
        print(f"  FAIL: {msg}")


def _imported(line):
    m = IMPORT.match(line)
    if not m:
        return []
    names = [m.group(2)] if m.group(2) else [n.strip().split(' as ')[0] for n in m.group(1).split(',')]
    return [n.split('.')[0] for n in names]


def test_no_import_outside_the_bundle():
    for src in SOURCES:
        for path in ([src] if src.is_file() else src.rglob('*.py')):
            for n, line in enumerate(path.read_text().splitlines(), 1):
                for name in _imported(line):
                    check(name not in NOT_IN_BUNDLE,
                          f"{path.relative_to(ROOT)}:{n} imports {name}, which Decky's Python bundle lacks")


def test_shell_quote_matches_shlex():
    for s in ('', 'plain', '/usr/bin/x-y_z@1.0', 'with space', "it's", '$HOME', 'a"b', 'é', '\n',
              "'", 'tab\there', '--flag=value', 'a;b', 'é/ü x'):
        check(shell.quote(s) == shlex.quote(s), f"quote({s!r}) = {shell.quote(s)!r}, shlex says {shlex.quote(s)!r}")


def test_shell_join_matches_shlex():
    for argv in ([], ['retroarch'], ['/opt/RetroArch.AppImage', '-L', 'core.so', '/roms/Game (USA).zip'],
                 ['sh', '-c', 'echo "$1"', "it's"]):
        check(shell.join(argv) == shlex.join(argv), f"join({argv!r}) = {shell.join(argv)!r}, shlex says {shlex.join(argv)!r}")


def test_no_gi_under_the_loader():
    """Under Decky Loader (sys._MEIPASS set) sync_core never imports gi or
    socks (PySocks, through requests), even when the OS's Python offers them:
    here packages that blow up."""
    import subprocess
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        for name in ('gi', 'socks'):
            pkg = Path(tmp) / name
            pkg.mkdir()
            (pkg / '__init__.py').write_text(f"raise RuntimeError('{name} imported from outside the bundle')\n")
        env = dict(__import__('os').environ, PYTHONPATH=str(ROOT / 'engine'), HOME=tmp)
        code = ("import sys; sys._MEIPASS = sys.argv[1]; sys.path.insert(0, sys.argv[1]); "
                "from romm_sync_engine import sync_core; import requests; print('ok')")
        run = subprocess.run([sys.executable, '-c', code, tmp], capture_output=True, text=True, env=env)
        check(run.returncode == 0 and run.stdout.strip() == 'ok',
              f"sync_core under the loader imported gi or socks: {run.stderr.strip()[-300:]}")
        # The plugin's own order: main.py's guard, then the backend, whose
        # imports reach requests before any engine module (seen in a release that shunned it in sync_core only).
        code = ("import sys; sys._MEIPASS = sys.argv[1]; sys.path.insert(0, sys.argv[1]); "
                "from romm_sync_engine import shell; shell.shun_os_modules(); "
                "import requests; print('ok')")
        run = subprocess.run([sys.executable, '-c', code, tmp], capture_output=True, text=True, env=env)
        check(run.returncode == 0 and run.stdout.strip() == 'ok',
              f"requests after main.py's guard imported socks: {run.stderr.strip()[-300:]}")
        main_py = (ROOT / 'decky_plugin' / 'main.py').read_text()
        check(main_py.index('shell.shun_os_modules()') < main_py.index('from ludo_app.backend import'),
              "main.py must call shell.shun_os_modules() before importing the backend")


def main():
    for test in (test_no_import_outside_the_bundle, test_shell_quote_matches_shlex,
                 test_shell_join_matches_shlex, test_no_gi_under_the_loader):
        print(test.__name__)
        test()
    if FAILURES:
        print(f"\n{len(FAILURES)} failure(s)")
        return 1
    print("\nOK")
    return 0


if __name__ == '__main__':
    sys.exit(main())
