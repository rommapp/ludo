"""The shaders the in-game menu offers for games RetroArch plays.

A short list out of the packs RetroArch comes with, each as its video driver
wants it: 'slang' for vulkan, glcore and d3d, 'glsl' for the older gl. The
choice is kept per console in a file of Ludo's own and given to RetroArch as it
starts, so nothing of the player's is written. Until one is chosen, RetroArch
loads what the player set up in it, as always.
"""
import json
import logging
import os
from pathlib import Path

OFF, OWN = 'off', 'own'
KINDS = {'slang': ('shaders_slang', '.slangp'), 'glsl': ('shaders_glsl', '.glslp')}

# id -> where each kind has it. One after the other in the menu.
LOOKS = {
    'tv': {'slang': 'crt/crt-easymode', 'glsl': 'crt/crt-easymode'},
    'curved': {'slang': 'crt/crt-geom', 'glsl': 'crt/crt-geom'},
    'royale': {'slang': 'crt/crt-royale-fast'},
    'handheld': {'slang': 'handheld/lcd-grid-v2', 'glsl': 'handheld/lcd-grid-v2'},
    'smooth': {'slang': 'edge-smoothing/scalefx/scalefx', 'glsl': 'xbrz/xbrz-freescale'},
    'videotape': {'slang': 'vhs/VHSPro'},
    'royale_full': {'slang': 'crt/crt-royale', 'glsl': 'crt/crt-royale'},
}
# These take seconds to build, each time: previewed only when asked for.
HEAVY = ('royale_full',)


class Shaders:
    """`folder`: where RetroArch has its packs, as it writes it; `on_host`: the
    same as seen from here. `presets`: the folders it looks in for a preset of
    the player's, for the core `library` and the game `content`."""

    def __init__(self, folder, on_host, presets=(), library='', content=''):
        self.folder, self.on_host = str(folder or ''), Path(on_host or '.')
        self._presets, self._library = [Path(p) for p in presets], library
        self._content = Path(content) if content else None

    def path(self, look, kind):
        """What RetroArch is to load: '' for none, None when it isn't there."""
        if look == OFF:
            return ''
        if look == OWN:
            return self.own()
        rel = LOOKS.get(look, {}).get(kind)
        if not rel or not self.folder:
            return None
        pack, ext = KINDS[kind]
        if not (self.on_host / pack / (rel + ext)).is_file():
            return None
        return f'{self.folder}/{pack}/{rel}{ext}'

    def own(self):
        """The preset RetroArch would load by itself, or None. It looks for the
        game's, its folder's, the core's and the one for everything."""
        names = []
        if self._library:
            if self._content:
                names += [f'{self._library}/{self._content.stem}',
                          f'{self._library}/{self._content.parent.name}']
            names.append(f'{self._library}/{self._library}')
        for name in names + ['global']:
            for folder in self._presets:
                for _pack, ext in KINDS.values():
                    found = folder / (name + ext)
                    if found.is_file():
                        return str(found)
        return None

    def available(self, kind):
        """The ids there are, in order."""
        own = [OWN] if self.own() else []
        return [OFF, *own, *(k for k in LOOKS if self.path(k, kind))]


class Chosen:
    """Which shader each console has: {console: {'look', 'path'}}."""

    def __init__(self, path):
        self._path = Path(path)

    def _read(self):
        try:
            found = json.loads(self._path.read_text(encoding='utf-8'))
            return found if isinstance(found, dict) else {}
        except (OSError, ValueError):
            return {}

    @staticmethod
    def _key(platform):
        return str(platform or '').strip().lower()

    def get(self, platform):
        """{'look', 'path'}, or None where nothing was chosen."""
        found = self._read().get(self._key(platform))
        if not isinstance(found, dict) or not isinstance(found.get('path'), str):
            return None
        return found

    def set(self, platform, look, path):
        """`look` None forgets it. Raises OSError."""
        every, key = self._read(), self._key(platform)
        if not key:
            return
        if look is None:
            if every.pop(key, None) is None:
                return
        else:
            every[key] = {'look': look, 'path': path}
        self._path.parent.mkdir(parents=True, exist_ok=True)
        part = self._path.with_name(self._path.name + '.part')
        part.write_text(json.dumps(every, indent=1, sort_keys=True), encoding='utf-8')
        os.replace(part, self._path)


def same_picture(a, b):
    """Do two pictures of a paused game (PNG bytes) show the same? RetroArch's
    notice at the bottom doesn't count."""
    try:
        import io
        from PIL import Image, ImageChops, ImageStat
        one, two = (Image.open(io.BytesIO(x)).convert('RGB') for x in (a, b))
        if one.size != two.size:
            return False
        box = (0, 0, one.width, max(1, one.height * 9 // 10))
        diff = ImageStat.Stat(ImageChops.difference(one.crop(box), two.crop(box)))
        return sum(diff.mean) < 0.5
    except Exception as e:
        logging.debug(f'could not compare two pictures: {e}')
        return False


def busiest(raw, across=0.18, down=0.14):
    """The middle, as parts of its width and height, of the piece of a picture
    with the most to see: an empty sky shows little of a shader."""
    try:
        import io
        from PIL import Image, ImageFilter
        cols, rows = 48, 36
        small = Image.open(io.BytesIO(raw)).convert('L').resize((cols * 4, rows * 4))
        edges = small.filter(ImageFilter.FIND_EDGES).resize((cols, rows), Image.Resampling.BOX)
        cells = list(edges.tobytes())
        w, h = max(1, round(cols * across)), max(1, round(rows * down))
        best = (-1.0, 0, 0)
        # Not the rim, which some bend, nor the bottom, where RetroArch's notice is.
        for y in range(2, rows * 9 // 10 - h):
            for x in range(3, cols - 2 - w):
                # A cell that is all noise counts no more than a clear outline.
                seen = sum(min(cells[j * cols + i], 60) for j in range(y, y + h) for i in range(x, x + w))
                if seen > best[0]:
                    best = (seen, x, y)
        if best[0] <= 0:
            return 0.5, 0.5
        return (best[1] + w / 2) / cols, (best[2] + h / 2) / rows
    except Exception as e:
        logging.debug(f'could not look through a picture: {e}')
        return 0.5, 0.5
