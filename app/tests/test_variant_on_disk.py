"""A game on the device under another of its regions counts as downloaded.

Seen on the PC (Pokémon Stadium, RomM 6048): the French cartridge, folded
into the US entry as a sibling, was on disk and the entry still said not
downloaded, because only the main file was looked for. The sibling is now
found, recorded as a variant download, and it is the file that launches.

Run with:  pytest app/tests
"""
from pathlib import Path

from ludo_app.backend import LudoBackend, _downloaded_sibling

ROM = {
    'id': 6048, 'name': 'Pokemon Stadium', 'platform_slug': 'n64',
    'fs_name': 'Pokemon Stadium.zip',
    '_sibling_files': [{'id': 7718, 'name': 'Pokemon Stadium (France)',
                        'fs_name': 'Pokemon Stadium (France).n64'}],
}


def test_entry_not_downloaded_without_any_file(tmp_path):
    entry = LudoBackend._game_entry(dict(ROM), tmp_path)
    assert entry['is_downloaded'] is False
    assert '_variant_downloads' not in entry


def test_sibling_on_disk_makes_the_entry_downloaded(tmp_path):
    cart = tmp_path / 'n64' / 'Pokemon Stadium (France).n64'
    cart.parent.mkdir(parents=True)
    cart.write_bytes(b'\x80\x37\x12\x40' * 1024)
    assert _downloaded_sibling(ROM, tmp_path, 'n64')[0] == 7718

    entry = LudoBackend._game_entry(dict(ROM), tmp_path)
    assert entry['is_downloaded'] is True
    assert entry['local_path'] == str(cart)
    assert entry['_variant_downloads'] == {
        '7718': {'name': 'Pokemon Stadium (France)',
                 'file_name': 'Pokemon Stadium (France).n64', 'local_path': str(cart)}}

    # The launch path reads the record the same way a Ludo download left it.
    b = LudoBackend.__new__(LudoBackend)
    launched = b._variant_game({6048: entry}, 6048, 7718)
    assert launched and launched['rom_id'] == 7718 and launched['local_path'] == str(cart)


def test_main_file_wins_over_a_sibling(tmp_path):
    (tmp_path / 'n64').mkdir()
    for name in ('Pokemon Stadium.zip', 'Pokemon Stadium (France).n64'):
        (tmp_path / 'n64' / name).write_bytes(b'x' * 4096)
    entry = LudoBackend._game_entry(dict(ROM), tmp_path)
    assert entry['local_path'].endswith('Pokemon Stadium.zip')
    assert '_variant_downloads' not in entry
