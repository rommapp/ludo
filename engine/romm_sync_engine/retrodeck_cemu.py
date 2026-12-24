"""Wii U on RetroDECK: its own standalone Cemu.

Used when the user has no Cemu of their own. It is the same emulator, with its
settings in RetroDECK's sandbox (cemu_saves.install_for finds them there) and
its console drive in RetroDECK's BIOS folder, so everything Ludo does for Cemu
applies. Only the way it is started differs.
"""
from pathlib import Path

from .retrodeck_xemu import APP_ID, EXECUTABLE, component

BINARY = 'Cemu_relwithdebinfo'
_COMPONENTS = '/app/retrodeck/components'


def bundled(home=None):
    """(executable, label), or None. A RetroDECK never opened doesn't count:
    without its settings Cemu would stop at its first-run setup, and keep saves
    where RetroDECK doesn't look."""
    settings = Path(home or Path.home()) / '.var/app' / APP_ID / 'config/Cemu/settings.xml'
    if settings.is_file() and component('cemu', home, BINARY):
        return EXECUTABLE, 'Cemu (RetroDECK)'
    return None


def run_options():
    """What `flatpak run` needs to start Cemu instead of RetroDECK."""
    libs = f'{_COMPONENTS}/shared-libs'
    return [f'--env=LD_LIBRARY_PATH={libs}:{libs}/org.freedesktop.Platform/24.08',
            f'--command={_COMPONENTS}/cemu/bin/{BINARY}']
