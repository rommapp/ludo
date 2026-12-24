"""Which libretro cores run which platform, read from RetroArch's .info files.

Every core ships an .info file whose `database` field names the systems it runs
("Sega - Model 3", "Nintendo - Game Boy|Nintendo - Game Boy Color"). Reading
them means a newly released core is found without a code change; the only
table kept by hand is LIBRETRO_DB_BY_FOLDER below, which changes when a new
platform appears, not when a new core does.

The hand-tuned lists in sync_core still decide the ORDER (FBNeo before MAME,
software PSX cores before _hw); this index only adds cores they don't name.
"""

import os
import re
import zipfile
from pathlib import Path

# ES-DE folder name (sync_core.platform_folder_name) -> libretro database names.
# The names are the `database` values in the .info files, verbatim.
LIBRETRO_DB_BY_FOLDER = {
    '32x': ['Sega - 32X'],
    '3do': ['The 3DO Company - 3DO'],
    '3ds': ['Nintendo - Nintendo 3DS'],
    'amiga': ['Commodore - Amiga'],
    'amigacd32': ['Commodore - CD32'],
    'amstradcpc': ['Amstrad - CPC'],
    'gx4000': ['Amstrad - GX4000'],
    'appleii': ['Apple - II'],
    'arcade': ['FBNeo - Arcade Games', 'MAME'],
    'arcadia': ['Emerson - Arcadia 2001'],
    'arduboy': ['Arduboy Inc - Arduboy'],
    'atari2600': ['Atari - 2600'],
    'atari5200': ['Atari - 5200'],
    'atari7800': ['Atari - 7800'],
    'atari800': ['Atari - 8-bit Family'],
    'atari8bit': ['Atari - 8-bit Family'],
    'atarist': ['Atari - ST'],
    'atomiswave': ['Atomiswave'],
    'c64': ['Commodore - 64'],
    'cassettevision': ['Epoch - Cassette Vision'],
    'cdi': ['Philips - CD-i'],
    'cdtv': ['Commodore - CDTV'],
    'channelf': ['Fairchild - Channel F'],
    'coleco': ['Coleco - ColecoVision'],
    'colecovision': ['Coleco - ColecoVision'],
    'cpet': ['Commodore - PET'],
    'dos': ['DOS'],
    'dreamcast': ['Sega - Dreamcast'],
    'dsi': ['Nintendo - Nintendo DSi'],
    'enterprise': ['Enterprise - 128'],
    'fbneo': ['FBNeo - Arcade Games'],
    'fds': ['Nintendo - Family Computer Disk System'],
    'gb': ['Nintendo - Game Boy'],
    'gba': ['Nintendo - Game Boy Advance'],
    'gbc': ['Nintendo - Game Boy Color'],
    'gc': ['Nintendo - GameCube'],
    'genesis': ['Sega - Mega Drive - Genesis'],
    'megadrive': ['Sega - Mega Drive - Genesis'],
    'gg': ['Sega - Game Gear'],
    'intellivision': ['Mattel - Intellivision'],
    'j2me': ['Mobile - J2ME', 'J2ME'],
    'jaguar': ['Atari - Jaguar'],
    'lowresnx': ['LowRes NX'],
    'lynx': ['Atari - Lynx'],
    'mame': ['MAME'],
    'megaduck': [],
    'model3': ['Sega - Model 3'],
    'msx': ['Microsoft - MSX'],
    'msx2': ['Microsoft - MSX2'],
    'n3ds': ['Nintendo - Nintendo 3DS'],
    'n64': ['Nintendo - Nintendo 64'],
    'n64dd': ['Nintendo - Nintendo 64DD'],
    'naomi': ['Sega - Naomi'],
    'naomi2': ['Sega - Naomi 2'],
    'nds': ['Nintendo - Nintendo DS'],
    'neogeo': ['SNK - Neo Geo'],
    'neogeocd': ['SNK - Neo Geo CD'],
    'nes': ['Nintendo - Nintendo Entertainment System'],
    'ngp': ['SNK - Neo Geo Pocket'],
    'ngpc': ['SNK - Neo Geo Pocket Color'],
    'nuon': ['VM Labs - NUON'],
    'odyssey2': ['Magnavox - Odyssey2'],
    'pc88': ['NEC - PC-88'],
    'pc8800': ['NEC - PC-88'],
    'pc98': ['NEC - PC-98'],
    'pc9800': ['NEC - PC-98'],
    'pcengine': ['NEC - PC Engine - TurboGrafx 16'],
    'pcenginecd': ['NEC - PC Engine CD - TurboGrafx-CD'],
    'pcfx': ['NEC - PC-FX'],
    'pico': ['Sega - PICO'],
    'pico8': ['PICO-8'],
    'plus4': ['Commodore - Plus-4'],
    'pokemini': ['Nintendo - Pokemon Mini'],
    'ps2': ['Sony - PlayStation 2'],
    'ps3': ['Sony - PlayStation 3'],
    'psp': ['Sony - PlayStation Portable'],
    'psvita': ['Sony - PlayStation Vita'],
    'psx': ['Sony - PlayStation'],
    'satellaview': ['Nintendo - Satellaview'],
    'saturn': ['Sega - Saturn'],
    'vita': ['Sony - PlayStation Vita'],
    'scd': ['Sega - Mega-CD - Sega CD'],
    'segacd': ['Sega - Mega-CD - Sega CD'],
    'scummvm': ['ScummVM'],
    'sg1000': ['Sega - SG-1000'],
    'sharpx1': ['Sharp - X1'],
    'sms': ['Sega - Master System - Mark III'],
    'mastersystem': ['Sega - Master System - Mark III'],
    'snes': ['Nintendo - Super Nintendo Entertainment System'],
    'stv': ['Sega - ST-V'],
    'sufami': ['Nintendo - Sufami Turbo'],
    'supercassettevision': ['Epoch - Super Cassette Vision'],
    'supergrafx': ['NEC - PC Engine SuperGrafx'],
    'supervision': ['Watara - Supervision'],
    'tg16': ['NEC - PC Engine - TurboGrafx 16'],
    'tgcd': ['NEC - PC Engine CD - TurboGrafx-CD'],
    'tic80': ['TIC-80'],
    'uzebox': ['Uzebox'],
    'vb': ['Nintendo - Virtual Boy'],
    'vectrex': ['GCE - Vectrex'],
    'vic20': ['Commodore - VIC-20'],
    'videopac': ['Philips - Videopac+'],
    'wasm4': ['WASM-4'],
    'wii': ['Nintendo - Wii'],
    'wiiu': ['Nintendo - Wii U'],
    'wonderswan': ['Bandai - WonderSwan'],
    'wonderswancolor': ['Bandai - WonderSwan Color'],
    'wsc': ['Bandai - WonderSwan Color'],
    'xbox': ['Microsoft - Xbox'],
    'x68000': ['Sharp - X68000'],
    'zmachine': ['Infocom - Z-Machine'],
    'zx81': ['Sinclair - ZX 81'],
    'zx': ['Sinclair - ZX Spectrum', 'Sinclair - ZX Spectrum +3'],
    'zxspectrum': ['Sinclair - ZX Spectrum', 'Sinclair - ZX Spectrum +3'],
    # Other ES-DE spellings of the same systems.
    'apple2': ['Apple - II'],
    'atarijaguar': ['Atari - Jaguar'],
    'atarilynx': ['Atari - Lynx'],
    'atarixe': ['Atari - 8-bit Family'],
    'cdimono1': ['Philips - CD-i'],
    'cps1': ['FBNeo - Arcade Games', 'MAME'],
    'cps2': ['FBNeo - Arcade Games', 'MAME'],
    'cps3': ['FBNeo - Arcade Games', 'MAME'],
    'gameandwatch': ['Handheld Electronic Game'],
    'moto': ['Thomson - MOTO'],
    'msxturbor': ['Microsoft - MSX2'],
    'samcoupe': ['SAM coupe'],
    'scv': ['Epoch - Super Cassette Vision'],
    'sega32x': ['Sega - 32X'],
    'sfc': ['Nintendo - Super Nintendo Entertainment System'],
    'sg-1000': ['Sega - SG-1000'],
    'nomad': ['Sega - Mega Drive - Genesis'],  # Sega's handheld Genesis
}

