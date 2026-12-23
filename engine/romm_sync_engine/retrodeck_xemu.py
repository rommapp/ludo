"""Original Xbox on RetroDECK: its own standalone xemu.

RetroDECK's core set is fixed and has no xemu core, but it carries the
emulator itself and starts Xbox games with it. Ludo runs that binary directly,
as it runs RetroDECK's RetroArch, so the game opens without the frontend.
"""
import re
import shutil
from pathlib import Path

APP_ID = 'net.retrodeck.retrodeck'
EXECUTABLE = f'flatpak:{APP_ID}'
_COMPONENTS = '/app/retrodeck/components'
_PLATFORMS = ('xbox', 'microsoft xbox', 'microsoft - xbox')


def covers(platform_name, platform_slug=None):
    """Is this the original Xbox? Exact names: the later consoles contain it."""
    return any(str(x or '').strip().lower() in _PLATFORMS
               for x in (platform_slug, platform_name))


def component(name, home=None, binary=None):
    """One RetroDECK emulator's folder as seen from outside the flatpak, or None.

    ``binary``: its program's name in bin/, when that isn't the folder's."""
    home = Path(home or Path.home())
    rel = f'app/{APP_ID}/current/active/files/retrodeck/components/{name}'
    for root in (home / '.local/share/flatpak', Path('/var/lib/flatpak'),
                 Path('/run/host/var/lib/flatpak')):
        if (root / rel / 'bin' / (binary or name)).is_file():
            return root / rel
    return None


def installed(home=None):
    return component('xemu', home) is not None


def command(rom_path):
    """argv that boots ``rom_path``."""
    # The libraries xemu shares with RetroDECK's other emulators are off the
    # default path; RetroDECK's own launcher adds the same folder.
    return ['flatpak', 'run',
            f'--env=LD_LIBRARY_PATH={_COMPONENTS}/shared-libs',
            f'--filesystem={Path(rom_path).parent}:ro',
            f'--command={_COMPONENTS}/xemu/bin/xemu', APP_ID,
            '-full-screen', '-dvd_path', str(rom_path)]


def prepare(home=None):
    """Put the files xemu's settings name in place. An error message, or None.

    RetroDECK points xemu at ``Complex.bin``, while the file is commonly called
    ``Complex_4627.bin`` and that is the name RomM serves. It is copied to the
    name xemu opens, never over an existing file.
    """
    home = Path(home or Path.home())
    data = home / '.var/app' / APP_ID
    text = None
    for rel in ('config/xemu/xemu.toml', 'data/xemu/xemu/xemu.toml'):
        try:
            text = (data / rel).read_text(encoding='utf-8', errors='replace')
            break
        except OSError:
            continue
    if text is None:
        return 'Open RetroDECK once so it can set up its Xbox emulator, then try again.'

    def setting(key):
        m = re.search(rf'''^\s*{key}\s*=\s*(?:'([^']*)'|"([^"]*)")''', text, re.M)
        value = (m.group(1) or m.group(2) or '') if m else ''
        return Path(value) if value else None

    missing = []
    for key, prefix, label in (('bootrom_path', 'mcpx', 'mcpx_1.0.bin'),
                               ('flashrom_path', 'complex', 'Complex_4627.bin')):
        path = setting(key)
        if path is None or not (path.is_file() or _adopt(path, prefix)):
            missing.append(label)
    if missing:
        return f"Xbox games need BIOS files that aren't here: {', '.join(missing)}"

    eeprom, hdd = setting('eeprom_path'), setting('hdd_path')
    if eeprom:
        eeprom.parent.mkdir(parents=True, exist_ok=True)   # xemu makes the file
    if hdd and not hdd.is_file():
        blank = component('xemu', home)
        blank = blank / 'rd_extras' / 'xbox_hdd.qcow2' if blank else None
        if blank and blank.is_file():
            hdd.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(blank, hdd)
    return None


def _adopt(path, prefix):
    """Copy the same BIOS under another name beside ``path`` to ``path``."""
    try:
        found = sorted(p for p in path.parent.iterdir()
                       if p.is_file() and p.suffix.lower() == '.bin'
                       and p.name.lower().startswith(prefix))
        if not found:
            return False
        shutil.copyfile(found[0], path)
        return True
    except OSError:
        return False
