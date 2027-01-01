"""Packed saves as RomM's save channels carry them, one class per platform.

A channel holds one save per ROM file (see save_channels). For most platforms
that is the file the emulator wrote; the ones here keep a game's save in a
shared card or in folders, so it is packed first and unpacked on the way back.
Each class knows how for its platform; AutoSyncManager runs the same flow for
all of them (_sync_unit_channel, _write_unit_channel, _pull_unit_channels).

The units are the ones Sigil builds, which is what Argosy pushes: a PS2 card
holding just the game, a GameCube game's .gci (a flat zip when it has
several), and otherwise the game's save folders in one zip: a PSP or PS3 game's
SAVEDATA, a 3DS title's data and extdata, a Wii title's data, an Xbox game's
UDATA, Xenia's content folder, shadPS4's savedata folder, a Wii U title's
account and common saves, a Switch title's account and device saves. They go up as 'neutral', the name
RomM's channels give a unit any emulator of the platform can be given.
"""

import io
import re
import zipfile
from pathlib import Path

from . import (cemu_saves, emulator_saves, folder_saves, gamecube_saves, ps2_memcard, ps3_games,
               retrodeck_vita3k, save_channels, shadps4, sigil_saves, switch_emulators, title_ids,
               vita_games, xbox_saves, xenia)


class UnreadableSave(Exception):
    """A server save that isn't this platform's, or is damaged."""


class ChannelUnit:
    """One game's save on this device.

    ``entry`` is its inventory row, or None for a game with no save here.
    ``path`` is the local file whose change means the save changed: what a
    refusal is remembered against and what is marked synced.
    """

    def __init__(self, manager, game, entry=None):
        self.m = manager
        self.game = game or {}
        self.rom_id = (entry or {}).get('rom_id') or self.game.get('rom_id')
        self.entry = entry
        self.path = Path(entry['_path']) if entry else None

    @property
    def name(self):
        """How logs and notices name this save."""
        return str(self.game.get('name') or (self.path and self.path.name)
                   or f'rom {self.rom_id}')

    def ready(self):
        """False when this game's save has no place on this device."""
        return True

    def rom_file(self):
        """The RomM file entry the save's channel is keyed to, or None."""
        return self.m._unit_rom_file(self.game)

    def stamp(self):
        """(emulator, core) as a snapshot records who wrote it."""
        return 'retroarch', self.m._unit_core(self.game)[1]

    def place(self):
        """The emulator whose save this is, on a platform with two that keep
        theirs apart; None elsewhere (see ChannelStore.at)."""
        return None

    def hashes(self):
        """SaveHashes of the save here, or None when there is none."""
        value = (self.entry or {}).get('content_hash')
        return save_channels.SaveHashes(value, value) if value else None

    def load(self):
        """The SaveUnit to push, or None."""
        raise NotImplementedError

    def contents(self, data):
        """A unit's saves as a dict to compare; {} for one holding none.
        Raises UnreadableSave."""
        raise NotImplementedError

    def busy(self):
        """The running emulator that holds the save open, or None."""
        return 'RetroArch' if self.m.is_retroarch_running() else None

    def refuses(self, data, contents):
        """Why this server save can't be restored here, or ''."""
        return ''

    def waits(self, names):
        """Why a save holding ``names`` has nowhere to go here yet, or ''. It
        is asked again every sync, without fetching the save each time."""
        return ''

    def occupied(self, contents):
        """Is there already a save where this one would be written? Asked for
        a game sync found none for: one it can't attribute is the user's."""
        return False

    def restore(self, data, contents, backup):
        """Write a server save here. ``backup``: the local one is work the
        server lacks. Returns why it failed, or ''. Afterwards ``hashes`` are
        those of the save as it packs here."""
        raise NotImplementedError


