"""The in-game menu's calls: what the running game is, and what to do to it.

The work on the emulator is romm_sync_engine.ingame; this knows which game was
launched, turns pictures into something the page can show, and hands new states
to sync.
"""
import asyncio
import base64
import io
import json
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from romm_sync_engine import core_settings, emulator_settings, shaders


class InGameMenu:
    def __init__(self, plugin, folder):
        self._plugin = plugin
        self._folder = Path(folder)
        self._session = None
        self._start = None      # what to make the session from
        self._game = None
        self._thumbs = {}
        self._combo = None
        self._buttons = []      # which open it when held, for this game
        self._by_steam = False
        self._again = None      # the launch, to start the same game again
        self._plays = ('', None, '')    # platform, its slug, the game's own id
        self._pending = core_settings.Pending(self._folder / 'core-settings.json')
        self._shaders_chosen = shaders.Chosen(self._folder / 'shaders.json')

    # ── Around a launch ─────────────────────────────────────────────────────

    def launched(self, game, launch_path, core, platform_name, again=None):
        """A game is about to start. Returns the way back, for a launch that
        failed: the game before it may still be there. `again`: the launch, as
        the page asked for it."""
        before = (self._session, self._start, self._game, self._thumbs,
                  self._buttons, self._by_steam, self._again, self._plays)
        ra = self._plugin._retroarch
        emulator = getattr(ra, 'launched_emulator', None)

        def undo():
            (self._session, self._start, self._game, self._thumbs,
             self._buttons, self._by_steam, self._again, self._plays) = before
            if ra:
                ra.launched_emulator = emulator
        if ra:
            ra.launched_emulator = None
        self._session, self._start, self._game, self._thumbs = None, None, None, {}
        self._buttons = list(getattr(ra, 'ingame_combo', ()))
        self._by_steam, self._again = False, again
        if not ra or not getattr(ra, 'ingame_menu', False):
            return undo
        self._start = (launch_path, core)
        self._game = {'rom_id': game.get('rom_id'),
                      'name': game.get('display_name') or game.get('name') or '',
                      'platform': platform_name or ''}
        slug_for = getattr(self._plugin, '_platform_slug_for', None)
        self._plays = (platform_name, slug_for(game) if slug_for else None,
                       game.get('title_id') or '')
        return undo

    def steam_starts(self, key):
        """Steam is about to start the game `launched` announced: in emulator
        `key`, or RetroArch when ''. Its pid is never ours to know, and its
        controller has to be listened to from here."""
        from romm_sync_engine import events, pad_combo
        ra = self._plugin._retroarch
        if self._start is None:
            return
        ra.launched_emulator = (key, None)
        self._by_steam = True
        self.stop()
        if not self._buttons:
            return
        self._combo = pad_combo.ComboWatch(
            lambda: events.publish('ingame'), lambda: self._playing(key), self._buttons).start()

    def continue_there(self):
        """The game just announced is to go on where the player left it. For
        an emulator that can't be started there: ask it once it runs. (RetroArch
        can, and has been told.)"""
        start = self._start

        def wait():
            end = time.monotonic() + 120
            while time.monotonic() < end and self._start is start:
                try:
                    # None until it is started, then (which, pid), '' = RetroArch.
                    emulator = self._plugin._retroarch.launched_emulator
                    if emulator and not emulator[0]:
                        return
                    s = self._current() if emulator else None
                    if s is not None:
                        load = getattr(s, 'load_newest', None)
                        if load is None or load():
                            return
                except Exception as e:
                    logging.warning(f"could not continue from the state: {e}")
                    return
                time.sleep(0.25)
        if start is not None:
            threading.Thread(target=wait, daemon=True, name='ludo-menu-continue').start()

    def _playing(self, key):
        from romm_sync_engine import ingame_standalone, pcsx2_standalone
        if not key:
            return self._plugin._retroarch.emulator_process_running()
        return bool(ingame_standalone.processes(
            'pcsx2' if key in pcsx2_standalone.KEYS else key))

    def stop(self):
        watch, self._combo = self._combo, None
        if watch:
            watch.stop()

    def _current(self):
        """The session, made when first needed: a RetroArch that had never run
        writes its folders into its config only as this game starts."""
        if self._session is None and self._start:
            try:
                self._session = self._plugin._retroarch.ingame_session(
                    *self._start, self._folder / 'states.json')
                if self._session and self._by_steam:
                    self._session.keeper = True
            except Exception as e:
                logging.warning(f"in-game menu not available for this game: {e}")
        return self._session

    def _resume_file(self):
        return self._folder / 'resume.json'

    def _resumes(self):
        try:
            return set(json.loads(self._resume_file().read_text(encoding='utf-8')))
        except (OSError, ValueError, TypeError):
            return set()

    def _set_resume(self, rom_id, on):
        ids = self._resumes()
        if (rom_id in ids) == on:
            return
        (ids.add if on else ids.discard)(rom_id)
        try:
            self._folder.mkdir(parents=True, exist_ok=True)
            self._resume_file().write_text(json.dumps(sorted(ids)), encoding='utf-8')
        except OSError as e:
            logging.warning(f"could not note where to continue: {e}")

    def take_resume(self, rom_id):
        """True once after Save and exit: the next launch continues there."""
        if rom_id not in self._resumes():
            return False
        self._set_resume(rom_id, False)
        return True

    # ── Pictures ────────────────────────────────────────────────────────────

    @staticmethod
    def _picture(raw, width, shape=None):
        try:
            from PIL import Image
            im = Image.open(io.BytesIO(raw))
            if shape:
                im = im.convert('RGB').resize((max(1, round(im.height * shape)), im.height))
            if im.width > width:
                im = im.resize((width, round(im.height * width / im.width)))
            out = io.BytesIO()
            im.convert('RGB').save(out, format='JPEG', quality=86)
            raw, mime = out.getvalue(), 'image/jpeg'
        except Exception:
            mime = 'image/png'
        return f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}"

    @staticmethod
    def _size(raw):
        try:
            from PIL import Image
            return list(Image.open(io.BytesIO(raw)).size)
        except Exception:
            return None

    def _thumb(self, path, read, shape=None):
        try:
            p = Path(path)
            key = (path, p.stat().st_mtime, shape)
            if key not in self._thumbs:
                self._thumbs[key] = self._picture(read(path), 640, shape)
            return self._thumbs[key]
        except OSError:
            return None

    # ── Calls ───────────────────────────────────────────────────────────────

    async def _run(self, fn, *args):
        """Off the loop. A failure is an answer: the game stays paused behind
        the menu, and the page has to be able to say so."""
        if self._current() is None:
            return {'success': False}
        try:
            return await asyncio.to_thread(fn, self._session, *args)
        except Exception as e:
            logging.error(f"in-game menu: {fn.__name__}: {e}", exc_info=True)
            return {'success': False}

    def _open(self, s):
        if not s.status():
            return {'success': False}
        raw = s.screenshot()
        s.freeze()
        states = s.states()
        saved = next((x['time'] for x in states if not x['before_loading']), None)
        return {'success': True, **self._game,
                'picture': self._picture(raw, 1920) if raw else None,
                'game_size': getattr(s, 'game_size', None),
                'picture_size': self._size(raw) if raw else None,
                'last_saved': saved, 'can_save': s.can_save,
                'can_restart': s.can_restart, 'synced': s.synced,
                'own_menu': hasattr(s, 'own_menu'),
                'core_settings': self._has_core_settings(s),
                'shaders': self._has_shaders(s),
                'emulator': not s.port,
                'port': s.port, 'discs': s.discs, 'disc': s.disc}

    def _states(self, s):
        states = s.states()
        ask = getattr(s, 'game_shape', None)
        shape = ask() if ask and any(x['picture'] for x in states) else None
        with ThreadPoolExecutor(max_workers=4) as pool:
            shots = list(pool.map(
                lambda x: self._thumb(x['picture'], s.read_picture, shape) if x['picture'] else None, states))
        return {'success': True, 'states': [
            {k: x[k] for k in ('slot', 'time', 'before_loading', 'other_core')}
            | {'picture': shot} for x, shot in zip(states, shots)]}

    def _upload(self, s, path):
        """Send a state now. One that can't go is retried by sync on connect."""
        auto = self._plugin._auto_sync
        if not s.synced or auto is None or not getattr(auto, 'upload_enabled', False):
            return
        threading.Thread(target=auto.process_save_upload, args=(str(path),),
                         daemon=True, name='ludo-menu-upload').start()

    def _keep_local(self, s):
        """The position kept before a load is this device's undo, not a save."""
        auto = self._plugin._auto_sync
        if auto is None or not s.synced:
            return
        for x in s.states():
            if x['before_loading'] and auto._record_synced(x['path']):
                auto._save_upload_fingerprints()

    def _save(self, s):
        path = s.save()
        if path is None:
            return {'success': False}
        self._upload(s, path)
        return {'success': True, 'time': path.stat().st_mtime}

    def _load(self, s, slot):
        ok = s.load(slot)
        self._keep_local(s)
        return {'success': ok}

    def _exit(self, s, save):
        if save:
            path = s.save()
            if path is None:
                return {'success': False, 'saved': False}
            self._upload(s, path)
            self._set_resume(self._game['rom_id'], True)
        return {'success': s.quit(), 'saved': bool(save)}

    # ── The core's own settings (romm_sync_engine.core_settings) ────────────

    def _emulator(self, s):
        """The settings of the emulator of its own that plays the game, or None
        when RetroArch does."""
        ra = self._plugin._retroarch
        platform, slug, title_id = self._plays
        if getattr(s, 'core', '') or not hasattr(ra, 'emulator_settings'):
            return None
        return ra.emulator_settings(platform, slug, getattr(s, 'game_id', '') or title_id,
                                    self._start[0])

    def _has_core_settings(self, s):
        """Only with the launch at hand can the game be started again to use
        them."""
        core = getattr(s, 'core', '')
        ra = self._plugin._retroarch
        if not self._again:
            return False
        if core:
            return bool(s.port and core in ra.get_available_cores())
        try:
            emulator = self._emulator(s)
            return bool(emulator and emulator.listing()['options'])
        except Exception as e:      # the menu opens all the same
            logging.warning(f"could not read the emulator's settings: {e}")
            return False

    def _settings_of(self, s, language):
        """(the settings there are, their files, what they are kept under)."""
        ra = self._plugin._retroarch
        emulator = self._emulator(s)
        if emulator:
            return emulator.listing(language), emulator, emulator.pending_key
        found = ra.read_core_settings(s.core, language)
        return found, ra.core_settings_files(found['core'], s.content), found['core']

    def _core_settings(self, s, language):
        try:
            found, files, name = self._settings_of(s, language)
        except core_settings.Unreadable as e:
            logging.warning(f"could not read the settings of {s.core}: {e}")
            files = None
        if not files:
            return {'success': False}
        sections = core_settings.listing(found, files.current(), self._pending.get(name))
        return {'success': bool(sections), 'core': found['core'], 'sections': sections}

    def _write_pending(self, cores=True):
        """Not into the files of an emulator that is open: it would write over
        them. `cores`: RetroArch isn't."""
        ra = self._plugin._retroarch

        def files_of(name, game):
            if not name.startswith(emulator_settings.PREFIX):
                return ra.core_settings_files(name, game) if cores else None
            files = emulator_settings.EmulatorSettings.from_pending(
                name, game, getattr(ra, 'settings', None))
            return None if files.running() else files
        self._pending.write(files_of)

    def before_launch(self):
        """What was put off is used from this start on."""
        try:
            if self._pending and self._plugin._retroarch:
                self._write_pending(
                    cores=not self._plugin._retroarch.emulator_process_running())
        except Exception as e:
            logging.warning(f"could not write the settings: {e}")

    def _write_once_gone(self, s):
        def wait():
            try:
                if s.watch_end():
                    self._write_pending(cores=bool(getattr(s, 'core', '')))
            except Exception as e:      # before_launch tries again
                logging.warning(f"could not write the settings: {e}")
        if not getattr(s, 'awaited', False):
            s.awaited = True
            threading.Thread(target=wait, daemon=True, name='ludo-menu-settings').start()

    def _set_core_settings(self, s, new, how, language):
        """`how`: 'save' or 'restart' close the game, for the page to start it
        again as `start` says; 'later' waits for its end."""
        found, files, name = self._settings_of(s, language)
        known = {o['key']: o for o in found['options']}
        new = {k: v for k, v in new.items() if k not in core_settings.KEPT
               and v in [x for x, _ in known.get(k, {}).get('values', ())]}
        path = None
        if how == 'save':
            path = s.save()
            if path is None:
                return {'success': False, 'saved': False}
        # First, so that nothing is lost should the rest go wrong.
        self._pending.keep(name, new, {k: known[k]['default'] for k in new},
                           getattr(files, 'game', None) or getattr(s, 'content', ''))
        if how == 'later':
            if new:
                self._write_once_gone(s)
            return {'success': True}
        if path is not None:
            self._upload(s, path)
        if not s.quit() or not s.wait_gone():
            self._write_once_gone(s)
            return {'success': False, 'saved': path is not None}
        self._write_pending(cores=bool(getattr(s, 'core', '')))
        if path is not None:
            self._set_resume(self._game['rom_id'], True)
        return {'success': True, 'saved': path is not None, 'start': self._again}

    # ── Shaders (romm_sync_engine.shaders) ──────────────────────────────────

    def chosen_shader(self, platform):
        """What its games start with: a preset, '' for none at all, or None to
        leave it to RetroArch."""
        chosen = self._shaders_chosen.get(platform)
        return chosen['path'] if chosen else None

    @staticmethod
    def _has_shaders(s):
        found = getattr(s, 'shaders', None)
        return bool(found and any(len(found.available(k)) > 2 for k in shaders.KINDS))

    def _shader_in_use(self, s):
        chosen = self._shaders_chosen.get(self._plays[0])
        if chosen:
            return chosen['look'], chosen['path']
        own = s.shaders.own()
        return (shaders.OWN, own) if own else (shaders.OFF, '')

    def _shaders(self, s):
        """The ones there are, and the pictures it took to find out which kind
        the video driver takes: RetroArch doesn't say, and a core can have it
        use another driver than the one it is set to. Given the wrong kind, it
        keeps what it has."""
        if not self._has_shaders(s):
            return {'success': False}
        look, path = self._shader_in_use(s)
        s.shader_in_use(path)
        shown = {}
        if s.shader_kind is None:
            bare = s.show_shader('')
            for kind in shaders.KINDS:
                probe = s.shaders.path('tv', kind)
                raw = s.show_shader(probe) if bare and probe else None
                if raw and not shaders.same_picture(bare[0], raw[0]):
                    s.shader_kind = kind
                    shown = {shaders.OFF: bare, 'tv': raw}
                    s.shader_spot = shaders.busiest(bare[0])
                    break
            if s.shader_kind is None:
                s.put_shader_back()
                logging.warning("RetroArch showed none of its shaders")
                return {'success': False}
        now = s.shaders.path(look, s.shader_kind) if look != shaders.OWN else path
        if look in shaders.LOOKS and now and now != path:
            # Chosen with a core that has RetroArch use the other kind.
            self._shaders_chosen.set(self._plays[0], look, now)
        return {'success': True, 'in_use': look, 'spot': getattr(s, 'shader_spot', None), 'console': self._plays[0] or '',
                'shaders': [{'id': k, 'heavy': k in shaders.HEAVY}
                            for k in s.shaders.available(s.shader_kind)],
                'pictures': {k: self._shader_picture(v) for k, v in shown.items()}}

    def _shader_picture(self, shown):
        raw, size = shown
        # As large as the screen had it: a screen's lines don't survive less.
        return {'picture': self._picture(raw, 3840), 'size': size}

    def _show_shader(self, s, look):
        path = s.shaders.path(look, s.shader_kind) if s.shader_kind else None
        shown = s.show_shader(path) if path is not None else None
        return {'success': True, **self._shader_picture(shown)} if shown else {'success': False}

    def _use_shader(self, s, look):
        path = s.shaders.path(look, s.shader_kind) if s.shader_kind else None
        if path is None:
            return {'success': False}
        # Nothing to remember where RetroArch would do the same by itself.
        by_itself = look == shaders.OWN or look == shaders.OFF and not s.shaders.own()
        self._shaders_chosen.set(self._plays[0], None if by_itself else look, path)
        s.use_shader(path)
        return {'success': True}

    async def shaders(self):
        return await self._run(self._shaders)

    async def show_shader(self, look):
        return await self._run(self._show_shader, str(look))

    async def use_shader(self, look):
        return await self._run(self._use_shader, str(look))

    async def core_settings(self, language='en'):
        return await self._run(self._core_settings, str(language or 'en'))

    async def set_core_settings(self, new, how, language='en'):
        if how not in ('save', 'restart', 'later') or not isinstance(new, dict):
            return {'success': False}
        return await self._run(self._set_core_settings, new, how, str(language or 'en'))

    async def open(self, combo=False):
        """`combo`: asked for with the buttons, which can be turned off."""
        if combo and not self._buttons:
            return {'success': False}
        return await self._run(self._open)

    async def running(self):
        """Whether the game's RetroArch is still there; cheap enough to ask
        every second. A busy one can miss the question, hence the process."""
        s, ra = self._current(), self._plugin._retroarch
        if s is None or ra is None:
            return {'running': False}
        try:
            return {'combo': self._buttons, 'running': await asyncio.to_thread(
                lambda: s.answers() or (s.port and ra.emulator_process_running()))}
        except Exception as e:
            logging.debug(f"in-game menu: {e}")
            return {'combo': self._buttons, 'running': True}

    async def states(self):
        return await self._run(self._states)

    async def save(self):
        return await self._run(self._save)

    async def load(self, slot):
        return await self._run(self._load, int(slot))

    async def restart(self):
        return await self._run(lambda s: {'success': s.restart()})

    async def own_menu(self):
        """Once the game is back on the screen."""
        return await self._run(lambda s: {'success': s.own_menu()})

    async def disc(self, index):
        return await self._run(lambda s: {'success': s.change_disc(index)})

    async def pause(self):
        """Once the menu covers the game: RetroArch marks a paused game with
        an icon, and has no setting against it. The desktop fades the menu in,
        so it stays frozen a little longer."""
        await asyncio.sleep(0.3)
        return await self._run(lambda s: {'success': s.pause()})

    async def resume(self, settled=False):
        """Asked twice: just before the menu goes, for the same reason, and
        when `settled` once the game has the focus, should it have paused.
        Waited for here: the page is hidden by then and its timers crawl."""
        if settled:
            await asyncio.sleep(0.12)

        def go(s):
            if not settled and hasattr(s, 'put_shader_back'):
                s.put_shader_back()
            return {'success': s.resume(covered=not settled)}
        return await self._run(go)

    async def exit(self, save):
        return await self._run(self._exit, bool(save))
