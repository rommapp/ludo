#!/usr/bin/env python3
"""Desktop HTTP backend for the Ludo UI.

The desktop app has no Decky, so the React bundle (served here as static files)
can't reach the Python engine through Decky's `callable` IPC. This server is the
bridge the host adapter's `callable` targets: it constructs a LudoBackend — the
same class the Decky plugin runs — and dispatches POST /api/<method> onto its
coroutine methods.

  browser  --POST /api/get_status {args:[...]}-->  this server
                                                      -> await plugin.get_status(*args)
                                                   <-- {"result": ...}

The engine (sync_core, watchdog, the RomM client) and the backend above it are
the same code the plugin runs. Only the transport differs: HTTP here, Decky IPC
there.
"""
import asyncio
import inspect
import io
import json
import logging
import mimetypes
import os
import platform
import socket
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

_owner_stop = None
if __name__ == "__main__" and os.name == "nt" and os.environ.pop("LUDO_OWNER_PIPE", None) == "1":
    # Embedded distributions can ignore PYTHONIOENCODING via their ._pth.
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    # An embedded Python's ._pth may omit even the entry script's directory.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from windows_lifetime import watch_owner
    _owner_stop = watch_owner()
    if sys.flags.isolated:
        # The Windows embeddable distribution runs with a private ._pth.
        from windows_runtime import check_runtime
        check_runtime()


# ── The backend ─────────────────────────────────────────────────────────────
#
# `ludo_app` is a package both shells install; nothing here reaches into
# decky_plugin/. The three facts that differ between the shells are passed in
# as a HostProfile rather than patched onto module globals.
# Which profile this launch opens, decided before the backend is imported: it
# reads the profile's state directory at import time. An explicit choice comes
# in as LUDO_PROFILE (the shell's --profile); otherwise the Steam account that
# launched the app picks its own profile (see romm_sync_engine.profiles).
from romm_sync_engine import paths as _paths, profiles as _profiles  # noqa: E402
from romm_sync_engine import structured_log as _slog  # noqa: E402
_paths.set_app_id("ludo")
_paths.set_library_dir_name("Ludo")
_profiles.launch = _profiles.resolve(os.environ.get("LUDO_PROFILE") or None)
_paths.set_profile(_profiles.launch["id"])
_profiles.mark_used(_profiles.launch["id"])

import ludo_app.backend  # noqa: E402
from ludo_app.backend import LudoBackend  # noqa: E402
from ludo_app.host import HostProfile, read_package_version  # noqa: E402

DESKTOP_DIR = Path(__file__).resolve().parents[1]

# Both frontends share one GitHub release and differ only in which asset they
# want: Decky Loader unpacks a zip, the desktop swaps a single AppImage file.
# The version comes from desktop/package.json, not the plugin's, so update
# comparisons use the number this build actually ships as.
#
# The AppImage is built once per architecture, and the bundled interpreter
# is that architecture's, so its machine names the asset to update from.
# x86_64 keeps the name every existing install already looks for.
DESKTOP_ARCH = {"amd64": "x86_64", "arm64": "aarch64"}.get(
    platform.machine().lower(), platform.machine().lower())
DESKTOP_HOST = HostProfile(
    version=read_package_version(DESKTOP_DIR / "package.json"),
    asset_suffix=f"-{DESKTOP_ARCH}.AppImage",
    download_dir=Path.home() / ".config" / "ludo" / "updates",
    name="desktop",
    ingame_menu=sys.platform == "linux",
)

STATIC_ROOT = Path(__file__).resolve().parent.parent / "dist"