class Ps2Unit(ChannelUnit):
    """The game's own memory card, holding just this game."""

    def __init__(self, manager, game, entry=None, card=None):
        super().__init__(manager, game, entry)
        self.path = Path(card or entry['_ps2_card'])

    @property
    def name(self):
        return self.path.name

    def rom_file(self):
        return save_channels.rom_file_for_save(
            (self.game.get('romm_data') or {}).get('files'), self.path.stem,
            prefer_loader=True)

    def hashes(self):
        return self.m._ps2_card_hashes(self.path, self.rom_id)

    def load(self):
        return self.m._ps2_channel_unit(self.path, self.rom_id)

    def contents(self, data):
        try:
            return ps2_memcard.save_contents(data)
        except ps2_memcard.CardError as e:
            raise UnreadableSave(f'unreadable card: {e}') from e

    def busy(self):
        # Standalone PCSX2 plays from this card too.
        return self.m._ps2_card_in_use() or None

    def refuses(self, data, contents):
        return '' if self.m._ps2_sigil(self.rom_id, data) else 'no serial for this game'

    def occupied(self, contents=None):
        # A blank card is no save. One that is damaged, or holds a save sync
        # can't attribute, is left for the user to sort out.
        return self.path.is_file() and bool(self.contents(self.path.read_bytes()))

    def restore(self, data, contents, backup):
        # Through Sigil, which takes Argosy's cards and the zips older clients
        # pushed alike, and leaves anything else on the card alone.
        game_info, ids = self.m._ps2_sigil(self.rom_id, data)
        # The card itself, not a link to it: Sigil replaces the file.
        target = self.path.resolve() if self.path.is_symlink() else self.path
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.is_file():
            ps2_memcard.backup_card(target, local=backup)
        try:
            sigil_saves.restore(
                data, game_info, self.m._PS2_LAYOUT, target.name, str(target.parent),
                listing=[target.name] if target.is_file() else [],
                options=self.m._PS2_LAYOUT_OPTIONS, game_ids=ids, mode='unmanaged',
                overwrite_local=True)
        except sigil_saves.SigilError as e:
            return str(e)
        self.m._record_synced(str(self.path))
        packed = self.m._pack_ps2_card(self.path, self.rom_id)
        if packed:
            self.m._record_synced(str(packed))
        return ''


class _PackedUnit(ChannelUnit):
    """A save that already sits packed in our cache, as its inventory row says."""

    _restored = None

    def hashes(self):
        return self._restored or super().hashes()

    def _shape(self, data):
        raise NotImplementedError

    def load(self):
        try:
            data = self.path.read_bytes()
        except OSError:
            return None
        hashes = self.hashes()
        return save_channels.SaveUnit(
            data, self.entry.get('_upload_name') or self.path.name,
            hashes.content, hashes.identity, shape=self._shape(data), format='neutral')

    def _now_holds(self, packed):
        """The restored save, packed: what the next sync will compare."""
        if packed:
            self.path = Path(packed)
            value = self.m._content_hash(packed)
            self._restored = save_channels.SaveHashes(value, value) if value else None
            self.m._record_synced(str(packed))


def _is_zip(data):
    return zipfile.is_zipfile(io.BytesIO(data))


class GciUnit(_PackedUnit):
    """A GameCube game's .gci files, from the Dolphin core's card folder."""

    def busy(self):
        # Standalone Dolphin plays from this folder too.
        return self.m._dolphin_saves_in_use() or None

    def _shape(self, data):
        return 'MULTI' if _is_zip(data) else 'SINGLE'

    def contents(self, data):
        try:
            members = gamecube_saves.members_of(data)
        except (zipfile.BadZipFile, OSError, ValueError) as e:
            raise UnreadableSave(f'not a GameCube save: {e}') from e
        out = {gamecube_saves.identity_of(d): d for _name, d in members}
        if None in out:
            raise UnreadableSave('not a GameCube save')
        return out

    @staticmethod
    def _codes(contents):
        return {identity[0].decode('ascii', 'replace').upper() for identity in contents}

    def refuses(self, data, contents):
        codes = self._codes(contents)
        if len(codes) != 1:
            return "not one GameCube game's save"
        if self.entry:
            local = self._codes(self.contents(self.path.read_bytes()))
            if local != codes:
                return f"a save of {codes.pop()}, not {', '.join(sorted(local))}"
        return ''

    def _on_card(self, contents):
        """This game's GCIs in the folder a restore writes to."""
        code = next(iter(self._codes(contents)))
        folder = self.m._gci_card_dir(self.rom_id, code,
                                      (self.m.retroarch.save_dirs or {}).get('saves'))
        if not folder or not folder.is_dir():
            return []
        first = next((p for p in sorted(folder.iterdir())
                      if p.suffix.lower() == gamecube_saves.GCI_SUFFIX
                      and gamecube_saves.game_code(p) == code), None)
        return gamecube_saves.unit_members(first) if first else []

    def occupied(self, contents):
        return bool(self._on_card(contents))

    def restore(self, data, contents, backup):
        # What it replaces is always moved to our save_backups.
        if not self.m._restore_gci_save(
                {'rom_id': self.rom_id, '_data': data,
                 'file_name': 'save.zip' if _is_zip(data) else 'save.gci'}, None, None):
            return 'could not be restored'
        members = self._on_card(contents)
        self._now_holds(self.m._pack_gci_unit(members, self.rom_id) if members else None)
        return ''


