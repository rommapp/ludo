"""One value of an emulator's settings file, read or changed in place.

The files belong to the emulators, so nothing here parses one and writes it
back: each format finds its value in the text and replaces that alone. A file
that doesn't look as expected is refused (LayoutError), never rewritten.

A key is a tuple, as deep as the format goes: ``('System', 'Language')`` in a
YAML file, ``('ppsspp_language',)`` in a RetroArch options file.
"""
import json
import os
import re
import shutil
import threading
from pathlib import Path


class LayoutError(ValueError):
    """The file isn't laid out the way this format is."""


# ── formats ─────────────────────────────────────────────────────────────────
# Each has get(text, key) -> the value, or None when it isn't there, and
# put(text, key, value) -> the new text; a value of None takes the entry out.

class _Lines:
    """Formats with one entry per line, in sections or not."""

    @classmethod
    def _find(cls, text, key):
        """(lines with their ends, index of the entry or None, where one
        would go or None when its section is missing)."""
        lines = text.splitlines(keepends=True)
        start, end = cls._section(lines, key[:-1])
        if start is None:
            return lines, None, None
        for i in range(start, end):
            if cls._name(lines[i]) == key[-1]:
                return lines, i, start
        return lines, None, start

    @classmethod
    def get(cls, text, key):
        lines, at, _ = cls._find(text, key)
        return None if at is None else cls._value(lines[at])

    @classmethod
    def put(cls, text, key, value):
        lines, at, room = cls._find(text, key)
        if at is None:
            if value is None:
                return text
            if room is None:
                raise LayoutError(f'no {"/".join(key[:-1])} section')
            eol = '\r\n' if lines and lines[0].endswith('\r\n') else '\n'
            if room and not lines[room - 1].endswith('\n'):
                lines[room - 1] += eol
            lines.insert(room, cls._indent(lines, room) + cls._line(key, value) + eol)
        elif value is None:
            del lines[at]
        else:
            body = lines[at].rstrip('\r\n')
            indent = body[:len(body) - len(body.lstrip())]
            lines[at] = indent + cls._line(key, value) + lines[at][len(body):]
        return ''.join(lines)

    @staticmethod
    def _indent(_lines, _room):
        """What an entry added at ``room`` starts with."""
        return ''


class CoreOptions(_Lines):
    """RetroArch's core options: ``key = "value"``."""

    @staticmethod
    def _section(lines, _path):
        return 0, len(lines)

    @staticmethod
    def _name(line):
        return line.partition('=')[0].strip()

    @staticmethod
    def _value(line):
        return line.partition('=')[2].strip().strip('"')

    @staticmethod
    def _line(key, value):
        return f'{key[-1]} = "{value}"'


class QtIni(_Lines):
    """Qt's settings files: ``[Section]`` then ``key=value``."""

    @staticmethod
    def _section(lines, path):
        start = None
        for i, line in enumerate(lines):
            line = line.strip()
            if start is None:
                if line == f'[{path[0]}]':
                    start = i + 1
            elif line.startswith('[') and line.endswith(']'):
                return start, i
        return start, len(lines)

    @staticmethod
    def _name(line):
        return line.partition('=')[0].strip()

    @staticmethod
    def _value(line):
        return line.partition('=')[2].strip()

    @staticmethod
    def _line(key, value):
        return f'{key[-1]}={value}'


class Yaml(_Lines):
    """The plain YAML emulators write: scalars, in one level of sections."""

    @classmethod
    def _section(cls, lines, path):
        if not path:
            # After the document's "---" when it has one.
            start = next((i + 1 for i, line in enumerate(lines)
                          if line.strip() == '---'), 0)
            return start, len(lines)
        start = next((i + 1 for i, line in enumerate(lines)
                      if re.match(rf'{re.escape(path[0])}:\s*(#.*)?$', line)), None)
        if start is None:
            return None, 0
        end = start
        while end < len(lines) and (cls._blank(lines[end]) or lines[end][0] in ' \t'):
            end += 1
        return start, end

    @staticmethod
    def _blank(line):
        line = line.strip()
        return not line or line.startswith('#')

    @classmethod
    def _find(cls, text, key):
        lines = text.splitlines(keepends=True)
        start, end = cls._section(lines, key[:-1])
        if start is None:
            return lines, None, None
        # Only at the section's own depth: a mapping further in can have an
        # entry of the same name.
        indent = cls._indent(lines, start) if len(key) > 1 else ''
        at = next((i for i in range(start, end)
                   if not cls._blank(lines[i]) and cls._name(lines[i]) == key[-1]
                   and re.match(r'[ \t]*', lines[i]).group() == indent), None)
        return lines, at, start

    @classmethod
    def _indent(cls, lines, room):
        """That of the section's first entry. None before the document's own."""
        if not room or lines[room - 1].strip() == '---':
            return ''
        first = next((line for line in lines[room:] if not cls._blank(line)), '')
        return re.match(r'[ \t]*', first).group() or '  '

    @staticmethod
    def _name(line):
        return line.partition(':')[0].strip().strip('"\'') if ':' in line else None

    @staticmethod
    def _value(line):
        value = re.sub(r'\s+#.*$', '', line.partition(':')[2]).strip()
        if len(value) > 1 and value[0] == value[-1] and value[0] in '"\'':
            value = value[1:-1]
        return value

    @staticmethod
    def _line(key, value):
        return f'{key[-1]}: {value}'


