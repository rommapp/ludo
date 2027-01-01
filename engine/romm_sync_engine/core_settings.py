"""A RetroArch core's own settings, for the in-game menu.

RetroArch has no command to list or change them, so:

  * The list comes from the core itself: any program that loads it is told its
    settings before a game is. That is done in a process of its own, inside the
    emulator's Flatpak, where the libraries the core needs are.
  * A new value is written to RetroArch's options files, and used the next time
    the core starts. RetroArch writes those files itself as it closes, so ours
    may only be written once its process is gone.
"""
import json
import logging
import os
import re
import subprocess
from pathlib import Path

from . import shell
from .emulator_config.files import CoreOptions

# Settings Ludo sets itself for saves to sync, for the right BIOS or for the
# network: changed here they would come back at the next start, or worse, not.
KEPT = frozenset((
    'reicast_per_content_vmus', 'pcsx2_bios', 'pcsx2_shared_memory_cards',
    'pcsx2_memcard_slot1_file', 'pcsx2_memcard_slot2_enable', 'hakux_network',
    'cemu_account',
))

# libretro.h's RETRO_LANGUAGE_*, by Ludo's own language codes.
LANGUAGES = {'en': 0, 'ja': 1, 'fr': 2, 'es': 3, 'de': 4, 'it': 5, 'nl': 6,
             'pt': 7, 'ru': 9, 'ko': 10, 'zh': 12, 'pl': 14, 'tr': 18, 'uk': 26}

# Runs on its own, with whatever Python the Flatpak has: nothing of Ludo's.
# Prints the list as soon as it has it, since a core may crash after that.
_READER = r'''
import ctypes as C, json, os, sys
S, P = C.c_char_p, C.POINTER
class Value(C.Structure): _fields_ = [('value', S), ('label', S)]
class Def1(C.Structure): _fields_ = [('key', S), ('desc', S), ('info', S), ('values', Value * 128), ('default', S)]
class Def2(C.Structure): _fields_ = [('key', S), ('desc', S), ('desc_in', S), ('info', S), ('info_in', S), ('category', S), ('values', Value * 128), ('default', S)]
class Category(C.Structure): _fields_ = [('key', S), ('desc', S), ('info', S)]
class Options(C.Structure): _fields_ = [('categories', P(Category)), ('defs', P(Def2))]
class Intl1(C.Structure): _fields_ = [('us', P(Def1)), ('local', P(Def1))]
class Intl2(C.Structure): _fields_ = [('us', P(Options)), ('local', P(Options))]
class Variable(C.Structure): _fields_ = [('key', S), ('value', S)]
class Shown(C.Structure): _fields_ = [('key', S), ('visible', C.c_bool)]
class Info(C.Structure): _fields_ = [('name', S), ('version', S), ('extensions', S), ('fullpath', C.c_bool), ('extract', C.c_bool)]
text = lambda b: (b or b'').decode('utf-8', 'replace')
folder, language = sys.argv[2].encode(), int(sys.argv[3])
out = {'options': [], 'categories': {}}
hidden = {}

def values(row):
    found = []
    for v in row.values:
        if not v.value: break
        found.append([text(v.value), text(v.label) or text(v.value)])
    return found

def rows(p):
    i = 0
    while p and p[i].key:
        yield p[i]
        i += 1

def take(us, local, v2):
    if not us: return
    theirs = {text(r.key): r for r in rows(local)}
    for r in rows(us):
        t = theirs.get(text(r.key))
        name = lambda x: x and ((v2 and text(x.desc_in)) or text(x.desc))
        about = lambda x: x and ((v2 and text(x.info_in)) or text(x.info))
        labels = {k: l for k, l in values(t) if l != k} if t else {}
        vals = [[k, labels.get(k, l)] for k, l in values(r)]
        out['options'].append({'key': text(r.key), 'name': name(t) or name(r), 'info': about(t) or about(r) or '',
            'category': text(r.category) if v2 else '', 'values': vals, 'default': text(r.default) or (vals[0][0] if vals else '')})

def take_v2(us, local):
    if not us: return
    for o in (us, local):
        for c in rows(o[0].categories if o else None):
            if text(c.desc): out['categories'][text(c.key)] = text(c.desc)
    take(us[0].defs, local[0].defs if local else None, True)

@C.CFUNCTYPE(C.c_bool, C.c_uint, C.c_void_p)
def env(cmd, data):
    try: return answer(cmd & 0xffff, data)
    except Exception as e:
        print(repr(e), file=sys.stderr)
        return False

def answer(c, data):
    if c == 55 and data:
        s = C.cast(data, P(Shown))[0]
        hidden[text(s.key)] = not s.visible
        return True
    if c in (16, 53, 54, 67, 68) and data:
        out['options'], out['categories'] = [], {}
        if c == 16:
            for v in rows(C.cast(data, P(Variable))):
                name, _, vals = text(v.value).partition(';')
                vals = [[x, x] for x in vals.strip().split('|') if x]
                out['options'].append({'key': text(v.key), 'name': name, 'info': '', 'category': '',
                                       'values': vals, 'default': vals[0][0] if vals else ''})
        elif c == 53: take(C.cast(data, P(Def1)), None, False)
        elif c == 54: i = C.cast(data, P(Intl1))[0]; take(i.us, i.local, False)
        elif c == 67: take_v2(C.cast(data, P(Options)), None)
        else: i = C.cast(data, P(Intl2))[0]; take_v2(i.us, i.local)
        return True
    if c == 52: C.cast(data, P(C.c_uint))[0] = 2; return True
    if c == 39: C.cast(data, P(C.c_uint))[0] = language; return True
    if c in (9, 30, 31): C.cast(data, P(S))[0] = folder; return True
    return False

core = C.CDLL(sys.argv[1], mode=os.RTLD_LAZY)
info = Info()
core.retro_get_system_info(C.byref(info))
out['core'] = text(info.name)
core.retro_set_environment(env)
def tell():
    out['hidden'] = sorted(k for k, h in hidden.items() if h)
    print('\n' + json.dumps(out), flush=True)
if out['options']: tell()
else:
    core.retro_init()
    tell()
os._exit(0)
'''


