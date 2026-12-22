"""What the active Switch emulator applies of a game's updates, DLC and mods.

The game page asks these and never has to know which emulator answers. Eden
keeps the choices in its config, which it rewrites on exit, so changing one is
refused ('running') while it is open. Ryujinx keeps them in JSON files per
game that it only reads, so those can change at any time.

``installed`` is what is on this device: {'updates': [...], 'dlc': [...]},
records as switch_content has them. ``refresh`` makes Ryujinx's lists match the
updates folder (AutoSyncManager.refresh_ryujinx_add_ons).
"""

from . import eden_config, emulator_saves, ryujinx, switch_content

UPDATE_NAND = eden_config.UPDATE_NAND


def _base():
    """Ryujinx's data folder when it is the active emulator and has one."""
    return ryujinx.data_dir() if emulator_saves.ryujinx_active() else None


def visible(installed):
    """``installed`` without what the active emulator cannot see. Eden's NAND
    installs do not exist for Ryujinx, and Ryujinx can turn off a DLC in its
    own list while the file stays in the folder."""
    if not emulator_saves.ryujinx_active():
        return installed

    def in_folder(records):
        return [r for r in records if r.get('mode') == switch_content.MODE_EXTCONTENT]
    updates, dlc = in_folder(installed['updates']), in_folder(installed['dlc'])
    base = _base()
    if base is not None and dlc:
        listed = ryujinx.dlc_containers(base, dlc[0]['base_id'])
        dlc = [dict(r, enabled=bool(r.get('enabled')) and listed.get(str(r.get('path')), True))
               for r in dlc]
    return {'update': updates[0] if updates else None, 'updates': updates, 'dlc': dlc}


def _sources(installed):
    """(folder versions, whether a NAND update exists) for eden_config."""
    versions = [r['version'] for r in installed['updates']
                if r.get('mode') == switch_content.MODE_EXTCONTENT
                and r.get('version') is not None]
    nand = any(r.get('mode') != switch_content.MODE_EXTCONTENT
               for r in installed['updates'])
    return versions, nand


def update_choice(base_id, installed):
    """The update that applies: a version, UPDATE_NAND, or None for none."""
    versions, nand = _sources(installed)
    if not emulator_saves.ryujinx_active():
        return eden_config.selected_update(base_id, versions, nand)
    base = _base()
    if base is None or not ryujinx.update_paths(base, base_id):
        # Not listed yet: the next launch lists them and picks the newest.
        return max(versions, default=None)
    chosen = ryujinx.selected_update(base, base_id)
    return next((r.get('version') for r in installed['updates']
                 if str(r.get('path')) == chosen), None)


def set_update(base_id, installed, choice, refresh):
    """Apply ``choice`` (see update_choice). Returns a status; raises
    ValueError for a version that is not installed."""
    versions, _ = _sources(installed)
    if not emulator_saves.ryujinx_active():
        return eden_config.set_update_choice(base_id, versions, choice)
    path = None
    if choice is not None:
        path = next((r['path'] for r in installed['updates']
                     if r.get('version') == choice), None)
        if path is None:
            raise ValueError(f'no such update version: {choice!r}')
    base = _base()
    if base is None:
        return 'no-config'
    refresh()
    ryujinx.set_update(base, base_id, path)
    return 'ok'


def newest_update(installed):
    versions, nand = _sources(installed)
    return max(versions) if versions else (UPDATE_NAND if nand else None)


def dlc_on(base_id, installed):
    """Whether any DLC applies."""
    allowed = (emulator_saves.ryujinx_active()
               or eden_config.add_ons_enabled(base_id)['dlc'])
    return allowed and any(d['enabled'] for d in installed['dlc'])


def set_dlc(base_id, installed, wanted, refresh):
    """Leave on only the DLC whose title IDs are in ``wanted``.
    Returns {'status'}, with 'files' naming those that failed."""
    ours = emulator_saves.ryujinx_active()
    base = _base()
    if ours and base is None:
        return {'status': 'no-config'}
    if not ours:
        # Eden's config first: it is what refuses while Eden is open, and
        # nothing should be renamed under an Eden that is about to rewrite
        # its config on exit.
        status = eden_config.set_add_on_enabled(base_id, 'dlc', bool(wanted))
        if status != 'ok':
            return {'status': status}
    changes = []
    for record in installed['dlc']:
        on = str(record.get('title_id') or '').upper() in wanted
        if record.get('toggleable') and bool(record.get('enabled')) != on:
            changes.append((record, on))
    failed = []
    for record, on in changes:
        # Ryujinx has its own switch per DLC. Only one that was turned off by
        # renaming, for Eden, has to get its name back.
        if not ours or on:
            if switch_content.set_file_enabled(record, on) != 'ok':
                failed.append(record.get('file_name'))
    if ours and changes:
        refresh()
        for record, on in changes:
            name = record.get('file_name')
            if name not in failed and not ryujinx.set_dlc_enabled(
                    base, base_id, record['path'], on):
                failed.append(name)
    return {'status': 'failed', 'files': failed} if failed else {'status': 'ok'}


def set_all_dlc(base_id, installed, enabled, refresh):
    """Turn a game's DLC on or off together. Eden has one switch for that."""
    if not emulator_saves.ryujinx_active():
        return {'status': eden_config.set_add_on_enabled(base_id, 'dlc', enabled)}
    wanted = {str(r.get('title_id') or '').upper() for r in installed['dlc']}
    return set_dlc(base_id, installed, wanted if enabled else set(), refresh)


def mods_for(base_id):
    if not emulator_saves.ryujinx_active():
        return eden_config.mods_for(base_id)
    base = _base()
    return ryujinx.mods_for(base, base_id) if base else []


def set_mod(base_id, name, enabled):
    if not emulator_saves.ryujinx_active():
        return eden_config.set_add_on_enabled(base_id, 'mod', enabled, name=name or None)
    base = _base()
    return ryujinx.set_mod_enabled(base, base_id, name, enabled) if base else 'no-config'
