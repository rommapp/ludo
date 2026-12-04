"""A library row says what every version of the game speaks, when the other
versions add to the tile's own: the language chip and the grids' language
filter ask about the game, not about the version that is its tile.

Run with:  pytest app/tests
"""
from ludo_app.backend import LudoBackend


def entry(rom, tmp_path):
    return LudoBackend._game_entry(dict(rom), tmp_path)


def test_one_version_says_it_all_and_adds_nothing(tmp_path):
    e = entry({'id': 1, 'name': 'G', 'platform_slug': 'snes', 'fs_name': 'G (USA).sfc',
               'regions': ['USA'], 'languages': ['en']}, tmp_path)
    assert 'all_languages' not in e and 'all_regions' not in e


def test_siblings_add_their_languages_and_regions(tmp_path):
    e = entry({'id': 1, 'name': 'G', 'platform_slug': 'snes', 'fs_name': 'G (USA).sfc',
               'regions': ['USA'], 'languages': ['English'],
               '_sibling_files': [{'id': 2, 'fs_name': 'G (Europe) (En,Fr,De).sfc',
                                   'regions': ['Europe'], 'languages': ['En', 'Fr', 'De']}],
               'sibling_roms': [{'id': 3, 'fs_name_no_ext': 'G (Japan)'}]}, tmp_path)
    assert e['all_languages'] == ['de', 'en', 'fr'], 'codes, whatever form RomM sent'
    assert e['all_regions'] == ['europe', 'japan', 'usa'], 'names, from metadata or filename tags'


def test_filenames_speak_when_romm_sent_nothing(tmp_path):
    e = entry({'id': 1, 'name': 'G', 'platform_slug': 'snes', 'fs_name': 'G (USA).sfc',
               '_region_save_siblings': [{'id': 2, 'fs_name': 'G (France).sfc'}],
               'files': [{'file_name': 'G (Europe) (En,Fr).sfc'}]}, tmp_path)
    assert e['all_languages'] == ['en', 'fr'] and e['all_regions'] == ['europe', 'france', 'usa']
