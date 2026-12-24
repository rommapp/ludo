"""What an installed emulator build can do, read from its binary.

Ludo needs options that only recent builds have (PCSX2's -gamecfg, RPCS3's
headless package install), and an AppImage or a PATH build doesn't tell its
version. Every build that has the option holds a text of its own in the binary,
and none before does. The binary is read, not run: the emulators need a display
even for -help, which Ludo's backend may not have.
"""
import logging
import os
import subprocess
import tempfile
from pathlib import Path

log = logging.getLogger(__name__)

# Where flatpak deploys apps: user, system, and system seen from a container.
_FLATPAK_ROOTS = ('~/.local/share/flatpak', '/var/lib/flatpak',
                  '/run/host/var/lib/flatpak')
# (path, mtime, size, text) of a build -> whether it holds the text. The core
# page and every status fetch ask, and an AppImage takes a fraction of a second.
_answers = {}


def _file_holds(path, text):
    """Whether the file at ``path`` holds ``text``; None if unreadable."""
    tail = b''
    try:
        with open(path, 'rb') as f:
            while block := f.read(1 << 20):
                block = tail + block
                if text in block:
                    return True
                tail = block[-len(text):]
    except OSError as e:
        log.warning("could not read %s: %s", path, e)
        return None
    return False


def is_appimage(path):
    """A type 2 AppImage: an ELF whose header carries 'AI' 0x02 at offset 8."""
    try:
        with open(path, 'rb') as f:
            head = f.read(11)
    except OSError:
        return False
    return head[:4] == b'\x7fELF' and head[8:] == b'AI\x02'


def _appimage_holds(appimage, program, text):
    """_file_holds for ``program`` inside an AppImage.

    The AppImage's own runtime extracts that one file, without starting the
    emulator. It must not inherit the libraries of the bundle Ludo itself may
    run from.
    """
    env = {k: v for k, v in os.environ.items()
           if k not in ('LD_LIBRARY_PATH', 'LD_PRELOAD')}
    try:
        with tempfile.TemporaryDirectory(prefix='ludo-build-') as tmp:
            subprocess.run([str(appimage), '--appimage-extract', f'usr/bin/{program}'],
                           cwd=tmp, env=env, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=30, check=True)
            return _file_holds(Path(tmp, 'squashfs-root', 'usr', 'bin', program), text)
    except (OSError, subprocess.SubprocessError) as e:
        log.warning("could not look inside %s: %s", appimage, e)
        return None


def flatpak_binary(app_id, program):
    """``program`` in an installed flatpak, as seen from outside it, or None."""
    for root in _FLATPAK_ROOTS:
        # current/active links to the deployed commit, so an update to the
        # flatpak changes the resolved path.
        binary = (Path(root).expanduser() / 'app' / app_id
                  / 'current' / 'active' / 'files' / 'bin' / program)
        if binary.is_file():
            return Path(os.path.realpath(binary))
    return None


def holds(binary, program, text, min_version):
    """True when the build at ``binary`` (its file, or None) holds ``text``.

    ``program`` is the emulator's binary inside an AppImage. A build that can't
    be read counts as one without it, for this time only. ``min_version`` is
    the first that holds it, for the log.
    """
    try:
        st = binary.stat() if binary else None
    except OSError:
        st = None
    if not st:
        return False
    build = (str(binary), st.st_mtime_ns, st.st_size, text)
    if build not in _answers:
        has = (_appimage_holds(binary, program, text) if is_appimage(binary)
               else _file_holds(binary, text))
        if has is None:
            return False        # not an answer: ask again next time
        _answers[build] = has
        if not has:
            log.warning("%s is too old, it needs %s or later", binary, min_version)
    return _answers[build]