class PspUnit(_PackedUnit):
    """A PSP game's SAVEDATA folders, from the PPSSPP core or PPSSPP itself."""

    def _shape(self, data):
        return 'FOLDER'

    def stamp(self):
        folders = (self.entry or {}).get('_folders') or ()
        if folders:
            here = Path(folders[0]).parent.resolve()
            if any(here == Path(d).resolve() for d in self.m._psp_standalone_savedata_dirs()):
                return 'ppsspp', None
        return super().stamp()

    def busy(self):
        return super().busy() or ('PPSSPP' if self.m._ppsspp_standalone_running() else None)

    def contents(self, data):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                return {i.filename: z.read(i) for i in z.infolist() if not i.is_dir()}
        except (zipfile.BadZipFile, OSError) as e:
            raise UnreadableSave(f'not a PSP save: {e}') from e

    @staticmethod
    def _serial(contents):
        found = {folder_saves.PSP_SERIAL_RE.match(n.upper()) for n in contents}
        serials = {m.group(0) for m in found if m}
        return serials.pop() if len(serials) == 1 and None not in found else None

    def refuses(self, data, contents):
        serial = self._serial(contents)
        if not serial:
            return "not one PSP game's save"
        if self.entry:
            local = self._serial(self.contents(self.path.read_bytes()))
            if local != serial:
                return f'a save of {serial}, not {local}'
        if not self.m._psp_restore_targets(self.rom_id, serial):
            return 'no save folder for it'
        return ''

    def occupied(self, contents):
        serial = self._serial(contents)
        return any(folder_saves.psp_folders(d, serial)
                   for d in self.m._psp_restore_targets(self.rom_id, serial))

    def restore(self, data, contents, backup):
        # What it replaces is always moved to our save_backups.
        if not self.m._restore_folder_save(
                {'rom_id': self.rom_id, '_data': data, 'file_name': 'save.zip'}, None, None):
            return 'could not be restored'
        serial = self._serial(contents)
        folders = folder_saves.psp_folders(
            self.m._psp_restore_targets(self.rom_id, serial)[0], serial)
        self._now_holds(self.m._pack_folder_unit(
            'psp', self.rom_id, serial, lambda d: folder_saves.psp_pack(folders, d))
            if folders else None)
        return ''


class N3dsUnit(_PackedUnit):
    """A 3DS title's data and extdata folders, from the Citra or Azahar core."""

    def _shape(self, data):
        return 'FOLDER'

    @staticmethod
    def _read(data):
        try:
            return folder_saves.n3ds_contents(io.BytesIO(data))
        except (zipfile.BadZipFile, OSError, ValueError) as e:
            raise UnreadableSave(f'not a 3DS save: {e}') from e

    def contents(self, data):
        return self._read(data)[0]

    def _folders(self):
        """Where this title's save goes, or None."""
        title_id = self.m._rom_save_id(self.rom_id, '3ds')
        return self.m._n3ds_unit_for(self.rom_id, title_id) if title_id else None

    def refuses(self, data, contents):
        unit, low = self._folders(), self._read(data)[1]
        if not unit:
            return 'no title id or save folder for it'
        here = unit['data'].parent.name.lower()
        return f'a save of {low}, not {here}' if low and low != here else ''

    def occupied(self, contents):
        unit = self._folders()
        return bool(unit) and folder_saves.n3ds_has_save(unit)

    def restore(self, data, contents, backup):
        # What it replaces is always moved to our save_backups.
        if not self.m._restore_folder_save(
                {'rom_id': self.rom_id, '_data': data, 'file_name': 'save.zip'}, None, None):
            return 'could not be restored'
        unit = self._folders()
        key = self.m._title_id_key(self.m._rom_save_id(self.rom_id, '3ds'))
        self._now_holds(self.m._pack_folder_unit(
            '3ds', self.rom_id, key, lambda d: folder_saves.n3ds_pack(unit, d)))
        return ''