# Folders Ludo knows that no libretro database names: standalone emulators
# (switch, …), MAME-only computers, or systems with no core.
# test_core_info_lookup fails when a folder is in neither table, so a new
# platform can't silently miss the .info lookup.
NO_LIBRETRO_DB = frozenset([
    'adam', 'android', 'apple2gs', 'archimedes', 'astrocde', 'atarijaguarcd',
    'bbcmicro', 'c128', 'casioloopy', 'coco', 'crvision', 'daphne', 'dragon32',
    'electron', 'fm7', 'fmtowns', 'gamate', 'gamecom', 'gmaster', 'gp32',
    'hyperneogeo64', 'jaguarcd', 'mac', 'model2', 'playdate', 'playdia',
    'ps4', 'pv1000', 'supracan', 'switch', 'switch2', 'ti83', 'ti99',
    'windows', 'xbox360', 'zxnext',
])

_DB_RE = re.compile(r'^\s*database\s*=\s*"([^"]*)"', re.M)
_EXT_RE = re.compile(r'^\s*supported_extensions\s*=\s*"([^"]*)"', re.M)
_EXPERIMENTAL_RE = re.compile(r'^\s*is_experimental\s*=\s*"true"', re.M)
_SUFFIX = '_libretro.info'


def _add(index, core, text, experimental, extensions):
    # *_launcher cores only hand off to a standalone emulator (dolphin_launcher).
    if core.endswith('_launcher'):
        return
    m = _DB_RE.search(text)
    if not m:
        return
    if _EXPERIMENTAL_RE.search(text):
        experimental.add(core)
    if extensions is not None:
        e = _EXT_RE.search(text)
        exts = {x.strip().lower() for x in (e.group(1) if e else '').split('|') if x.strip()}
        if exts:
            extensions[core] = frozenset(exts)
    for db in m.group(1).split('|'):
        db = db.strip()
        if db and db.lower() != 'null':
            cores = index.setdefault(db, [])
            if core not in cores:
                cores.append(core)


