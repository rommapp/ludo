"""Standalone Dolphin as an optional emulator for GameCube and Wii games.

The libretro core stays the default; a user can pin Dolphin for either console,
as pcsx2_standalone does for the PS2: 'standalone:dolphin' in [CoreOverrides].

Both keep saves in the same layout, and Ludo already syncs the core's: the
"User" folder in RetroArch's save folder. Dolphin takes settings for one run on
its command line (`-C <System>.<Section>.<Key>=<Value>`), which it never writes
to its own files, so it is pointed at THAT folder and the two share one save per
game:

  Core.GCIFolderAPathOverride  the GameCube card's folder, used as it is
  Core.SlotA                   8, a folder of .gci files: the user may have an
                               image of a card there, which nothing syncs
  General.NANDRootPath         the Wii's storage

A game's save in Dolphin's own folders is copied over the first time, when the
shared folder has none. Dolphin's own stays as it is. So do its settings, its
controllers and its RetroAchievements login, which are the user's to make.
"""
import json
import logging
import os
import re
import shutil
from pathlib import Path

from . import gamecube_saves
from .retrodeck_xemu import APP_ID, EXECUTABLE, component

log = logging.getLogger(__name__)

KEY = 'dolphin'
FLATPAK_ID = 'org.DolphinEmu.dolphin-emu'
CARD_FOLDER = 8     # ExpansionInterface::EXIDeviceType::MemoryCardFolder
_COMPONENTS = '/app/retrodeck/components'
# RetroDECK's own way to start it: it knows which of the shared libraries to use.
_LAUNCHER = 'component_launcher.sh'

# The slugs a pin may be stored under, and the names the UI knows each by.
GAMECUBE, WII = 'gamecube', 'wii'
CONSOLES = {
    GAMECUBE: (('ngc', 'gamecube', 'gc'), ('gamecube', 'ngc')),
    WII: (('wii',), ('wii',)),
}


def console(platform_name, platform_slug=None):
    """'gamecube', 'wii', or '' for a platform Dolphin doesn't play. The Wii U
    is another console, and its name holds the word Wii."""
    slug = str(platform_slug or '').lower()
    for key, (slugs, _) in CONSOLES.items():
        if slug in slugs:
            return key
    name = str(platform_name or '').lower()
    if re.search(r'\bwii[ -]?u\b', f'{name} {slug}'):
        return ''
    if re.search(r'\b(gamecube|ngc)\b', name):
        return GAMECUBE
    return WII if re.search(r'\bwii\b', name) else ''


def covers(platform_name, platform_slug=None):
    return bool(console(platform_name, platform_slug))


def bundled(home=None):
    """RetroDECK's own Dolphin as (executable, label), or None. A RetroDECK
    never opened has no settings for it yet, controllers among them."""
    config = Path(home or Path.home()) / '.var/app' / APP_ID / 'config/dolphin-emu'
    found = component('dolphin', home, 'dolphin-emu')
    if found and (found / _LAUNCHER).is_file() and (config / 'Dolphin.ini').is_file():
        return EXECUTABLE, 'Dolphin (RetroDECK)'
    return None


# The shape of pcsx2_standalone.SPEC, plus `consoles`: it plays two, and each
# is pinned by itself.
SPEC = {
    'name': 'Dolphin',
    'platforms': tuple(t for _, tokens in CONSOLES.values() for t in tokens),
    'consoles': CONSOLES,
    'covers': covers,
    'bundled': bundled,
    'flatpak_id': FLATPAK_ID,
    # Never plain "dolphin": that is KDE's file manager.
    'binaries': ('dolphin-emu', 'dolphin_emulator', 'dolphin-emulator'),
    'args': ('-b',),
}


def specs():
    return {KEY: SPEC}


def own_folders(executable, home=None):
    """(data, config) folders of the Dolphin at ``executable``, as
    UICommon::SetUserDirectory finds them."""
    home = Path(home or Path.home())
    exe = str(executable)
    if exe.startswith('flatpak:'):
        app = home / '.var/app' / exe.split(':', 1)[1]
        return app / 'data/dolphin-emu', app / 'config/dolphin-emu'
    beside = Path(os.path.realpath(exe)).parent
    if (beside / 'portable.txt').exists():
        return beside / 'User', beside / 'User/Config'
    chosen = os.environ.get('DOLPHIN_EMU_USERPATH')
    old = home / '.dolphin-emu'
    if chosen or old.is_dir():
        user = Path(chosen or old)
        return user, user / 'Config'

    def xdg(name, default):
        value = os.environ.get(name)
        return Path(value) if value and os.path.isabs(value) else home / default
    return (xdg('XDG_DATA_HOME', '.local/share') / 'dolphin-emu',
            xdg('XDG_CONFIG_HOME', '.config') / 'dolphin-emu')


def shaders(executable, pids=(), home=None):
    """The names of the picture effects the Dolphin at ``executable`` has: its
    own, and those the user added. ``pids``: its processes, when it is open; an
    AppImage's files are only there to see then."""
    home = Path(home or Path.home())
    exe = str(executable)
    dirs = [own_folders(exe, home)[0] / 'Shaders']
    if exe == EXECUTABLE:
        found = component('dolphin', home, 'dolphin-emu')
        prefixes = [found] if found else []
    elif exe.startswith('flatpak:'):
        rel = Path('app', exe.split(':', 1)[1], 'current/active/files')
        prefixes = [root / rel for root in (home / '.local/share/flatpak',
                                            Path('/var/lib/flatpak'),
                                            Path('/run/host/var/lib/flatpak'))]
    else:
        programs = [os.path.realpath(exe)]
        for pid in pids:
            try:
                programs.append(os.readlink(f'/proc/{pid}/exe'))
            except OSError:
                pass
        prefixes = [Path(p).parent.parent for p in programs]
        dirs += [Path(p).parent / 'Sys/Shaders' for p in programs]
    dirs += [p / 'share/dolphin-emu' / name / 'Shaders'
             for p in prefixes for name in ('sys', 'Sys')]
    names = set()
    for d in dirs:
        try:
            names |= {f.stem for f in d.glob('*.glsl')}
        except OSError:
            pass
    return names