def _files_of(data, what):
    """{name: bytes} of a zip, without its folder entries."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            return {i.filename: z.read(i) for i in z.infolist() if not i.is_dir()}
    except (zipfile.BadZipFile, OSError) as e:
        raise UnreadableSave(f'not {what}: {e}') from e


class _FolderUnit(_PackedUnit):
    """A save _restore_folder_save writes and _folder_units finds again."""

    kind = ''

    def _shape(self, data):
        return 'FOLDER'

    def _units(self):
        """This platform's rows of _folder_units."""
        raise NotImplementedError

    def _collects(self):
        """Callables that each return this game's save in one place, if any."""
        raise NotImplementedError

    def occupied(self, contents):
        for collect in self._collects():
            try:
                if collect():
                    return True
            except (sigil_saves.SigilError, OSError):
                return True  # unreadable is not empty
        return False

    def restore(self, data, contents, backup):
        # What it replaces is always kept in our save_backups.
        if not self.m._restore_folder_save(
                {'rom_id': self.rom_id, '_data': data, 'file_name': 'save.zip'}, None, None):
            return 'could not be restored'
        for _kind, rom_id, key, pack, _folders in self._units():
            if rom_id == self.rom_id:
                self._now_holds(self.m._pack_folder_unit(self.kind, rom_id, key, pack))
                break
        return ''


class WiiUnit(_FolderUnit):
    """A Wii title's data folder, from the Dolphin core."""

    def busy(self):
        # Standalone Dolphin plays from this folder too.
        return self.m._dolphin_saves_in_use() or None

    kind = 'wii'
    _CODE = re.compile(r'[0-9a-f]{8}$')

    def _units(self):
        return self.m._wii_units()

    def _collects(self):
        return [lambda: self.m._wii_collect(self.rom_id)]

    def contents(self, data):
        # Older clients zipped the whole title folder: its installed content/
        # is no save.
        out = {}
        for name, body in _files_of(data, 'a Wii save').items():
            code, _, rest = name.partition('/')
            if not self._CODE.match(code.lower()) or not rest:
                raise UnreadableSave('not a Wii save')
            if rest.startswith('data/'):
                out[f'{code.lower()}/{rest}'] = body
        return out

    def _code(self):
        found = self.m._wii_game(self.rom_id)
        return found[0].save_id.rsplit('/', 1)[-1].lower() if found else None

    def refuses(self, data, contents):
        codes, here = {n.split('/', 1)[0] for n in contents}, self._code()
        if len(codes) != 1:
            return "not one Wii game's save"
        code = codes.pop()
        return f'a save of {code}, not {here}' if here and here[-8:] != code else ''

    def waits(self, names):
        if not self.m._wii_game(self.rom_id):
            return 'the disc does not say which game it is'
        return '' if self.m._wii_save_base(self.rom_id) else 'no save folder for it'


