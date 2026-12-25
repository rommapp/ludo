"""Standalone RPCS3 as an optional emulator for PS3 games.

The libretro core stays the default. The standalone runs the same games more
smoothly on a Steam Deck, so a user can pin it for the PlayStation 3, as
pcsx2_standalone does for the PS2: 'standalone:rpcs3' in [CoreOverrides].
Without RetroArch it is the one that plays them.

Its settings are never written. Where it keeps its drives is read from its own
vfs.yml each time, as the user (or EmuDeck) may have moved them.
"""
import os
import re
import subprocess
from pathlib import Path

from . import emulator_build, rpcs3_common

KEY = 'rpcs3'
FLATPAK_ID = 'net.rpcs3.RPCS3'
FLATPAK_CONFIG = Path(f'~/.var/app/{FLATPAK_ID}/config/rpcs3')

# The first RPCS3 that installs packages with --headless, for messages;
# usable() looks for a text only those builds have.
MIN_VERSION = 'v0.0.40-19401'
_HEADLESS_INSTALL = b'Cannot install invalid package'


def covers(platform_name, platform_slug=None):
    """True when this platform is the PlayStation 3 ('cps3' is an arcade board)."""
    hay = ' '.join(str(x or '').lower() for x in (platform_name, platform_slug))
    return bool(re.search(r'(?<![a-z0-9])(playstation[ -]?3|ps3)(?![a-z0-9])', hay))


def usable(executable):
    """True when the RPCS3 at ``executable`` (a path or 'flatpak:<id>') can
    install updates and DLC without a window."""
    exe = str(executable)
    binary = (emulator_build.flatpak_binary(exe.split(':', 1)[1], 'rpcs3')
              if exe.startswith('flatpak:') else Path(os.path.realpath(exe)))
    return emulator_build.holds(binary, 'rpcs3', _HEADLESS_INSTALL, MIN_VERSION)


# The shape of pcsx2_standalone.SPEC.
SPEC = {
    'name': 'RPCS3',
    'platforms': ('playstation 3', 'playstation-3', 'playstation3', 'ps3'),
    'covers': covers,
    'usable': usable,
    'min_version': MIN_VERSION,
    'flatpak_id': FLATPAK_ID,
    # EmuDeck installs ~/Applications/rpcs3.AppImage; upstream ships
    # rpcs3-v<ver>_linux64.AppImage.
    'binaries': ('rpcs3',),
    'args': ('--no-gui', '--fullscreen'),
}


def specs():
    return {KEY: SPEC}


def flatpak_id(executable):
    """The app id of an RPCS3 that is a flatpak, or ''."""
    exe = str(executable)
    return exe.split(':', 1)[1] if exe.startswith('flatpak:') else ''


def is_portable(executable):
    """Does this RPCS3 keep its settings in a folder beside it?"""
    return (Path(os.path.realpath(executable)).parent / 'portable').is_dir()


def config_dir(executable):
    """The settings folder of the RPCS3 at ``executable``, existing or not.

    As fs::get_config_dir finds it: a portable/ folder beside the program (or
    the AppImage), else $XDG_CONFIG_HOME/rpcs3. The Flathub build keeps it
    inside its sandbox.
    """
    exe = str(executable)
    if exe.startswith('flatpak:'):
        return FLATPAK_CONFIG.expanduser()
    if is_portable(exe):
        return Path(os.path.realpath(exe)).parent / 'portable'
    xdg = os.environ.get('XDG_CONFIG_HOME')
    base = Path(xdg) if xdg and os.path.isabs(xdg) else Path.home() / '.config'
    return base / 'rpcs3'


def dev_hdd0(executable):
    """The emulated hard drive the RPCS3 at ``executable`` uses, existing or not."""
    return rpcs3_common.drive(config_dir(executable), 'dev_hdd0')


def argv(executable, args, grants=(), env=()):
    """The command that runs this RPCS3 with ``args``.

    ``grants`` is ((path, 'ro'|'rw'), ...), for a flatpak's sandbox and this
    run only; ``env`` is ((name, value), ...).
    """
    exe = str(executable)
    setting = [f'{name}={value}' for name, value in env]
    if exe.startswith('flatpak:'):
        # Inside, as flatpak sets the XDG folders itself after --env.
        return (['flatpak', 'run', *(['--command=env'] if env else [])]
                + [f'--filesystem={path}' + (':ro' if mode == 'ro' else '')
                   for path, mode in grants]
                + [exe.split(':', 1)[1], *([*setting, 'rpcs3'] if env else []), *args])
    return [*(['env', *setting] if env else []), exe, *args]


def command(executable, target):
    """argv that boots ``target``: a disc image, or a dump's folder."""
    target = Path(target)
    # The drive too: vfs.yml, or a link, can put it anywhere.
    drive = Path(os.path.realpath(dev_hdd0(executable)))
    return argv(executable, [*SPEC['args'], str(target)],
                [(target if target.is_dir() else target.parent, 'ro'), (drive, 'rw')])


def prepare(executable, bios_dir, run=subprocess.run, env=None):
    """Install the PS3 firmware if it isn't yet. An error message, or None."""
    return rpcs3_common.install_firmware(
        rpcs3_common.drive(config_dir(executable), 'dev_flash'), bios_dir,
        lambda folder, args: argv(executable, args, [(folder, 'ro')]), run, env)