# ── Deck UI sounds ──────────────────────────────────────────────────────────
#
# The plugin plays Steam's own navigation .wav files, which Steam serves to its
# embedded browser from https://steamloopback.host/sounds/. That host doesn't
# exist outside Steam, so the desktop app serves the same files from the local
# Steam install instead (see the UI's playSteamSound). We deliberately don't
# ship copies: these are Valve's assets, and an install without Steam simply
# stays silent — playSteamSound swallows the 404.
#
# Every packaging of Steam keeps its client files somewhere different, and each
# one hides the same steamui/sounds under a different prefix:
#
#   native            ~/.local/share/Steam        (~/.steam/steam symlinks here)
#   Flatpak           ~/.var/app/com.valvesoftware.Steam/{data,.local/share}/Steam
#   Snap              ~/snap/steam/common/.local/share/Steam
#
# Relative to a home directory, because Ludo itself may be sandboxed: inside a
# Flatpak the real home is /run/host/home/<user>, so each candidate is tried
# under every plausible home (see steam_homes).
STEAM_SUBPATHS = [
    ".local/share/Steam",
    ".steam/steam",
    ".steam/root",
    # Flatpak Steam. Older releases put the client under data/, current ones
    # under the sandboxed XDG data dir; both still occur in the wild.
    ".var/app/com.valvesoftware.Steam/data/Steam",
    ".var/app/com.valvesoftware.Steam/.local/share/Steam",
    # Snap Steam. `common` survives refreshes (`current` is a symlink into the
    # active revision), so prefer it — but accept either.
    "snap/steam/common/.local/share/Steam",
    "snap/steam/current/.local/share/Steam",
]
# Prefix-less installs, tried after the per-home ones.
STEAM_SYSTEM_DIRS = [
    Path("/usr/share/steam"),
    Path("/usr/lib/steam"),
]


def steam_homes() -> list[Path]:
    """Home directories that might hold a Steam install.

    $HOME first. If Ludo is running sandboxed, the user's real home is exposed
    at /run/host/home/<user> (Flatpak) — where Steam actually lives, whichever
    way Steam itself was packaged.
    """
    homes = [Path.home()]
    host_home = Path("/run/host/home") / Path.home().name
    if host_home.is_dir():
        homes.append(host_home)
    # A sandboxed Ludo may also see the whole host root mounted at /run/host.
    homes.append(Path("/run/host") / Path.home().relative_to("/"))
    return homes


def steam_sound_dirs() -> list[Path]:
    dirs = [h / sub / "steamui/sounds" for h in steam_homes() for sub in STEAM_SUBPATHS]
    dirs += [d / "steamui/sounds" for d in STEAM_SYSTEM_DIRS]
    dirs += [Path("/run/host") / str(d).lstrip("/") / "steamui/sounds"
             for d in STEAM_SYSTEM_DIRS]
    return dirs


_SOUND_DIR: Path | None = None
_SOUND_DIR_RESOLVED = False


def sound_dir() -> Path | None:
    """First existing Steam sounds directory, resolved once per run."""
    global _SOUND_DIR, _SOUND_DIR_RESOLVED
    if not _SOUND_DIR_RESOLVED:
        _SOUND_DIR_RESOLVED = True
        for d in steam_sound_dirs():
            # Several candidates are symlinks into each other (~/.steam/steam →
            # ~/.local/share/Steam); resolve so the log names the real location.
            try:
                if d.is_dir():
                    _SOUND_DIR = d.resolve()
                    break
            except OSError:
                continue  # unreadable sandbox mount — just try the next one
        logging.info(f"[sounds] {_SOUND_DIR or 'no Steam install found — silent'}")
    return _SOUND_DIR


# ── Async engine on a background loop ───────────────────────────────────────

