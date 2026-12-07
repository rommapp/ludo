"""Shell quoting without the shlex module, and what else Decky Loader's Python must not reach for.

Decky Loader is a PyInstaller bundle that ships only the parts of the standard
library its own code needs, and appends the OS's Python paths to sys.path for
the rest. A module the bundle lacks is thus read from /usr/lib64/python3.X of
whatever Python the OS ships -- a different version than Decky's, so its
source may use syntax Decky's interpreter refuses (Python 3.15's lazy imports
killed the plugin at load on Fedora 45). shlex is one of those modules, and
the engine only ever used its quote() and join(); these are those two
functions, verbatim.
"""

import re

_find_unsafe = re.compile(r'[^\w@%+=:,./-]', re.ASCII).search


def quote(s):
    """Return a shell-escaped version of the string *s*."""
    if not s:
        return "''"
    if _find_unsafe(s) is None:
        return s
    # Use single quotes, and put single quotes into double quotes: the string
    # $'b is then quoted as '$'"'"'b'.
    return "'" + s.replace("'", "'\"'\"'") + "'"


def join(split_command):
    """Return a shell-escaped string from *split_command*."""
    return ' '.join(quote(arg) for arg in split_command)


def under_decky_loader():
    """True inside Decky Loader's PyInstaller bundle."""
    import sys
    return bool(getattr(sys, '_MEIPASS', None))


def shun_os_modules():
    """Under the loader, keep optional imports from reaching the OS's Python.

    PySocks: urllib3.contrib.socks imports it when requests loads, and on a
    machine whose OS Python has it, it is read from outside
    the bundle, the exposure this module's docstring describes. Ludo uses no
    SOCKS proxy, so requests is told there is none to find. Idempotent; the
    first importer of requests must call it first, which in the plugin is
    main.py before the backend, whose own imports pull requests in.
    """
    if not under_decky_loader():
        return
    import sys
    import warnings
    sys.modules.setdefault('socks', None)
    warnings.filterwarnings('ignore', message='SOCKS support in urllib3')