class XboxUnit(_FolderUnit):
    """An Xbox game's folder on the emulated drive: xemu's or hakuX's."""

    kind = 'xbox'

    def _units(self):
        return self.m._xbox_units()

    def _collects(self):
        return [lambda i=image: self.m._xbox_collect(self.rom_id, i)
                for image in self.m._xbox_images(self.rom_id)]

    def _cores(self):
        return self.m.retroarch.get_available_cores() or {}

    def stamp(self):
        image = self.m.__dict__.get('_xbox_held_by', {}).get(self.rom_id)
        core = None
        if image and Path(image).is_dir():
            core = xbox_saves.HAKUX_CORE
        elif image and 'xemu' in self._cores():
            system = self.m._xbox_system_dir()
            if system and Path(image) == xbox_saves.core_hdd(system):
                core = 'xemu'
        return ('retroarch', self.m.retroarch.core_library_id(core) or core) if core else (
            'xemu', None)

    def busy(self):
        return super().busy() or ('xemu' if xbox_saves.is_running() else None)

    def contents(self, data):
        out = {}
        for name, body in _files_of(data, 'an Xbox save').items():
            name = name.lower()
            if name.startswith('tdata/'):
                continue
            out[name[6:] if name.startswith('udata/') else name] = body
        # A game files its icons on its first start; alone they are no save.
        return out if xbox_saves.holds_save(f'udata/{n}' for n in out) else {}

    def refuses(self, data, contents):
        found = self.m._disc_game(self.rom_id, 'xbox')
        try:
            if found:
                xbox_saves.from_server(data, found[0].save_id)
        except ValueError as e:
            return str(e)
        return ''

    def waits(self, names):
        if not self.m._disc_game(self.rom_id, 'xbox'):
            return 'the disc does not say which game it is'
        cores = self._cores()
        if (self.m._xbox_images(self.rom_id) or xbox_saves.HAKUX_CORE in cores
                or (cores.get('xemu') and self.m._xbox_system_dir()
                    and xbox_saves.bundled_hdd(cores['xemu']))):
            return ''
        return 'no Xbox drive here yet; start the game once to make it'


class Ps3Unit(_FolderUnit):
    """A PS3 game's savedata folders, from the RPCS3 core or an RPCS3 of its own."""

    kind = 'ps3'

    def _units(self):
        return self.m._ps3_units()

    def _collects(self):
        return [lambda b=base: self.m._ps3_collect(self.rom_id, b)
                for base in self.m._ps3_bases()]

    def stamp(self):
        base, system = (self.m.__dict__.get('_ps3_held_by', {}).get(self.rom_id),
                        getattr(getattr(self.m.retroarch, 'bios_manager', None),
                                'system_dir', None))
        if base and system and Path(base) == ps3_games.base_of(
                ps3_games.core_drive(system), self.m.ps3_links()):
            return 'retroarch', (self.m.retroarch.core_library_id(ps3_games.CORE)
                                 or ps3_games.CORE)
        return 'rpcs3', None

    def busy(self):
        return super().busy() or ('RPCS3' if ps3_games.is_running() else None)

    def contents(self, data):
        return _files_of(data, 'a PS3 save')

    def refuses(self, data, contents):
        found = self.m._disc_game(self.rom_id, 'ps3')
        if not found:
            return ''
        return ('' if self.m._ps3_save_id(self.rom_id, ps3_games.saves_in(data))
                else f'no save of {found[0].title_id} in it')

    def waits(self, names):
        if not self.m._disc_game(self.rom_id, 'ps3'):
            return 'the game does not say which one it is'
        return '' if self.m._ps3_bases() else 'no PS3 emulator here yet'


class VitaUnit(_FolderUnit):
    """A PS Vita game's savedata folder, from the Vita3K core or RetroDECK's Vita3K."""

    kind = 'psvita'

    def _units(self):
        return self.m._vita_units()

    def _collects(self):
        return [lambda: self.m._vita_collect(self.rom_id)]

    def stamp(self):
        if self.m._vita_standalone():
            return 'vita3k', None
        return 'retroarch', (self.m.retroarch.core_library_id(vita_games.CORE)
                             or vita_games.CORE)

    def place(self):
        return self.stamp()[0]

    def busy(self):
        return super().busy() or ('Vita3K' if retrodeck_vita3k.is_running() else None)

    def contents(self, data):
        return _files_of(data, 'a Vita save')

    def refuses(self, data, contents):
        found = self.m._disc_game(self.rom_id, 'psvita')
        title = found[0].title_id.upper() if found else ''
        tops = {n.split('/', 1)[0].upper() for n in contents}
        return '' if tops == {title} else f'not just a save of {title}'

    def waits(self, names):
        if not self.m._disc_game(self.rom_id, 'psvita'):
            return 'the game does not say which one it is'
        return '' if self.m._vita_base(self.rom_id) else 'no save folder for it'