class Engine:
    """Owns the Plugin instance and the asyncio loop its coroutines run on.

    The loop runs in its own thread; HTTP handler threads submit coroutines to
    it with run_coroutine_threadsafe and block on the result. This keeps every
    plugin method — and the sync threads they spawn — on one consistent loop.
    """

    def __init__(self):
        self.loop = asyncio.new_event_loop()
        self.plugin = LudoBackend(host=DESKTOP_HOST)
        self._ready = threading.Event()
        self._startup_error = None
        self._state_lock = threading.Lock()
        self._stopping = False
        self._thread = threading.Thread(target=self._run, name="engine-loop",
                                         daemon=True)

    def _run(self):
        asyncio.set_event_loop(self.loop)
        # _main() constructs the sync managers and starts the watchdog threads,
        # exactly as Decky's load path does.
        try:
            try:
                self.loop.run_until_complete(self.plugin._main())
            except Exception as e:
                self._startup_error = e
                return
            finally:
                self._ready.set()
            self.loop.run_forever()
        finally:
            pending = asyncio.all_tasks(self.loop)
            for task in pending:
                task.cancel()
            if pending:
                self.loop.run_until_complete(asyncio.wait(pending, timeout=.5))
            # Running worker threads cannot be killed; never join the default
            # executor here. The backend owns and bounds its RPC worker drain.
            self.loop.close()

    def start(self, timeout=60):
        self._thread.start()
        if not self._ready.wait(timeout):
            raise RuntimeError("engine _main() did not complete in time")
        if self._startup_error is not None:
            raise RuntimeError("engine startup failed") from self._startup_error

    def call(self, method: str, args: list):
        fn = getattr(self.plugin, method, None)
        # Only public coroutine methods are reachable — never dunders, private
        # helpers, or plain attributes.
        if (method.startswith("_") or fn is None
                or not inspect.iscoroutinefunction(fn)):
            raise LookupError(method)
        with self._state_lock:
            if self._stopping or self.loop.is_closed():
                raise RuntimeError('Ludo backend is stopping')
            # Tagged so every log line it causes names the call (debug.jsonl).
            fut = asyncio.run_coroutine_threadsafe(
                _slog.wrap_rpc(method, fn(*args)), self.loop)
        return fut.result()

    async def _shutdown(self):
        current = asyncio.current_task()
        pending = {task for task in asyncio.all_tasks() if task is not current}
        for task in pending:
            task.cancel()
        if pending:
            _, remaining = await asyncio.wait(pending, timeout=.5)
            if remaining:
                logging.warning('Desktop stop: %s RPC tasks did not cancel promptly', len(remaining))
        await self.plugin._unload()

    def stop(self):
        with self._state_lock:
            if self._stopping:
                return
            self._stopping = True
            if self.loop.is_closed():
                return
            fut = asyncio.run_coroutine_threadsafe(self._shutdown(), self.loop)
        try:
            fut.result(timeout=8)
        except Exception as e:
            logging.warning('Desktop engine shutdown incomplete: %s', e)
            fut.cancel()
        self.loop.call_soon_threadsafe(self.loop.stop)
        self._thread.join(timeout=1)
        if self._thread.is_alive():
            logging.warning('Desktop engine loop thread is still stopping')


ENGINE: Engine | None = None


# ── Change nudges: engine -> UI ─────────────────────────────────────────────
#
# The engine publishes topic names when something the UI shows changes
# (romm_sync_engine.events). A browser can't receive a push over plain HTTP, so
# the UI holds one long-poll open: GET /api/_events?after=<seq> returns as soon
# as anything newer than <seq> exists, or empty after LONG_POLL_S. The seq
# restarts with the process; a client that sees it go backwards resyncs.

class EventLog:
    LONG_POLL_S = 25
    KEEP = 256

    def __init__(self):
        self._cond = threading.Condition()
        self._seq = 0
        self._items: list = []

    def push(self, topic: str):
        with self._cond:
            self._seq += 1
            self._items.append((self._seq, topic))
            del self._items[:-self.KEEP]
            self._cond.notify_all()

    def wait(self, after: int) -> dict:
        with self._cond:
            if after > self._seq:  # backend restarted under this client
                return {"seq": self._seq, "topics": [], "reset": True}
            self._cond.wait_for(lambda: self._seq > after, timeout=self.LONG_POLL_S)
            topics = sorted({t for n, t in self._items if n > after})
            return {"seq": self._seq, "topics": topics}


EVENTS = EventLog()


# ── Non-plugin RPC: filesystem listing for the file picker ──────────────────

def host_list_dir(path: str, include_files: bool = False) -> dict:
    """Backs the host adapter's openFilePicker — a browser can't enumerate the FS."""
    p = Path(path).expanduser()
    if not p.is_dir():
        p = Path.home()
    entries = []
    try:
        for child in sorted(p.iterdir(),
                            key=lambda c: (not c.is_dir(), c.name.lower())):
            is_dir = child.is_dir()
            if not is_dir and not include_files:
                continue
            if child.name.startswith("."):
                continue
            entries.append({"name": child.name, "path": str(child),
                            "isdir": is_dir})
    except PermissionError:
        pass
    parent = str(p.parent) if p.parent != p else None
    return {"path": str(p), "parent": parent, "entries": entries}


# The artwork is package data of ludo_app, so it is wherever the package was
# installed — not at a path relative to this file, and no longer anywhere near
# decky_plugin/.
ASSETS_DIR = (Path(ludo_app.backend.__file__).parent / "assets").resolve()
_ASSET_URI_CACHE: dict = {}