class Unreadable(Exception):
    """The core gave no list of settings."""


def reader_command(executable, core_path, folder, language='en'):
    """(argv, environment) that lists the settings of the core at `core_path`.
    `executable` is Ludo's RetroArch, `folder` one the core may be told about."""
    args = ['-c', _READER, str(core_path), str(folder),
            str(LANGUAGES.get(str(language or '').lower()[:2], 0))]
    exe = str(executable or '').lower()
    app = ('net.retrodeck.retrodeck' if 'retrodeck' in exe else
           'org.libretro.RetroArch' if 'flatpak' in exe else '')
    program, env = shell.python()
    if app:
        # Cut off from everything a core could touch: it is only asked.
        return ['flatpak', 'run', '--unshare=network', '--nosocket=x11',
                '--nosocket=wayland', '--nosocket=pulseaudio',
                '--command=python3', app, *args], env
    return [program, *args], env


def read(argv, env, timeout=20):
    """What the core says: {'core', 'options', 'categories', 'hidden'}."""
    try:
        done = subprocess.run(argv, env=env, stdin=subprocess.DEVNULL,
                              capture_output=True, timeout=timeout)
        said, err = done.stdout, done.stderr
    except subprocess.TimeoutExpired as e:
        said, err = e.stdout or b'', b'timed out'
    except OSError as e:
        raise Unreadable(str(e)) from e
    for line in reversed(said.decode('utf-8', 'replace').splitlines()):
        if line.startswith('{'):
            try:
                found = json.loads(line)
            except ValueError:
                continue
            if found.get('core') and found.get('options'):
                return found
    raise Unreadable(err.decode('utf-8', 'replace').strip()[-300:] or 'it gave none')


# ── RetroArch's files ───────────────────────────────────────────────────────

def values_in(path):
    """{key: value} of an options file; {} when it isn't there."""
    try:
        text = Path(path).read_text(encoding='utf-8', errors='replace')
    except OSError:
        return {}
    found = {}
    for line in text.splitlines():
        m = re.match(r'\s*([^#\s=]+)\s*=\s*"?([^"]*)"?', line)
        if m:
            found.setdefault(m[1], m[2].strip())
    return found


