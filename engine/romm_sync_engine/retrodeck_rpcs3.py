"""PlayStation 3 on RetroDECK: its own standalone RPCS3.

As with Xbox (retrodeck_xemu): RetroDECK's core set is fixed and has no rpcs3
core, but it carries the emulator itself.
"""
import re
import subprocess
import threading
from pathlib import Path

from .retrodeck_xemu import APP_ID, EXECUTABLE, component  # noqa: F401

FIRMWARE = 'PS3UPDAT.PUP'
_IN_SANDBOX = '/app/retrodeck/components/rpcs3'
_PLATFORMS = ('ps3', 'playstation 3', 'sony playstation 3', 'sony - playstation 3')

# Set while the firmware installs: that is RPCS3 running, but not a game.
installing = threading.Event()


def covers(platform_name, platform_slug=None):
    return any(str(x or '').strip().lower() in _PLATFORMS
               for x in (platform_slug, platform_name))


def installed(home=None):
    return component('rpcs3', home) is not None


def data_dir(home=None):
    """The folder RetroDECK's RPCS3 keeps its drives in, or None before setup."""
    home = Path(home or Path.home())
    try:
        text = (home / '.var/app' / APP_ID / 'config/rpcs3/vfs.yml').read_text(
            encoding='utf-8', errors='replace')
    except OSError:
        return None
    m = re.search(r'^\$\(EmulatorDir\):[ \t]*(.*?)[ \t]*$', text, re.M)
    value = m.group(1).strip('"\'') if m else ''
    return Path(value) if value else None


def _argv(grants, args):
    # What RetroDECK's own launcher sets up around the binary.
    return (['flatpak', 'run', f'--env=LD_LIBRARY_PATH={_IN_SANDBOX}/lib',
             '--unset-env=FLATPAK_ID']
            + [f'--filesystem={g}:ro' for g in grants]
            + [f'--command={_IN_SANDBOX}/bin/rpcs3', APP_ID] + args)


# The only pad name RetroDECK's RPCS3 answers to, followed by a player number.
_PAD = 'Steam Deck Controller'


def _pad_names(home=None):
    """A controller list for SDL that uses the name RPCS3 is set up for, or None.

    Steam gives its pads the real controller's name, translated ("Controller
    Steam Deck" in Italian), and RetroDECK's setup only knows the English name
    of the Deck's own. Anything else leaves the game without controls.
    """
    home = Path(home or Path.home())
    data = home / '.var/app' / APP_ID
    try:
        setup = (data / 'config/rpcs3/input_configs/global/Default.yml').read_text(
            encoding='utf-8', errors='replace')
        if not re.search(rf'^\s*Device: "?{_PAD} 1"?\s*$', setup, re.M):
            return None   # set up by hand for another controller
        names = data / 'cache/ludo-rpcs3-pads.txt'
        names.parent.mkdir(parents=True, exist_ok=True)
        # SDL ignores the name of a slot without a handle.
        names.write_text(''.join(
            f'[slot {n}]\nname={_PAD}\nVID=0x28de\nPID=0x1205\n'
            f'handle={n + 1:#018x}\ntype=steam\n'
            for n in range(8)))
        return names
    except OSError:
        return None


def command(target, home=None):
    """argv that boots ``target``: a disc image, or a dump's folder."""
    target = Path(target)
    cmd = _argv([target if target.is_dir() else target.parent],
                ['--no-gui', '--fullscreen', str(target)])
    pads = _pad_names(home)
    if pads:
        cmd.insert(2, f'--env=SteamVirtualGamepadInfo={pads}')
    return cmd


def firmware_installed(data):
    return (Path(data) / 'dev_flash/vsh/etc/version.txt').is_file()


def prepare(bios_dir, home=None, run=subprocess.run, env=None):
    """Install the PS3 firmware if it isn't yet. An error message, or None."""
    data = data_dir(home)
    if data is None:
        return 'Open RetroDECK once so it can set up its PS3 emulator, then try again.'
    if firmware_installed(data):
        return None
    pup = _find_firmware(bios_dir)
    if pup is None:
        return f"PS3 games need a firmware file that isn't here: {FIRMWARE}"
    installing.set()
    try:
        # Headless is the one mode that asks nothing. Its exit code says
        # nothing either: RPCS3 aborts while closing after a good install.
        run(_argv([pup.parent], ['--headless', '--installfw', str(pup)]),
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, timeout=300, env=env)
    except subprocess.TimeoutExpired:
        # Half an install must not pass for a whole one next time.
        (data / 'dev_flash/vsh/etc/version.txt').unlink(missing_ok=True)
    except OSError:
        pass
    finally:
        installing.clear()
    if not firmware_installed(data):
        return f'The PS3 firmware could not be installed. Check {FIRMWARE} and try again.'
    return None


def _find_firmware(bios_dir):
    if not bios_dir:
        return None
    for folder in (Path(bios_dir), Path(bios_dir) / 'rpcs3'):
        try:
            for f in sorted(folder.iterdir()):
                if f.name.upper() == FIRMWARE and f.is_file():
                    return f
        except OSError:
            continue
    return None