def _rasterize_svg(data: bytes):
    """Render an SVG to PNG bytes via librsvg + cairo.

    WebKit re-rasterizes an SVG used as a CSS background on every repaint of the
    (fullscreen, zoomed) layer — and auth_background.svg carries @keyframes and
    masked blob paths, so on the software compositing path (DMABUF disabled for
    Wayland) it makes the whole wizard crawl. Rasterizing once to a PNG lets
    WebKit cache and blit a bitmap instead; the 28px backdrop blur hides any
    loss from rasterizing at the SVG's own pixel size.
    """
    import cairo
    import gi
    gi.require_version("Rsvg", "2.0")
    from gi.repository import Rsvg
    h = Rsvg.Handle.new_from_data(data)
    ok, w, ht = h.get_intrinsic_size_in_pixels()
    if not ok or not w or not ht:
        dim = h.get_dimensions()
        w, ht = dim.width, dim.height
    w, ht = int(w), int(ht)
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, ht)
    ctx = cairo.Context(surf)
    vp = Rsvg.Rectangle()
    vp.x, vp.y, vp.width, vp.height = 0, 0, w, ht
    h.render_document(ctx, vp)
    buf = io.BytesIO()
    surf.write_to_png(buf)
    return buf.getvalue()


_RASTERIZE_UNAVAILABLE = False


def get_image(path: str = ""):
    """Serve bundled /assets/* images locally, delegate the rest to the engine.

    The plugin's get_image fetches every path over the authenticated RomM
    session and returns nothing when there's no connection (main.py: `if not
    self._romm_client.authenticated: return`). On the Deck the plugin is always
    connected, so V2Bg's default background art (`/assets/auth_background.svg`)
    loads. On desktop — and especially in the setup wizard, which runs BEFORE
    any connection exists — that fetch fails and the wizard falls back to a flat
    colour. Those /assets/* files are shipped in the plugin bundle, so serve
    them straight off disk (no connection needed); anything else falls through
    to the engine's get_image exactly as before. SVGs are rasterized to PNG so
    WebKit can cache a bitmap rather than re-rasterizing the vector every paint.
    """
    if path.startswith("/assets/"):
        f = (ASSETS_DIR / path[len("/assets/"):]).resolve()
        if ASSETS_DIR in f.parents and f.is_file():
            import base64
            key = (str(f), f.stat().st_mtime_ns)
            uri = _ASSET_URI_CACHE.get(key)
            if uri is None:
                raw = f.read_bytes()
                mime = mimetypes.guess_type(str(f))[0] or "application/octet-stream"
                if f.suffix.lower() == ".svg":
                    try:
                        raw, mime = _rasterize_svg(raw), "image/png"
                    except ImportError as e:
                        # pycairo/librsvg simply are not installed. The SVG is
                        # still served as-is and everything renders -- this
                        # only forfeits the repaint optimisation, so say it
                        # once per process instead of warning on every startup.
                        global _RASTERIZE_UNAVAILABLE
                        if not _RASTERIZE_UNAVAILABLE:
                            _RASTERIZE_UNAVAILABLE = True
                            logging.info(
                                f"svg rasterize unavailable ({e}); serving SVG "
                                f"directly (backgrounds may repaint slower)")
                    except Exception as e:
                        logging.warning(f"svg rasterize failed for {f.name}: {e}")
                uri = f"data:{mime};base64,{base64.b64encode(raw).decode()}"
                _ASSET_URI_CACHE.clear()  # only ever a handful of assets
                _ASSET_URI_CACHE[key] = uri
            return {"success": True, "data_uri": uri}
    return ENGINE.call("get_image", [path])


LOCAL_RPC = {"host_list_dir": host_list_dir, "get_image": get_image}


