"""PlayStation 3 on RetroDECK: its own standalone RPCS3.

As with Xbox (retrodeck_xemu): RetroDECK's core set is fixed and has no rpcs3
core, but it carries the emulator itself.
"""
import re
import subprocess
from pathlib import Path

from . import rpcs3_common
from .retrodeck_xemu import APP_ID, EXECUTABLE, component  # noqa: F401

_IN_SANDBOX = '/app/retrodeck/components/rpcs3'
_PLATFORMS = ('ps3', 'playstation 3', 'sony playstation 3', 'sony - playstation 3')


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


def prepare(bios_dir, home=None, run=subprocess.run, env=None):
    """Install the PS3 firmware if it isn't yet. An error message, or None."""
    data = data_dir(home)
    if data is None:
        return 'Open RetroDECK once so it can set up its PS3 emulator, then try again.'
    return rpcs3_common.install_firmware(
        data / 'dev_flash', bios_dir, lambda folder, args: _argv([folder], args), run, env)
