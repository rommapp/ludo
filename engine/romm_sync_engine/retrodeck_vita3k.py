"""PS Vita on RetroDECK: its own standalone Vita3K.

As with PS3 (retrodeck_rpcs3): RetroDECK has no vita3k core, but it carries the
emulator itself. Unlike the core, that one only starts games installed on its
own drive, so a game is installed there the first time it is played.
"""
import os
import re
import shutil
import zipfile
from pathlib import Path

from .retrodeck_xemu import APP_ID, EXECUTABLE, component  # noqa: F401
from .vita_games import SLUGS

FIRMWARE = ('PSVUPDAT.PUP', 'PSP2UPDAT.PUP')
PKG_MESSAGE = ('PS Vita .pkg games have to be installed in Vita3K first, '
               'which Ludo cannot do yet')
_COMPONENTS = '/app/retrodeck/components'
_PLATFORMS = SLUGS + ('playstation vita', 'sony playstation vita', 'ps vita',
                      'sony - playstation vita')
# The console's own firmware is the one file over this size (127 MB); the font
# package is 54 MB. Their names on RomM can be anything.
_MAIN_SIZE = 100 * 1024 * 1024
# Where Ludo notes which games it installed itself, below Vita3K's data folder.
_NOTES = 'ludo'

# Installs what is missing, then starts the game. It runs inside the launch, not
# before it: Vita3K needs a screen even to install, and the plugin has none.
#
# Given a package, this Vita3K installs it and stops at its own library, so it
# is closed once it says it is done, by force: it ignores a plain kill. "--"
# because it takes a path that starts with "/" for an option. If the install
# fails, its window stays open with the reason in its log.
_SETUP = r'''
v=$1 id=$2 data=$3 src=$4; shift 4
for pup; do "$v" --firmware "$pup"; done
if [ -n "$src" ]; then
  note=$data/%s/$id
  mkdir -p "${note%%/*}" && echo installing >"$note"
  coproc V { exec "$v" -- "$src" 2>&1; }
  pid=$V_PID out=${V[0]} done=
  while read -r line <&"$out"; do
    case $line in
      *"[$id] installed successfully"*) done=1;;
      *"will auto-boot"*|*"Loaded stylesheet"*) break;;
    esac
  done
  if [ -z "$done" ] || [ ! -f "$data/ux0/app/$id/eboot.bin" ]; then
    cat <&"$out" >/dev/null; exit 1
  fi
  sleep 1; kill -9 "$pid"; wait "$pid" 2>/dev/null
  echo installed >"$note"
fi
exec "$v" -r "$id"
''' % _NOTES


def covers(platform_name, platform_slug=None):
    return any(str(x or '').strip().lower() in _PLATFORMS
               for x in (platform_slug, platform_name))


def installed(home=None):
    return component('vita3k', home, 'Vita3K') is not None


def data_dir(home=None):
    """The folder with Vita3K's drives (``ux0``), or None before setup."""
    home = Path(home or Path.home())
    try:
        text = (home / '.var/app' / APP_ID / 'config/Vita3K/config.yml').read_text(
            encoding='utf-8', errors='replace')
    except OSError:
        return None
    m = re.search(r'^pref-path:[ \t]*(.*?)[ \t]*$', text, re.M)
    value = m.group(1).strip('"\'') if m else ''
    return Path(value) if value.startswith('/') else None


def _has(folder):
    try:
        return any(Path(folder).iterdir())
    except OSError:
        return False


def _firmware_to_install(data, bios_dir):
    """The .pup files still to install, the console's own last; None if it is
    needed and not here."""
    main, fonts = _has(data / 'vs0'), _has(data / 'sa0')
    if main and fonts:
        return []
    found = []
    for folder in ((Path(bios_dir) / 'vita3k', Path(bios_dir)) if bios_dir else ()):
        try:
            # Beside other consoles' firmware only Sony's own names will do.
            found += [f for f in folder.iterdir()
                      if f.suffix.lower() == '.pup' and f.is_file()
                      and (folder.name == 'vita3k' or f.name.upper() in FIRMWARE)]
        except OSError:
            continue
    sizes = {f: f.stat().st_size for f in found}
    wanted = sorted((f for f in found if not (main if sizes[f] > _MAIN_SIZE else fonts)),
                    key=sizes.get)
    if not main and not any(sizes[f] > _MAIN_SIZE for f in wanted):
        return None
    return wanted


def _note(data, title_id):
    return Path(data) / _NOTES / title_id


def game_installed(data, title_id):
    """Is the game on Vita3K's drive, whole? Installed by hand counts too."""
    if not (Path(data) / 'ux0/app' / title_id / 'eboot.bin').is_file():
        return False
    try:
        return _note(data, title_id).read_text().strip() == 'installed'
    except OSError:
        return True


def remove_installed(data, title_id):
    """Delete the copy Ludo installed, never one the player did. True if gone."""
    note = _note(data, title_id)
    if not re.fullmatch(r'[A-Z0-9]{9}', title_id) or not note.is_file():
        return False
    app = Path(data) / 'ux0/app' / title_id
    if app.is_dir() and not app.is_symlink():
        shutil.rmtree(app)
    note.unlink()
    return True


def _size(source):
    if source.is_dir():
        return sum(os.path.getsize(os.path.join(root, f))
                   for root, _dirs, files in os.walk(source) for f in files)
    with zipfile.ZipFile(source) as z:
        return sum(i.file_size for i in z.infolist())


def _escaped(path):
    """A path as flatpak's --filesystem wants it: ":" starts an option there."""
    return str(path).replace('\\', '\\\\').replace(':', '\\:')


def command(source, title_id, bios_dir, home=None):
    """(argv that starts the game, None), or (None, why it cannot).

    ``source``: the game's package, or the folder of an unpacked one.
    """
    source = Path(source)
    if source.suffix.lower() == '.pkg':
        return None, PKG_MESSAGE
    data = data_dir(home)
    if data is None:
        return None, 'Open RetroDECK once so it can set up its PS Vita emulator, then try again.'
    if not title_id:
        return None, 'This file does not look like a PS Vita game'
    pups = _firmware_to_install(data, bios_dir)
    if pups is None:
        return None, f"PS Vita games need firmware files that aren't here: {' and '.join(FIRMWARE)}"
    install = not game_installed(data, title_id)
    if install:
        try:
            need, free = _size(source), shutil.disk_usage(data).free
        except (OSError, zipfile.BadZipFile) as e:
            return None, f'The game could not be read: {e}'
        if need > free:
            return None, (f'Not enough space to install this game: it needs {need / 1e9:.1f} GB, '
                          f'{free / 1e9:.1f} GB free')
    binary = f'{_COMPONENTS}/vita3k/bin/Vita3K'
    argv = ['flatpak', 'run', f'--env=LD_LIBRARY_PATH={_COMPONENTS}/shared-libs']
    if not pups and not install:
        return argv + [f'--command={binary}', APP_ID, '-r', title_id], None
    # Only the files themselves: a read-only folder with Vita3K's own data
    # somewhere below it would make that read-only too.
    grants = ([source] if install else []) + pups
    return (argv + [f'--filesystem={_escaped(g)}:ro' for g in grants]
            + ['--command=bash', APP_ID, '-c', _SETUP, 'ludo', binary, title_id,
               str(data), str(source) if install else '', *map(str, pups)]), None


def is_running():
    """Is a standalone Vita3K running?"""
    try:
        import psutil
    except ImportError:
        return False
    for proc in psutil.process_iter(['name']):
        try:
            if (proc.info['name'] or '').lower() == 'vita3k':
                return True
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue
    return False
