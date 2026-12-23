"""Moving Switch saves over when the user changes emulator.

Eden and Ryujinx keep separate copies of a game's save, and Ludo syncs only
the active one's. Without this, the empty save a game writes on its first
start in the new emulator is newer than the real one and would be uploaded
over the player's progress.

So Ludo remembers per game which emulator's save it last synced (the owner).
When another one is active, the owner's save is copied in, keeping a backup of
whatever it replaces. A game that has never run in the new emulator may have
nowhere to copy to yet; it is then noted as awaited and copied after its first
start.
"""

import json
import logging
import os
import shutil
import time
from pathlib import Path

from . import emulator_saves, switch_emulators
from .paths import cache_dir

log = logging.getLogger(__name__)


def _state_path():
    return cache_dir() / 'switch_save_owner.json'


def _load():
    try:
        data = json.loads(_state_path().read_text())
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    return {'owner': dict(data.get('owner') or {}),
            'awaited': {k: list(v) for k, v in (data.get('awaited') or {}).items()}}


def _store(state):
    path = _state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(state, sort_keys=True))
    os.replace(tmp, path)


def _saves(key, eden_data_dir):
    found = (emulator_saves.find_ryujinx_saves() if key == 'ryujinx'
             else emulator_saves.find_eden_saves(extra_data_dir=eden_data_dir))
    return {s['title_id']: s for s in found}


def _target(key, title_id, eden_data_dir, part):
    return (emulator_saves.ryujinx_restore_dir(title_id, part) if key == 'ryujinx'
            else emulator_saves.eden_restore_dir(title_id, eden_data_dir, part))


def _copy(source, target, title_id, part):
    """Put ``source`` in place of ``target``. File times are kept: they say
    when the player saved, which the sync compares."""
    target.mkdir(parents=True, exist_ok=True)
    if any(p.is_file() for p in target.rglob('*')):
        name = title_id if part == 'account' else f'{title_id}-device'
        emulator_saves.pack_parts(
            {part: target}, title_id,
            cache_dir() / 'save_backups' / f'{name}-{int(time.time())}.zip')
    staging = target.with_name(target.name + '.incoming')
    shutil.rmtree(staging, ignore_errors=True)
    try:
        shutil.copytree(source, staging)
        emulator_saves.swap_in(staging, target)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise


def carry(eden_data_dir=None):
    """Bring the active emulator's saves up to date from the other one.

    Returns {'copied': [title ids], 'held': {title ids}}. Held titles have a
    save that must not be uploaded: the real one could not be copied over it.
    Does nothing while either emulator runs.
    """
    result = {'copied': [], 'held': set()}
    active = switch_emulators.active()
    other = 'eden' if active == 'ryujinx' else 'ryujinx'
    mine = _saves(active, eden_data_dir)
    state = _load()
    before = json.dumps(state, sort_keys=True)
    owner = state['owner']
    awaited = set(state['awaited'].get(active) or [])
    theirs = _saves(other, eden_data_dir)
    busy = emulator_saves.eden_is_running() or emulator_saves.ryujinx_is_running()

    for title_id, save in theirs.items():
        # Ludo only ever synced Eden before it knew Ryujinx.
        if owner.get(title_id, 'eden') != other:
            continue
        own = mine.get(title_id)
        if own and title_id not in awaited and own['modified'] >= save['modified']:
            continue  # played here since, or before Ludo looked: keep it
        if busy:
            if own:
                result['held'].add(title_id)
            continue
        try:
            targets = {part: _target(active, title_id, eden_data_dir, part)
                       for part in save['parts']}
            if emulator_saves.stray_device_save(targets):
                del targets['device']
            if None in targets.values():
                if own:
                    result['held'].add(title_id)
                awaited.add(title_id)
                owner[title_id] = other
                continue
            for part, target in targets.items():
                _copy(save['parts'][part], Path(target), title_id, part)
                if active == 'ryujinx':
                    emulator_saves.ryujinx.settle_restored(target)
        except Exception as e:
            log.warning("could not copy the %s save for %s: %s", other, title_id, e)
            if own:
                result['held'].add(title_id)
            continue
        awaited.discard(title_id)
        owner[title_id] = active
        result['copied'].append(title_id)

    for title_id in mine:
        if title_id not in result['held']:
            owner[title_id] = active
            awaited.discard(title_id)
    state['awaited'][active] = sorted(awaited)
    if json.dumps(state, sort_keys=True) != before:
        _store(state)
    return result
