"""PlayStation Vita games: what to start, and where Vita3K keeps their saves.

A Vita game is an archive the core opens itself (.vpk, or a .zip of an
installed title), or a folder with the title's ``eboot.bin`` beside
``sce_sys/``. Its save is one folder named exactly after its title id, below
``ux0/user/00/savedata``. Sigil's ``vita3k`` layout packs that folder as one
zip, which is what Argosy uploads.
"""
import logging
import os
from pathlib import Path

SLUGS = ('psvita', 'vita', 'ps-vita', 'playstation-vita')
EMULATOR = 'vita3k'
LAYOUT = 'vita3k'
CORE = 'vita3k'
# The core only ever uses the first user.
USER = '00'
# The folder the core keeps its drives in, below RetroArch's save directory
# (not the system directory, which only holds the firmware).
CORE_DIR = 'vita3k'

# What a packaged game comes as.
_PACKAGES = ('.vpk', '.pkg', '.zip')
# RomM's folders for what is not the game itself.
_EXTRAS = ('update', 'updates', 'patch', 'dlc', 'addcont')


def is_vita(slug):
    return str(slug or '').strip().lower() in SLUGS


def _programs(names):
    """Those of ``names`` (relative, with /) that start a game, best first."""
    found = []
    for name in names:
        parts = [p for p in name.replace('\\', '/').split('/') if p]
        if parts and parts[-1].lower() == 'eboot.bin':
            extra = any(p.lower() in _EXTRAS for p in parts[:-1])
            found.append((extra, len(parts), name))
    return [n for _, _, n in sorted(found)]


def stays_zipped(archive, names):
    """Can the core open this archive as it is?

    A .zip or .vpk of the game itself, yes. Not a .7z, and not a .zip that only
    wraps a package.
    """
    if Path(archive).suffix.lower() == '.7z':
        return False
    return bool(_programs(names)) or not any(
        Path(n).suffix.lower() in _PACKAGES for n in names)


def resolve_rom(rom_path):
    """The file to start for a Vita game, or None.

    A file is returned as it is. In a folder: the program of an unpacked game,
    else the largest package that is not an update or DLC.
    """
    path = Path(rom_path)
    if not path.is_dir():
        return path
    files = sorted(Path(root) / f for root, _dirs, names in os.walk(path) for f in names)
    by_name = {f.relative_to(path).as_posix(): f for f in files}
    programs = _programs(by_name)
    packages = [f for name, f in by_name.items() if f.suffix.lower() in _PACKAGES
                and not any(p.lower() in _EXTRAS for p in name.split('/')[:-1])]
    if programs and not any(p.lower() in _EXTRAS for p in programs[0].split('/')[:-1]):
        return by_name[programs[0]]
    return max(packages, key=lambda f: f.stat().st_size, default=None)


def game_source(rom_path):
    """What identifies the game: its package, or the folder of its program."""
    target = resolve_rom(rom_path)
    if target is None:
        return None
    return target.parent if target.name.lower() == 'eboot.bin' else target


def title_id(source):
    """The game's title id, read from its ``param.sfo``, or ''."""
    from . import sigil_saves, title_ids
    try:
        result = title_ids._Sigil.get().extract(source, platform='psvita')
        return sigil_saves.Game.from_result('psvita', result).title_id.upper()
    except Exception as e:
        logging.warning(f'could not read the title id of {source}: {e}')
        return ''


def savedata_dir(base):
    return Path(base) / 'ux0' / 'user' / USER / 'savedata'


def save_folder(base, title_id):
    """This game's save folder under one base, or None."""
    try:
        return next((p for p in sorted(savedata_dir(base).iterdir())
                     if p.is_dir() and p.name.upper() == title_id.upper()
                     and any(f.is_file() for f in p.rglob('*'))), None)
    except OSError:
        return None
