"""Decky Loader entry point for Ludo.

Decky loads this file, looks for a class literally named ``Plugin``, and binds
its public coroutine methods to the frontend's `callable` IPC. That naming
requirement is the only reason this file exists: the actual backend is
``ludo_app.backend.LudoBackend``, shared byte-for-byte with the desktop shell.

What belongs here is Deck-and-Decky-only bootstrap — making the vendored
py_modules importable, coaxing the bundled Pillow wheel into loading, and
describing this deployment (version, release asset, download directory) as a
HostProfile. Everything else belongs in the backend.
"""
import ctypes
import logging
import os
import platform
import sys
from pathlib import Path

HERE = Path(__file__).parent

# The engine reports with print() (its ⏭️ / ⚠️ / ❌ lines: a platform
# abandoned mid-walk, a save left alone), which Decky captures through a
# pipe, where Python buffers stdout in blocks: the line that explains a
# problem reached the loader's log minutes late, or never, when the plugin
# died with the buffer unflushed. Line by line, as on a terminal.
try:
    sys.stdout.reconfigure(line_buffering=True)
except (AttributeError, ValueError, OSError):
    pass

# What the loader's process had imported before this plugin: its own doing,
# not ours. See _log_modules_outside_decky.
_PRELOADED = frozenset(sys.modules)

# Add py_modules to path so the vendored engine and backend are importable.
# decky-build.sh dereferences the dev symlinks in there when packaging the zip,
# so on-device these are real directories.
sys.path.insert(0, str(HERE / "py_modules"))

# Packages with compiled extensions are vendored once per architecture, under
# py_modules/_native/<arch>/ (see decky-build.sh). The arch that matters is that
# of the Python running this file — Decky's own — so ask the interpreter.
_ARCH = {"amd64": "x86_64", "arm64": "aarch64"}.get(
    platform.machine().lower(), platform.machine().lower())
_native = HERE / "py_modules" / "_native" / _ARCH
if _native.is_dir():
    sys.path.insert(0, str(_native))
else:
    # The engine imports psutil at module scope, so this is fatal in effect;
    # say why while it is still easy to see.
    logging.error(f"Ludo has no native modules for {_ARCH}; looked in {_native}")

# Preload Pillow's bundled shared libraries. Decky Loader is a PyInstaller
# AppImage running its own Python, and the .so files in the vendored wheel
# can't find their dependencies unless we open them first. Must happen before
# anything imports PIL — which the backend does at module level.
_pillow_libs = _native / "pillow.libs"
if _pillow_libs.exists():
    try:
        for _lib in sorted(_pillow_libs.glob("*.so*")):
            try:
                ctypes.CDLL(str(_lib))
                logging.debug(f"[PIL] Preloaded library: {_lib.name}")
            except Exception as e:
                logging.debug(f"[PIL] Could not preload {_lib.name}: {e}")
    except Exception as e:
        logging.warning(f"[PIL] Error preloading pillow libraries: {e}")

# The backend's own imports pull requests in before any engine module runs,
# so what must not be reached for from the OS's Python is settled here.
from romm_sync_engine import shell  # noqa: E402  (pure Python)

shell.shun_os_modules()

from ludo_app.backend import LudoBackend  # noqa: E402  (bootstrap must precede)
from ludo_app.host import HostProfile, read_package_version  # noqa: E402

# Says which tree loads, now that the backend's import has opened debug.log:
# anything logged before it only reaches the loader's own plugin log. On a
# native aarch64 Decky the x86_64 tree fails with "cannot open shared object
# file", and debug.log is where that shows.
if _native.is_dir():
    logging.info(f"native modules for {_ARCH} from {_native}")


def _log_modules_outside_decky():
    """Name every module read from outside Decky's own Python and this plugin.

    Decky Loader's PyInstaller bundle holds only the standard library its own
    code uses, and appends the OS's Python paths to sys.path for the rest. A
    module found there belongs to whatever Python the OS ships -- 3.15 on
    Fedora 45, whose sources use syntax Decky's 3.14 refuses -- so the engine
    imports nothing the bundle lacks (romm_sync_engine.shell says why). This
    log line is how a regression shows up: it lists what slipped through, at
    load time, before the OS's next upgrade turns it into a dead plugin.

    Only what this plugin brought in: the loader's process has modules of
    its own by the time main.py runs (some distributions' builds import
    cairo from the system Python), and those are its exposure, not something
    Ludo can change.
    """
    bundle = getattr(sys, "_MEIPASS", None)
    if not bundle:
        return
    foreign = sorted(
        f"{name} ({mod.__file__})" for name, mod in list(sys.modules.items())
        if name not in _PRELOADED
        and getattr(mod, "__file__", None)
        and not mod.__file__.startswith((bundle, str(HERE))))
    if foreign:
        logging.warning("modules read from outside Decky's Python: "
                        + ", ".join(foreign))


_log_modules_outside_decky()


def _decky_host() -> HostProfile:
    """Describe this deployment to the backend.

    Version prefers Decky's DECKY_PLUGIN_VERSION env (injected from
    package.json at load time) and falls back to reading package.json here, so
    there is still exactly one source of truth. Updates come down as the zip
    Decky Loader knows how to unpack, and land in the runtime dir Decky gives
    us — falling back to a plugin-local directory if it's absent.
    """
    version = (os.environ.get("DECKY_PLUGIN_VERSION")
               or read_package_version(HERE / "package.json"))
    runtime_dir = os.environ.get("DECKY_PLUGIN_RUNTIME_DIR")
    return HostProfile(
        version=version,
        asset_suffix="-decky.zip",
        download_dir=Path(runtime_dir) if runtime_dir else HERE / "updates",
        name="decky",
    )


class Plugin(LudoBackend):
    """The name Decky Loader looks for. Behaviour lives in LudoBackend."""

    def __init__(self):
        super().__init__(host=_decky_host())
        self._events_off = None

    async def _main(self):
        # Engine change nudges (romm_sync_engine.events) ride Decky's own
        # backend->frontend event bridge. Published from engine worker threads,
        # so hop onto Decky's loop before emitting.
        try:
            import asyncio
            import decky
            from romm_sync_engine import events
            loop = asyncio.get_running_loop()

            def _sink(topic):
                loop.call_soon_threadsafe(
                    lambda: asyncio.ensure_future(decky.emit("ludo_changed", topic)))
            self._events_off = events.add_sink(_sink)
        except Exception as e:
            logging.warning(f"Change events unavailable, UI will poll: {e}")
        await super()._main()

    async def _unload(self):
        if self._events_off:
            self._events_off()
            self._events_off = None
        await super()._unload()