class Xbox360Unit(_FolderUnit):
    """An Xbox 360 game's saves, from Xenia's content folder."""

    kind = 'xbox360'

    def _units(self):
        return self.m._xbox360_units()

    def _saves(self):
        """(title id, Xenia's folder for its saves), None for what is unknown."""
        title, base = self.m._xbox360_title(self.rom_id), self.m._xenia_data_dir()
        return title, xenia.save_folder(base, title) if title and base else None

    def _collects(self):
        return [lambda: xenia.has_save(self._saves()[1])]

    def stamp(self):
        return xenia.EMULATOR, None

    def busy(self):
        return super().busy() or ('Xenia' if xenia.is_running() else None)

    def contents(self, data):
        title = self.m._xbox360_title(self.rom_id)
        if not title:
            return _files_of(data, 'an Xbox 360 save')
        try:
            return xenia._read(io.BytesIO(data), title)[0]
        except (zipfile.BadZipFile, OSError, ValueError) as e:
            raise UnreadableSave(f'not an Xbox 360 save: {e}') from e

    def waits(self, names):
        title, saves = self._saves()
        if not title:
            return 'the game does not say which one it is'
        if self.m._xenia_data_dir() is None:
            return 'Xenia is not here yet'
        return '' if saves else 'Xenia has no profile yet. Create one in Xenia first'


class Ps4Unit(_FolderUnit):
    """A PS4 game's saves, from the savedata folder of shadPS4 or its core."""

    kind = 'ps4'

    def _units(self):
        return self.m._ps4_units()

    def _saves(self):
        """(save id, shadPS4's folder for its saves), None for what is unknown."""
        title, base = self.m._ps4_title(self.rom_id), self.m._shadps4_data_dir()
        return title, shadps4.save_folder(base, title) if title and base else None

    def _collects(self):
        return [lambda: shadps4.has_save(self._saves()[1])]

    def stamp(self):
        if self.m._ps4_on_core():
            return 'retroarch', self.m.retroarch.core_library_id(shadps4.CORE) or shadps4.CORE
        return shadps4.EMULATOR, None

    def place(self):
        return self.stamp()[0]

    def busy(self):
        return super().busy() or self.m._ps4_busy()

    def contents(self, data):
        title = self.m._ps4_title(self.rom_id)
        if not title:
            return _files_of(data, 'a PS4 save')
        try:
            return shadps4.read(io.BytesIO(data), title)[0]
        except (zipfile.BadZipFile, OSError, ValueError) as e:
            raise UnreadableSave(f'not a PS4 save: {e}') from e

    def waits(self, names):
        if not self.m._ps4_title(self.rom_id):
            return 'the game does not say which one it is'
        base = self.m._shadps4_data_dir()
        if base is None:
            return 'shadPS4 is not here yet'
        try:
            return '' if shadps4.prepare(base) else shadps4.OLD_SAVES
        except OSError as e:
            return str(e)


class WiiUUnit(_PackedUnit):
    """A Wii U title's account and common saves, from Cemu or its core.
    ``meta/`` travels along, but Cemu writes it on first boot: it is no save."""

    def _shape(self, data):
        return 'FOLDER'

    def stamp(self):
        if self.m._wiiu_on_core():
            return 'retroarch', self.m.retroarch.core_library_id(cemu_saves.CORE) or cemu_saves.CORE
        return 'cemu', None

    def place(self):
        return self.stamp()[0]

    def busy(self):
        return self.m._wiiu_busy()

    def contents(self, data):
        files = _files_of(data, 'a Wii U save')
        target = self.m._cemu_target(rom_id=self.rom_id)
        try:
            parts = cemu_saves._zip_components(
                list(files), target[1] if target else int(cemu_saves.PACK_ACCOUNT, 16))
        except ValueError as e:
            raise UnreadableSave(str(e)) from e
        if not parts:
            raise UnreadableSave('not a Wii U save')
        return {f'{part}/{name[len(prefix) + 1:]}': body
                for part, prefix in parts.items() if part != 'meta'
                for name, body in files.items() if name.startswith(prefix + '/')}

    def refuses(self, data, contents):
        title, low = self.m._wiiu_title_id(self.rom_id), cemu_saves.zip_title_low(io.BytesIO(data))
        return (f'a save of title {low}, not {title[8:]}'
                if title and low and low != title[8:].lower() else '')

    def waits(self, names):
        if not self.m._wiiu_title_id(self.rom_id):
            return 'the game does not say which title it is'
        return '' if self.m._cemu_target(create=True, rom_id=self.rom_id) else 'no Cemu account for it'

    def _here(self):
        """This title's save in Cemu, or None."""
        target, title = self.m._cemu_target(rom_id=self.rom_id), self.m._wiiu_title_id(self.rom_id)
        return (cemu_saves.units(target[0].mlc, target[1]).get(title.upper())
                if target and title else None)

    def occupied(self, contents):
        return bool(self._here())

    def restore(self, data, contents, backup):
        # What it replaces is always moved to our save_backups.
        if not self.m._restore_cemu_save(
                {'rom_id': self.rom_id, '_data': data, 'file_name': 'save.zip'}, None, None):
            return 'could not be restored'
        here = self._here()
        self._now_holds(self.m._pack_cemu_save(
            self.m._wiiu_title_id(self.rom_id).upper(), here) if here else None)
        return ''


