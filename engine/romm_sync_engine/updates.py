"""What the update sources share: core_updates, flatpak_updates and
standalone_updates.

A source has a ``group``, ``check()``, which returns its items, and
``update(item, progress)``, which returns failure()'s answer or {'success':
True}, with 'latest' when the version installed is known, and 'unchanged' when
there was nothing left to do.

It can also go back to the version an update replaced (see previous.py):
``rollbacks()`` returns an item for each, whose ``latest`` is that version and
``since`` when it was replaced, in seconds since 1970, and
``rollback(item, progress)`` answers as update() does. ``forget(item)`` frees
the room it takes.

An item is {'id', 'group', 'name', 'current', 'latest', 'size'}. ``current`` is
'' and ``size`` 0 when unknown. Some also have ``system`` (installed for the
whole system), ``open_after`` (has to be opened once to finish) or ``held`` (the
user went back from this very version).

progress(percent or None, done=0, total=0) is told how far the download is, in
bytes. It may raise Interrupted.
"""
import logging
import re
import zipfile

import requests

log = logging.getLogger(__name__)

ROOM = 64 << 20      # left free on the disk
# Seconds GitHub's answer is good for: it takes 60 questions an hour from one
# address, and a check asks it several.
GITHUB_ANSWER_LASTS = 300

# How a full disk is said by the system and by flatpak.
_NO_SPACE = re.compile(r'(no|not enough|insufficient)( free| disk)? space', re.I)
# How flatpak says that it could not reach a remote.
_OFFLINE = re.compile(r'resolve host|unreachable|unable to load summary|timed? ?out'
                      r'|connection (refused|reset|failed)|could(n.t| not) connect', re.I)


class CheckFailed(Exception):
    """The online side could not be asked; what was known before still holds.

    When only some could not, ``items`` are the updates of the others and
    ``unknown`` the ids nothing new is known about."""

    def __init__(self, why, items=(), unknown=None):
        super().__init__(why)
        self.items, self.unknown = list(items), unknown


# Why an update failed, as far as the user can be told; '' for the rest, which
# only the log tells. 'system': not from here, only from the desktop.
REASONS = ('space', 'damaged', 'unusable', 'gone', 'offline', 'system')


class UpdateFailed(Exception):
    """An update given up, the old version kept. ``why``: one of REASONS or ''."""

    def __init__(self, why, message):
        super().__init__(message)
        self.why = why


class Interrupted(BaseException):
    """Raised by a progress callback to give an update up: a game started.
    Not an Exception, so nothing on the way takes it for a failed download."""


def failure(error, why=''):
    """update()'s answer for an exception, or for a message."""
    message = str(error) or type(error).__name__
    why = why or getattr(error, 'why', '')
    if not why:
        if _NO_SPACE.search(message):
            why = 'space'
        elif (isinstance(error, (CheckFailed, requests.RequestException))
                or _OFFLINE.search(message)):
            why = 'offline'
        elif isinstance(error, zipfile.BadZipFile):
            why = 'damaged'
    return {'success': False, 'message': message, 'why': why}


def https_only(response):
    """HTTPS is what vouches for an answer: no redirect may leave it, even for
    one step."""
    for r in (*response.history, response):
        if not r.url.startswith('https://'):
            response.close()
            raise CheckFailed(f'{r.url}: not HTTPS')


def gather(finds):
    """The items of ``{id: function giving an item or None}``. One that can't
    be asked doesn't hide the others: see CheckFailed."""
    items, failed = [], {}
    for id_, find in finds.items():
        try:
            item = find()
        except CheckFailed as e:
            failed[id_] = str(e)
        except Exception as e:
            log.error("[EMU-UPDATE] %s: %s", id_, e, exc_info=True)
            failed[id_] = f'{id_}: {e}'
        else:
            if item:
                items.append(item)
    if failed:
        raise CheckFailed('; '.join(failed.values()), items, set(failed))
    return items
