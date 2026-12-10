"""On-screen messages that the UI can translate.

A toast or a Recent Activity row is written in English here, but the player
may read the interface in another language. Msg is a str holding the English
text, so every existing consumer (logs, RetroArch's on-screen line, an older
UI, romm-retroarch-sync) keeps working unchanged, and also carries a key plus
values the UI looks up in its locale files (ui/app/locales/*.json).

    title = Msg('engine.saveUploaded', 'Save uploaded')
    body = Msg('engine.gamesRemovedLocally', f'{n} games removed locally', count=n)

Anything that builds a new string from a Msg (an f-string, slicing, a join)
gets a plain str back and loses the key, which simply means English on screen.
"""


class Msg(str):
    """English text, plus the locale key and values to translate it with."""

    def __new__(cls, key, english, **values):
        obj = str.__new__(cls, english)
        obj.key = key
        obj.values = {k: (v if isinstance(v, (int, float)) else str(v))
                      for k, v in values.items() if v is not None}
        return obj

    def __reduce__(self):
        return (_rebuild, (self.key, str(self), self.values))


def _rebuild(key, english, values):
    return Msg(key, english, **values)


def msg_fields(prefix, value):
    """The extra fields an event carries for `value`: {prefix}_key and
    {prefix}_vars when it is a Msg, nothing otherwise."""
    if isinstance(value, Msg):
        out = {f'{prefix}_key': value.key}
        if value.values:
            out[f'{prefix}_vars'] = dict(value.values)
        return out
    return {}