class SwitchUnit(_PackedUnit):
    """A Switch title's account and device saves, from Eden or Ryujinx."""

    def _shape(self, data):
        return 'FOLDER'

    def stamp(self):
        return switch_emulators.active(), None

    def busy(self):
        return switch_emulators.name() if emulator_saves.switch_is_running() else None

    def _title(self):
        """The game's base title id, or ''."""
        if self.entry and title_ids.is_switch_title_id(self.path.stem):
            return self.path.stem.upper()
        data = self.game.get('romm_data') or {}
        for value in (data.get('title_id'), data.get('save_target')):
            found = title_ids.base_switch_title_id(str(value or '').strip())
            if found:
                return found.upper()
        found = title_ids.base_switch_title_id(
            str(self.m._rom_save_id(self.rom_id, 'switch') or '').strip())
        return found.upper() if found else ''

    def contents(self, data):
        files = _files_of(data, 'a Switch save')
        title = self._title() or emulator_saves.pack_title_id(io.BytesIO(data)) or ''
        try:
            parts = emulator_saves.restore_parts(
                list(files), title, self.m._eden_data_override()) if files else {}
        except ValueError as e:
            raise UnreadableSave(str(e)) from e
        return {f'{part}/{name[len(prefix):]}': body
                for part, (prefix, _where) in parts.items()
                for name, body in files.items()
                if name.startswith(prefix) and name[len(prefix):] not in emulator_saves._SIZE_FILES}

    def refuses(self, data, contents):
        title, packed = self._title(), emulator_saves.pack_title_id(io.BytesIO(data))
        if not title:
            return 'no title id for it'
        return f'a save of {packed}, not {title}' if packed and packed != title else ''

    def waits(self, names):
        title = self._title()
        for part in {n.split('/', 1)[0] for n in names}:
            if emulator_saves.switch_restore_dir(
                    title, self.m._eden_data_override(), part) is None:
                # The save its first start writes must not be taken for the
                # player's, and is what this one then replaces.
                if title not in self.m._eden_awaiting_restore():
                    self.m._set_eden_awaiting_restore(
                        title, {'rom_id': self.rom_id}, (self.rom_file() or {}).get('id'))
                return f'{title} has not started here yet; it follows the first start'
        return ''

    def _here(self):
        title = self._title()
        return next((s for s in emulator_saves.find_switch_saves(self.m._eden_data_override())
                     if s['title_id'].upper() == title), None)

    def occupied(self, contents):
        return self._title() not in self.m._eden_awaiting_restore() and bool(self._here())

    def restore(self, data, contents, backup):
        # What it replaces is always kept in our save_backups.
        if not self.m._restore_standalone_save(
                {'rom_id': self.rom_id, '_data': data, 'file_name': f'{self._title()}.zip'},
                None, None):
            return 'could not be restored'
        here = self._here()
        self._now_holds(self.m._pack_switch_save(here) if here else None)
        return ''


# By _platform_of. PS2 needs its card's place worked out first
# (AutoSyncManager._unit_without_save).
UNITS = {'ps2': Ps2Unit, 'gamecube': GciUnit, 'psp': PspUnit, '3ds': N3dsUnit,
         'wii': WiiUnit, 'xbox': XboxUnit, 'ps3': Ps3Unit, 'psvita': VitaUnit, 'xbox360': Xbox360Unit,
         'ps4': Ps4Unit, 'wiiu': WiiUUnit, 'switch': SwitchUnit}
