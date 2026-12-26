"""The version an update replaced: one per emulator or core, to go back to.

A file is kept beside the new one under a hidden name, which nothing takes for
an emulator or a core. A flatpak keeps nothing: its remote still has the old
version, so its commit is enough.

What else has to be remembered is in one small file, by item id:

  held      the version gone back from, as its source recognises it. It stays on
            the list but isn't announced nor part of "update all"
  told      a crash of the present version was already told about
  commit, version, day, at    a flatpak's version from before, and when it was
            replaced
"""
import json
import logging
import os
import shutil
from pathlib import Path

from .paths import machine_cache_dir

log = logging.getLogger(__name__)


def _notes_file():
    return machine_cache_dir() / 'previous_versions.json'


def _all_notes():
    try:
        saved = json.loads(_notes_file().read_text(encoding='utf-8'))
        return {k: v for k, v in saved.items() if isinstance(v, dict)}
    except (OSError, ValueError, AttributeError):
        return {}


def notes(id_):
    return _all_notes().get(id_, {})


def note(id_, **values):
    """Replace what is remembered of this item; nothing at all forgets it."""
    saved, file = _all_notes(), _notes_file()
    if values:
        saved[id_] = values
    elif saved.pop(id_, None) is None:
        return
    part = file.with_name(f'.{file.name}.{os.getpid()}')
    try:
        file.parent.mkdir(parents=True, exist_ok=True)
        part.write_text(json.dumps(saved), encoding='utf-8')
        os.replace(part, file)
    except OSError as e:
        log.warning("[EMU-UPDATE] could not save what to go back to: %s", e)


def _beside(path):
    path = Path(path)
    return path.with_name(f'.{path.name}.ludo-previous')


def kept(path):
    """The file ``path`` had before its update, or None."""
    old = _beside(path)
    try:
        return old if old.is_file() and not old.samefile(path) else None
    except OSError:
        return None


def replaced_at(old):
    """When the file kept() gave was replaced: what was last done to it."""
    return old.stat().st_ctime


def clean(folder):
    """Delete what is kept there of files that are gone: nothing else would,
    and an emulator's can take over 100 MB."""
    try:
        for old in Path(folder).glob('.*.ludo-previous'):
            if not old.with_name(old.name[1:].removesuffix('.ludo-previous')).exists():
                old.unlink()
                log.info("[EMU-UPDATE] deleted %s: what it was kept for is gone", old)
    except OSError as e:
        log.warning("[EMU-UPDATE] %s: %s", folder, e)


def keep(path):
    """Called right before ``path`` is replaced. The one kept before goes."""
    old = _beside(path)
    part = old.with_name(f'{old.name}-part')
    part.unlink(missing_ok=True)
    try:
        try:
            os.link(path, part)         # no copy, so no time and no room
        except OSError:
            shutil.copy2(path, part)    # an SD card's file system may have no links
        os.replace(part, old)
    finally:
        part.unlink(missing_ok=True)


def put_back(path):
    """``path`` as it was before its update, with the rights it has now."""
    old = _beside(path)
    old.chmod(Path(path).stat().st_mode & 0o7777)
    os.replace(old, path)


def drop(path):
    _beside(path).unlink(missing_ok=True)