def build_index(info_dirs=(), info_zip=None, extensions=None):
    """{database name: [core, ...]} from .info files in info_dirs and, for
    cores not found there, the buildbot's info.zip bundle. Core names are
    filenames minus `_libretro.info`, matching get_available_cores' keys.
    When `extensions` is a dict, it is filled with {core: frozenset of file
    types} for cores whose .info lists any.
    Never raises: unreadable files and a bad zip are skipped."""
    index = {}
    seen = set()
    experimental = set()
    for d in info_dirs:
        try:
            entries = sorted(Path(d).glob('*' + _SUFFIX))
        except OSError:
            continue
        for f in entries:
            core = f.name[:-len(_SUFFIX)]
            if core in seen:
                continue
            try:
                _add(index, core, f.read_text(errors='ignore'), experimental, extensions)
            except OSError:
                continue
            seen.add(core)
    if info_zip and os.path.isfile(info_zip):
        try:
            with zipfile.ZipFile(info_zip) as z:
                for name in sorted(z.namelist()):
                    base = name.rsplit('/', 1)[-1]
                    if not base.endswith(_SUFFIX):
                        continue
                    core = base[:-len(_SUFFIX)]
                    if core in seen:
                        continue
                    _add(index, core, z.read(name).decode('utf-8', 'ignore'), experimental, extensions)
                    seen.add(core)
        except (OSError, zipfile.BadZipFile):
            pass
    # Experimental cores go last; sorted() is stable, so file order holds otherwise.
    for db, cores in index.items():
        index[db] = sorted(cores, key=lambda c: c in experimental)
    return index


def cores_for_folder(index, folder):
    """Cores the index says run this ES-DE folder's platform, in file order."""
    out = []
    for db in LIBRETRO_DB_BY_FOLDER.get((folder or '').lower(), []):
        for c in index.get(db, []):
            if c not in out:
                out.append(c)
    return out


# RetroArch unpacks these itself for most cores, and a folder is a multi-file
# game; neither says anything about which core fits.
_NEUTRAL_EXTS = {'', 'zip', '7z'}


def core_accepts(extensions, core, rom_path):
    """False only when the core's .info lists file types and this file's isn't
    one of them. Unknown cores, folders and zip/7z always pass."""
    if not rom_path:
        return True
    ext = os.path.splitext(str(rom_path))[1].lstrip('.').lower()
    if ext in _NEUTRAL_EXTS or os.path.isdir(str(rom_path)):
        return True
    exts = extensions.get(core)
    return not exts or ext in exts