def _set(path, new, start_from=None):
    """Put values in an options file, leaving the rest of it as it is."""
    # It may be a link into a folder the player chose.
    path = Path(os.path.realpath(path))
    source = path if path.is_file() else start_from
    lines = []
    if source and Path(source).is_file():
        lines = Path(source).read_text(encoding='utf-8', errors='replace').splitlines()
    before, left = list(lines), dict(new)
    for i, line in enumerate(lines):
        key = CoreOptions._name(line)
        if key in left:
            lines[i] = f'{key} = "{left.pop(key)}"'
    lines += [f'{k} = "{v}"' for k, v in left.items()]
    if lines == before and path.is_file():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.ludo-tmp')
    tmp.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    os.replace(tmp, path)


class Files:
    """The options files of one core, for one game.

    RetroArch reads one of them only: the game's own, else its folder's, else
    the core's. A setting is meant for the core, so it goes into the core's
    file and into this game's, or it would do nothing here. The others follow
    where they held what the core did: a different value there was chosen.
    """

    def __init__(self, core_file, start_from, others=(), content='', own_files=True):
        self.core_file, self.start_from = Path(core_file), Path(start_from)
        content = Path(content)
        self.others = [Path(p) for p in others] if own_files else []
        names = (f'{content.stem}.opt', f'{content.parent.name}.opt')
        self.used = next((p for n in names for p in self.others if p.name == n),
                         None) or self.core_file

    def current(self):
        """What this game's core started with, where it isn't the default."""
        return values_in(self.used if self.used.is_file() else self.start_from)

    def write(self, new, defaults):
        old = values_in(self.start_from)
        _set(self.core_file, new, self.start_from)
        for path in self.others:
            has = values_in(path)
            _set(path, new if path == self.used else {
                k: v for k, v in new.items()
                if has.get(k, defaults.get(k)) == old.get(k, defaults.get(k))})


# ── What the menu shows ─────────────────────────────────────────────────────

def listing(found, current, pending=None):
    """The settings to show, in the core's order and sections."""
    pending, hidden = pending or {}, set(found.get('hidden') or ())
    names, sections = found.get('categories') or {}, {}
    for o in found['options']:
        if o['key'] in KEPT or o['key'] in hidden or len(o['values']) < 2:
            continue
        known = [v for v, _ in o['values']]
        # RetroArch falls back to the default for a value the core dropped.
        was = current.get(o['key'])
        default = o['default'] if o['default'] in known else known[0]
        was = was if was in known else default
        now = pending.get(o['key'])
        section = o['category'] if o['category'] in names else ''
        sections.setdefault(section, []).append({
            'key': o['key'], 'name': o['name'] or o['key'], 'info': o['info'],
            'values': [{'value': v, 'label': label} for v, label in o['values']],
            'was': was, 'value': now if now in known else was, 'default': default})
    return [{'name': names.get(k, ''), 'options': v} for k, v in sections.items()]


class Pending:
    """Settings chosen with Not now, until the core next closes or starts:
    {core: {'new': {key: value}, 'defaults': {…}, 'content': the game}}."""

    def __init__(self, path):
        self.path = Path(path)

    def _all(self):
        try:
            found = json.loads(self.path.read_text(encoding='utf-8'))
            return found if isinstance(found, dict) else {}
        except (OSError, ValueError):
            return {}

    def __bool__(self):
        return bool(self._all())

    def get(self, core):
        return (self._all().get(core) or {}).get('new') or {}

    def keep(self, core, new, defaults=None, content=''):
        every = self._all()
        every.pop(core, None)
        if new:
            every[core] = {'new': new, 'defaults': defaults or {}, 'content': str(content)}
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix('.tmp')
            tmp.write_text(json.dumps(every), encoding='utf-8')
            os.replace(tmp, self.path)
        except OSError as e:
            logging.warning(f"could not keep the core settings: {e}")
            raise

    def write(self, files_of):
        """Into RetroArch's files, which must not be running. `files_of(core,
        content)` gives that core's Files, or None."""
        for core, kept in self._all().items():
            files = files_of(core, kept.get('content') or '')
            if files is None:
                continue
            files.write(kept.get('new') or {}, kept.get('defaults') or {})
            self.keep(core, {})
            logging.info(f"core settings written for {core}: {', '.join(kept.get('new') or ())}")