def _own_wii(executable, home=None):
    """The Wii storage the user's own Dolphin has, which its settings may name."""
    data, config = own_folders(executable, home)
    try:
        text = (config / 'Dolphin.ini').read_text(encoding='utf-8', errors='replace')
    except OSError:
        text = ''
    m = re.search(r'^\s*NANDRootPath\s*=\s*(\S.*?)\s*$', text, re.M)
    if not m:
        return data / 'Wii'
    # RetroDECK writes the path as its sandbox has it: its data folder is /var/data.
    inside = re.match(r'/var/data/dolphin-emu(?:/|$)', m[1])
    if inside and str(executable).startswith('flatpak:'):
        return data / m[1][inside.end():]
    return Path(m[1])


def card_code(save_id):
    """The four-character game code in a GameCube game's id, or ''."""
    code = str(save_id or '').strip()[:4].upper()
    return code if len(code) == 4 and code.isascii() and code.isalnum() else ''


def wii_title(save_id):
    """'<category>/<id>' of a Wii game's save folder from its id, or ''."""
    category, _, code = str(save_id or '').strip().lower().rpartition('/')
    if not re.fullmatch(r'[0-9a-f]{8}', code):
        return ''
    return f'{category or "00010000"}/{code}'


def _once(record, name):
    """True the first time it is asked about ``name``. A save the user deletes
    later must not come back from Dolphin's own folder."""
    try:
        seen = json.loads(Path(record).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        seen = []
    if not isinstance(seen, list):
        seen = []
    if name in seen:
        return False
    record = Path(record)
    record.parent.mkdir(parents=True, exist_ok=True)
    tmp = record.with_name(record.name + '.tmp')
    tmp.write_text(json.dumps([*seen, name]), encoding='utf-8')
    os.replace(tmp, record)
    return True


def bring_card(executable, user_dir, code, record, home=None):
    """Copy the game's GameCube save from Dolphin's own card folder into the
    shared one, when that has none. Returns the names copied."""
    card = gamecube_saves.card_dir(user_dir, code)
    if gamecube_saves.members_in(card, code) or not _once(record, f'{card}:{code}'):
        return []
    own = gamecube_saves.card_dir(own_folders(executable, home)[0], code)
    found = gamecube_saves.members_in(own, code)
    if found:
        card.mkdir(parents=True, exist_ok=True)
    for gci in found:
        shutil.copy2(gci, card / gci.name)
    return [f.name for f in found]


def bring_wii(executable, user_dir, title, record, home=None):
    """The same for a Wii game: its title's data folder."""
    ours = Path(user_dir) / 'Wii/title' / title / 'data'
    if (ours.is_dir() and any(ours.iterdir())) or not _once(record, str(ours)):
        return []
    own = _own_wii(executable, home) / 'title' / title / 'data'
    if not own.is_dir() or not any(f.is_file() for f in own.rglob('*')):
        return []
    part = ours.with_name('data.ludo-part')
    shutil.rmtree(part, ignore_errors=True)
    shutil.copytree(own, part)
    if ours.is_dir():
        ours.rmdir()        # empty, or this raises and nothing is lost
    os.replace(part, ours)
    return sorted(f.name for f in own.iterdir())


def disc_to_boot(rom_path):
    """The image Dolphin should open: an .m3u as it is, and of a game's folder
    its playlist, else its largest file."""
    path = Path(rom_path)
    if not path.is_dir():
        return path
    files = [f for f in path.rglob('*') if f.is_file()]
    lists = sorted(f for f in files if f.suffix.lower() == '.m3u')
    return (lists or sorted(files, key=lambda f: f.stat().st_size, reverse=True) or [path])[0]


def command(executable, disc, settings, grants=()):
    """argv that boots ``disc``. ``settings`` is {'Section.Key': value}, for this
    run only; ``grants`` ((path, 'ro'|'rw'), ...) for a flatpak's sandbox."""
    settings = {
        'Display.Fullscreen': 'True',
        # Else a question sits over the game: on the first start whether to send
        # usage statistics (they stay off), and on closing whether to.
        'Analytics.PermissionAsked': 'True',
        'Interface.ConfirmStop': 'False',
        **settings,
    }
    args = [*SPEC['args'], *(a for k, v in settings.items() for a in ('-C', f'Dolphin.{k}={v}')),
            '-e', str(disc)]
    exe = str(executable)
    if not exe.startswith('flatpak:'):
        return [exe, *args]
    opts = [f'--filesystem={path}' + (':ro' if mode == 'ro' else '')
            for path, mode in dict.fromkeys((str(p), m) for p, m in grants)]
    if exe == EXECUTABLE:
        opts += [f'--env=rd_shared_libs={_COMPONENTS}/shared-libs',
                 f'--command={_COMPONENTS}/dolphin/{_LAUNCHER}']
    return ['flatpak', 'run', *opts, exe.split(':', 1)[1], *args]