class Ini(QtIni):
    """``Key = Value`` in sections, as PCSX2 and Dolphin write. Neither minds
    the case of a name. A section that isn't there is added at the end."""

    @classmethod
    def _section(cls, lines, path):
        want, start = f'[{path[0]}]'.lower(), None
        for i, line in enumerate(lines):
            line = cls._head(line)
            if start is None:
                if line.lower() == want:
                    start = i + 1
            elif line.startswith('[') and line.endswith(']'):
                return start, i
        return start, len(lines)

    @staticmethod
    def _head(line):
        return line.strip()

    @classmethod
    def _find(cls, text, key):
        lines = text.splitlines(keepends=True)
        start, end = cls._section(lines, key[:-1])
        if start is None:
            return lines, None, None
        at = next((i for i in range(start, end) if '=' in lines[i]
                   and cls._name(lines[i]).lower() == key[-1].lower()), None)
        return lines, at, start

    @classmethod
    def put(cls, text, key, value):
        lines, _, room = cls._find(text, key)
        if room is None and value is not None:
            eol = '\r\n' if lines and lines[0].endswith('\r\n') else '\n'
            if text and not text.endswith('\n'):
                text += eol
            text += f'{eol if text else ""}[{".".join(key[:-1])}]{eol}'
        return super().put(text, key, value)

    @staticmethod
    def _line(key, value):
        return f'{key[-1]} = {value}'


class Toml(Ini):
    """The TOML that xemu and Xenia write: one scalar per line, in sections
    named like ``[display.quality]``. What is quoted stays so, and a comment
    after the value stays where it is. A new value is given as TOML."""

    _scalar = re.compile(r"""\s*("(?:[^"\\]|\\.)*"|'[^']*'|[^#]*?)\s*(#.*)?$""")

    @classmethod
    def _section(cls, lines, path):
        return super()._section(lines, ('.'.join(path),))

    @staticmethod
    def _head(line):
        line = line.strip()
        return line if not line.startswith('[') else line.partition('#')[0].strip()

    @classmethod
    def _parts(cls, line):
        m = cls._scalar.match(line.rstrip('\r\n').partition('=')[2])
        if not m:
            raise LayoutError('not a plain TOML value')
        return m.group(1)

    @classmethod
    def _value(cls, line):
        value = cls._parts(line)
        return value[1:-1] if value[:1] in ('"', "'") and len(value) > 1 else value

    @classmethod
    def put(cls, text, key, value):
        lines, at, _ = cls._find(text, key)
        if at is None or value is None:
            return super().put(text, key, value)
        old = cls._parts(lines[at])
        if old[:1] in ('"', "'") and value[:1] not in ('"', "'"):
            value = f'{old[0]}{value}{old[0]}'
        head, eq, rest = lines[at].partition('=')
        room = len(rest) - len(rest.lstrip(' \t'))
        # The comments stand in a column of their own.
        after = rest[room + len(old):]
        pad = len(after) - len(after.lstrip(' '))
        if after.lstrip(' ').startswith('#'):
            after = ' ' * max(1, pad + len(old) - len(value)) + after.lstrip(' ')
        lines[at] = f'{head}{eq}{rest[:room]}{value}{after}'
        return ''.join(lines)


class XmlAnyAttribute:
    """An attribute known by its name alone: ``('v-sync',)``. Not added."""

    @staticmethod
    def _match(text, key):
        return re.search(rf'<[A-Za-z][^<>]*?\s{re.escape(key[-1])}="([^"]*)"', text)

    @classmethod
    def get(cls, text, key):
        m = cls._match(text, key)
        return m.group(1) if m else None

    @classmethod
    def put(cls, text, key, value):
        m = cls._match(text, key)
        if value is None or not m:
            raise LayoutError(f'no {key[-1]} attribute')
        return f'{text[:m.start(1)]}{value}{text[m.end(1):]}'


class XmlTag:
    """The text of an element whose name the file has once, added at the end of
    the root when it's missing: ``('content', 'console_language')``."""

    @staticmethod
    def _match(text, key):
        tag = re.escape(key[-1])
        code = re.sub(r'<!--.*?-->', lambda m: ' ' * len(m.group()), text, flags=re.S)
        return re.search(rf'<{tag}\s*/>|<{tag}>([^<]*)</{tag}>', code)

    @classmethod
    def get(cls, text, key):
        m = cls._match(text, key)
        return (m.group(1) or '').strip() if m else None

    @classmethod
    def put(cls, text, key, value):
        m = cls._match(text, key)
        new = '' if value is None else f'<{key[-1]}>{value}</{key[-1]}>'
        if m:
            start, end = m.span()
            if value is None:       # its line goes too
                line = re.compile(r'[ \t]*').match(text, text.rfind('\n', 0, start) + 1)
                ends = re.compile(r'[ \t]*\r?\n').match(text, end)
                if line.end() == start and ends:
                    start, end = line.start(), ends.end()
            return text[:start] + new + text[end:]
        if value is None:
            return text
        close = text.rfind(f'</{key[0]}>')
        if close < 0:
            raise LayoutError(f'no <{key[0]}> element')
        return f'{text[:close]}    {new}\n{text[close:]}'


