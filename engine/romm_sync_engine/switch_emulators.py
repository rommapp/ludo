"""Which Switch emulator Ludo works with: Eden or Ryujinx.

Both can be installed at once. Launches, save sync, firmware, keys, updates
and mods all follow ONE of them, the active one, so a game's save is never
read from one emulator and restored into the other.

The user's pick is ``[Emulators] switch_emulator``. Without one, or when the
picked emulator is gone, it is the first installed, Eden before Ryujinx.
"""

KEYS = ('eden', 'ryujinx')
DEFAULT = 'eden'


def _shared_settings():
    """The process's settings when they are already loaded, else None.

    Never builds a SettingsManager: that creates files, and the callers that
    pass no settings include plain disk readers and tests.
    """
    from . import sync_core
    try:
        path = str(sync_core.config_dir() / 'settings.ini')
        parser = sync_core.SettingsManager._shared.get(path)
    except Exception:
        return None
    return _Reader(parser) if parser is not None else None


class _Reader:
    """SettingsManager.get over a bare ConfigParser."""

    def __init__(self, parser):
        self._parser = parser

    def get(self, section, key, fallback=''):
        if not self._parser.has_section(section):
            return fallback
        return self._parser.get(section, key, fallback=fallback)


def setting(key, settings=None):
    """One ``[Emulators]`` value, or ''. The section itself is optional."""
    settings = settings if settings is not None else _shared_settings()
    if settings is None:
        return ''
    try:
        return str(settings.get('Emulators', key, '') or '').strip()
    except Exception:
        return ''


def executable(key, settings=None):
    """The build of ``key`` Ludo would launch, or ''."""
    from . import sync_core
    settings = settings if settings is not None else _shared_settings()
    try:
        return sync_core.find_standalone_executable(
            key, sync_core.STANDALONE_EMULATORS[key], settings)
    except Exception:
        return ''


def active(settings=None):
    """'eden' or 'ryujinx'."""
    wanted = setting('switch_emulator', settings)
    if wanted in KEYS and executable(wanted, settings):
        return wanted
    for key in KEYS:
        if executable(key, settings):
            return key
    return DEFAULT


def name(key=None, settings=None):
    """The emulator's display name; the active one's by default."""
    from . import sync_core
    return sync_core.STANDALONE_EMULATORS[key or active(settings)]['name']
