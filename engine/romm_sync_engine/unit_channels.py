"""Packed saves as RomM's save channels carry them, one class per platform.

A channel holds one save per ROM file (see save_channels). For most platforms
that is the file the emulator wrote; the ones here keep a game's save in a
shared card or in folders, so it is packed first and unpacked on the way back.
Each class knows how for its platform; AutoSyncManager runs the same flow for
all of them (_sync_unit_channel, _write_unit_channel, _pull_unit_channels).

The units are the ones Sigil builds, which is what Argosy pushes: a PS2 card
holding just the game, a GameCube game's .gci (a flat zip when it has
several), a PSP game's SAVEDATA folders zipped, a 3DS title's data and extdata
folders zipped. They go up as 'neutral', the
name RomM's channels give a unit any emulator of the platform can be given.
"""

import datetime
import io
import shutil
import zipfile
from pathlib import Path

from . import folder_saves, gamecube_saves, ps2_memcard, save_channels, sigil_saves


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
            stamp = datetime.datetime.now().strftime('%Y%m%d-%H%M%S')
            shutil.copy2(target, str(target) + (f'.local-{stamp}' if backup else '.backup'))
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


# By _platform_of. PS2 needs its card's place worked out first
# (AutoSyncManager._unit_without_save).
UNITS = {'ps2': Ps2Unit, 'gamecube': GciUnit, 'psp': PspUnit, '3ds': N3dsUnit}
