"""PlayStation 3 games: what to start, and where RPCS3 keeps their saves.

A PS3 game is a disc image, or a folder: a disc dump (``PS3_DISC.SFB`` beside
``PS3_GAME/``) or an installed title (``PARAM.SFO`` beside ``USRDIR/``). RPCS3
keeps a game's saves as folders named after its title id, below the one user it
creates, in the libretro core's tree and in standalone RPCS3's alike. Sigil's
``rpcs3`` layout packs them as one zip with those folders at its root, which is
what Argosy uploads.
"""
import os
from pathlib import Path

from . import proc_watch, retrodeck_rpcs3

SLUGS = ('ps3', 'playstation-3', 'playstation3', 'sony-playstation-3')
EMULATOR = 'rpcs3'
LAYOUT = 'rpcs3'
CORE = 'rpcs3'
# RPCS3's only user unless the player adds another in standalone RPCS3.
USER = '00000001'
# The libretro core's tree, below RetroArch's system directory.
CORE_DIR = 'rpcs3'

PKG_MESSAGE = 'PS3 .pkg games have to be installed first, which Ludo cannot do yet'


def is_ps3(slug):
    return str(slug or '').strip().lower() in SLUGS


def _walk(folder):
    """Every file below ``folder``, the shallowest first."""
    found = []
    for root, dirs, files in os.walk(folder):
        dirs.sort()
        depth = len(Path(root).relative_to(folder).parts)
        found.extend((depth, Path(root) / f) for f in sorted(files))
    found.sort(key=lambda x: x[0])
    return [p for _, p in found]


def resolve_rom(rom_path):
    """The file to start for a PS3 game, or None.

    A file is returned as it is. In a folder: the disc image, else the file
    that marks a dump, else a .pkg, so the caller can say why it won't start.
    """
    path = Path(rom_path)
    if not path.is_dir():
        return path
    files = _walk(path)

    def largest_iso(candidates):
        isos = [f for f in candidates if f.suffix.lower() == '.iso']
        return max(isos, key=lambda f: f.stat().st_size, default=None)

    top = largest_iso(f for f in files if f.parent == path)
    if top:
        return top
    for f in files:
        if f.name.upper() == 'PS3_DISC.SFB':
            return f
    for f in files:
        # An update or DLC inside the dump has its own PARAM.SFO, but deeper.
        if f.name.upper() == 'PARAM.SFO' and (f.parent.name.upper() == 'PS3_GAME'
                                              or (f.parent / 'USRDIR').is_dir()):
            return f
    for f in files:
        if f.name.upper() == 'EBOOT.BIN':
            return f
    return (largest_iso(files)
            or next((f for f in files if f.suffix.lower() == '.pkg'), None))


def game_root(rom_path):
    """What identifies the game: its disc image, or the folder of its dump."""
    target = resolve_rom(rom_path)
    if target is None:
        return None
    name, parent = target.name.upper(), target.parent
    if name == 'PS3_DISC.SFB':
        return parent
    if name == 'EBOOT.BIN' and parent.name.upper() == 'USRDIR':
        parent = parent.parent
    elif name != 'PARAM.SFO':
        return target
    return parent.parent if parent.name.upper() == 'PS3_GAME' else parent


def save_bases(system_dir, has_core, home=None):
    """The folders holding a ``dev_hdd0`` here: the core's, then RetroDECK's."""
    bases = []
    if system_dir:
        core = Path(system_dir) / CORE_DIR
        if has_core or (core / 'dev_hdd0').is_dir():
            bases.append(core)
    if retrodeck_rpcs3.installed(home):
        data = retrodeck_rpcs3.data_dir(home)
        if data and data not in bases:
            bases.append(data)
    return bases


def save_folders(base, title_id):
    """This game's save folders under one base."""
    savedata = Path(base) / 'dev_hdd0' / 'home' / USER / 'savedata'
    try:
        return sorted(p for p in savedata.iterdir()
                      if p.is_dir() and p.name.upper().startswith(title_id.upper()))
    except OSError:
        return []


def is_running():
    """Is a standalone RPCS3 running a game, or showing its window?"""
    try:
        import psutil
    except ImportError:
        return False
    for proc in psutil.process_iter(['pid', 'name', 'cmdline', 'status']):
        try:
            info = proc.info
            if info['status'] not in ('zombie', 'dead') and proc_watch.is_rpcs3(
                    info['name'] or '', info['cmdline'] or [],
                    proc_watch.read_exe(info['pid'])):
                return True
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue
    return False