# ── HTTP ────────────────────────────────────────────────────────────────────

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):  # quieter default logging
        pass

    def _json(self, code: int, payload: dict):
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        parsed = urlparse(self.path)
        if not parsed.path.startswith("/api/"):
            self._json(404, {"error": "not found"})
            return
        method = unquote(parsed.path[len("/api/"):])
        try:
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length else b"{}"
            args = (json.loads(raw or b"{}") or {}).get("args", [])
        except Exception as e:
            self._json(400, {"error": f"bad request: {e}"})
            return

        try:
            if method in LOCAL_RPC:
                result = LOCAL_RPC[method](*args)
            else:
                result = ENGINE.call(method, args)
            self._json(200, {"result": result})
        except LookupError:
            self._json(404, {"error": f"unknown method: {method}"})
        except Exception as e:
            # Mirror the plugin convention: surface the error to the UI rather
            # than 500ing, so call sites' try/catch can present it.
            self._json(200, {"error": str(e)})

    def _sound(self, name: str):
        """Serve one Steam UI .wav by bare filename.

        Name-only (no separators, .wav only) keeps this from becoming a read
        primitive for the whole filesystem. A missing file or no Steam install
        is a plain 404: the UI treats every sound as optional.
        """
        d = sound_dir()
        if d is None or "/" in name or "\\" in name or not name.endswith(".wav"):
            self.send_error(404)
            return
        f = d / name
        if not f.is_file():
            self.send_error(404)
            return
        data = f.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "audio/wav")
        self.send_header("Content-Length", str(len(data)))
        # These never change under us; let the renderer keep them in its cache
        # rather than re-fetching a click sound on every navigation.
        self.send_header("Cache-Control", "public, max-age=604800")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path == "/api/_events":
            try:
                after = int((parse_qs(parsed.query).get("after") or ["0"])[0])
            except ValueError:
                after = 0
            self._json(200, EVENTS.wait(after))
            return
        if parsed.path.startswith("/sounds/"):
            self._sound(unquote(parsed.path[len("/sounds/"):]))
            return
        rel = unquote(parsed.path.lstrip("/")) or "index.html"
        target = (STATIC_ROOT / rel).resolve()
        # SPA + traversal guard: anything outside dist/, or any unknown path,
        # falls back to index.html so client-side routes resolve.
        if STATIC_ROOT not in target.parents and target != STATIC_ROOT:
            target = STATIC_ROOT / "index.html"
        if not target.is_file():
            target = STATIC_ROOT / "index.html"
        if not target.is_file():
            self._json(404, {"error": "no built UI — run `npm run build`"})
            return
        ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        data = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class DesktopHTTPServer(ThreadingHTTPServer):
    # Windows SO_REUSEADDR can steal an occupied listener.
    allow_reuse_address = os.name != "nt"

    def server_bind(self):
        if os.name == "nt":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def serve(host="127.0.0.1", port=8723):
    """Start the engine + HTTP server and return (httpd, engine).

    Blocks until the engine is ready and the socket is bound, then returns
    without serving — the caller drives serve_forever() (in a thread for the
    desktop shell, or directly for the CLI). This lets the window shell run the
    backend in-process and know exactly when the UI can be loaded.
    """
    global ENGINE
    httpd = DesktopHTTPServer((host, port), Handler)
    try:
        ENGINE = Engine()
        from romm_sync_engine import events as _engine_events
        _engine_events.add_sink(EVENTS.push)
        print("[server] starting engine…", flush=True)
        ENGINE.start()
        print("[server] engine ready", flush=True)
    except BaseException:
        httpd.server_close()
        raise

    print(f"[server] listening on http://{host}:{port}", flush=True)
    return httpd, ENGINE


def _exit_with_parent():
    """Shut down cleanly if the Electron process that spawned us dies.

    Electron stops us itself on a normal quit, but a killed or crashed shell
    never gets to, and an orphaned backend keeps the save-sync and install
    locks: the next launch then reports "running in another Ludo". The kernel
    sends SIGINT on the parent's death, which serve_forever turns into the
    same KeyboardInterrupt path as Ctrl-C.
    """
    if not sys.platform.startswith("linux"):
        return
    try:
        import ctypes, signal
        PR_SET_PDEATHSIG = 1
        ctypes.CDLL(None, use_errno=True).prctl(PR_SET_PDEATHSIG, signal.SIGINT)
        if os.getppid() == 1:   # parent already gone before prctl took effect
            os.kill(os.getpid(), signal.SIGINT)
    except Exception as e:
        print(f"[server] could not tie lifetime to parent: {e}", flush=True)


def main():
    _exit_with_parent()
    host = os.environ.get("ROMM_HOST", "127.0.0.1")
    port = int(os.environ.get("ROMM_PORT", "8723"))
    httpd, engine = serve(host, port)
    try:
        if _owner_stop is None:
            httpd.serve_forever()
        else:
            httpd.timeout = .2
            while not _owner_stop.is_set():
                httpd.handle_request()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
        engine.stop()


if __name__ == "__main__":
    main()