class XmlAttribute:
    """An attribute, wherever its element is: ``('system', 'sys-lang')``.
    One that isn't there is not added."""

    @staticmethod
    def _match(text, key):
        return re.search(rf'<{re.escape(key[0])}\b[^<>]*?\s{re.escape(key[1])}="([^"]*)"', text)

    @classmethod
    def get(cls, text, key):
        m = cls._match(text, key)
        return m.group(1) if m else None

    @classmethod
    def put(cls, text, key, value):
        m = cls._match(text, key)
        if value is None or not m:
            raise LayoutError(f'no {key[1]} attribute')
        return f'{text[:m.start(1)]}{value}{text[m.end(1):]}'


class Json:
    """A value of nested objects. Numbers and strings keep their type."""

    _decoder = json.JSONDecoder()
    _space = re.compile(r'[\s\ufeff]*')

    @classmethod
    def _skip(cls, text, at):
        return cls._space.match(text, at).end()

    @classmethod
    def _members(cls, text, at):
        """Each (name, start, end of the value) of the object opening at ``at``."""
        if text[at:at + 1] != '{':
            raise LayoutError('not a JSON object')
        at = cls._skip(text, at + 1)
        while text[at:at + 1] != '}':
            try:
                name, at = cls._decoder.raw_decode(text, at)
                at = cls._skip(text, at)
                if text[at:at + 1] != ':':
                    raise LayoutError('not a JSON object')
                start = cls._skip(text, at + 1)
                _, end = cls._decoder.raw_decode(text, start)
            except json.JSONDecodeError as e:
                raise LayoutError(str(e)) from None
            yield name, start, end
            at = cls._skip(text, end)
            if text[at:at + 1] == ',':
                at = cls._skip(text, at + 1)
            elif text[at:at + 1] != '}':
                raise LayoutError('not a JSON object')

    @classmethod
    def _find(cls, text, key):
        """(start, end) of the value, or (where its deepest object opens,
        how many names of the key lead there) when it isn't there."""
        at = cls._skip(text, 0)
        for depth, name in enumerate(key):
            span = next(((s, e) for n, s, e in cls._members(text, at) if n == name), None)
            if span is None:
                return None, (at, depth)
            at = span[0]
        return span, None

    @classmethod
    def get(cls, text, key):
        span, _ = cls._find(text, key)
        return json.loads(text[span[0]:span[1]]) if span else None

    @classmethod
    def put(cls, text, key, value):
        span, missing = cls._find(text, key)
        if span and value is not None:
            return text[:span[0]] + json.dumps(value) + text[span[1]:]
        if span:
            before = text[:text.rindex(json.dumps(key[-1]), 0, span[0])].rstrip()
            after = text[span[1]:]
            if after.lstrip().startswith(','):
                return before + after.lstrip()[1:]
            return (before[:-1] if before.endswith(',') else before) + after
        if value is None:
            return text
        at, depth = missing
        for name in reversed(key[depth + 1:]):
            value = {name: value}
        first = cls._skip(text, at + 1)
        comma = '' if text[first] == '}' else ','
        return f'{text[:at + 1]}\n{"  " * (depth + 1)}{json.dumps(key[depth])}: ' \
               f'{json.dumps(value)}{comma}{text[at + 1:]}'


# The names are saved on users' machines, with the values to put back.
FORMATS = {'core-options': CoreOptions, 'qt-ini': QtIni, 'yaml': Yaml, 'xml-tag': XmlTag,
           'xml-attribute': XmlAttribute, 'json': Json}


# ── the files themselves ────────────────────────────────────────────────────

def read(path):
    """The file's text, its line ends and any odd byte kept as they are."""
    with open(path, encoding='utf-8', errors='surrogateescape', newline='') as f:
        return f.read()


def write(path, text):
    """Put ``text`` in ``path`` in one go, so a crash leaves the old file or
    the new one. A link stays a link: what it points to is written. A file
    made read-only is the user's way of locking it, and is refused."""
    path = Path(os.path.realpath(path))
    if path.exists() and not os.access(path, os.W_OK):
        raise PermissionError(f'{path} is read-only')
    path.parent.mkdir(parents=True, exist_ok=True)
    # The desktop app and the plugin can write the same one at once.
    part = path.with_name(f'{path.name}.{os.getpid()}-{threading.get_ident()}.ludo-part')
    try:
        with open(part, 'w', encoding='utf-8', errors='surrogateescape', newline='') as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        if path.exists():
            shutil.copymode(path, part)
        os.replace(part, path)
    except OSError:
        part.unlink(missing_ok=True)
        raise
