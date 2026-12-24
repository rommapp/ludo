"""The Updates & DLC section of a PS3 game: what is offered, fetching what is
missing without the game, and installing the choice.

Packages and RPCS3 are the stand-ins of engine/tests/test_ps3_packages.py.
"""
import asyncio
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'engine/tests'))

import test_ps3_packages as packages  # noqa: E402
from ludo_app import ps3_add_ons  # noqa: E402
from ludo_app.backend import LudoBackend  # noqa: E402
from ludo_app.host import HostProfile  # noqa: E402
from romm_sync_engine import ps3_games, ps3_install, ps3_link, ps3_packages  # noqa: E402

ROM, T = 309, packages.T
pkg, RAP = packages.pkg, packages.RAP
FILES = {
    'update/G_01.05.pkg': pkg('UP', {'eboot': '105'}, '01.05'),
    'update/G_01.06.pkg': pkg('UP', {'eboot': '106'}, '01.06', '01.05'),
    'update/G_02.00.pkg': pkg('UP', {'eboot': '200'}, '02.00', '01.06'),
    'dlc/Car/Car.pkg': pkg('CAR', {'car': 'c'}, drm=2),
    'dlc/Car/Car.rap': RAP,
    'dlc/Track/Track.pkg': pkg('TRACK', {'track': 't'}),
}


class Server:
    """RomM, holding FILES; what was asked of it in ``fetched``."""
    authenticated, base_url = True, 'http://romm'

    def __init__(self, files):
        self.files, self.fetched = files, []
        self.session = SimpleNamespace(get=lambda *a, **k: SimpleNamespace(
            status_code=200, json=lambda: {'fs_name': 'G', 'files': [
                {'id': n, 'file_name': Path(p).name, 'category': p.split('/')[0],
                 'file_path': f'roms/ps3/G/{Path(p).parent.as_posix()}',
                 'file_size_bytes': len(data)}
                for n, (p, data) in enumerate(self.files.items(), 1)]}))

    def download_rom(self, rom_id, name, dest, progress_callback=None, file_ids=None):
        self.fetched.append(name)
        data = list(self.files.values())[int(file_ids) - 1]
        assert self.files[name] == data
        progress_callback({'progress': 1.0})
        packages.write(dest / name, data)
        return True, ''


@pytest.fixture
def ps3(monkeypatch, tmp_path):
    """A backend with one downloaded PS3 game, RPCS3 and an empty drive."""
    monkeypatch.setenv('HOME', str(tmp_path))
    b = LudoBackend(host=HostProfile('1.0.0', '-x86_64.AppImage', Path('/tmp/rt'), 'desktop'))
    game, drive = tmp_path / 'roms/ps3/G', tmp_path / 'rpcs3/dev_hdd0'
    packages.write(game / 'PS3_DISC.SFB', b'x')
    packages.write(game / 'PS3_GAME/PARAM.SFO', packages.param_sfo(TITLE_ID=T))
    entry = {'rom_id': ROM, 'name': 'G', 'platform_slug': 'ps3', 'is_downloaded': True,
             'local_path': str(game)}
    monkeypatch.setattr(b, '_games_index', lambda: {ROM: entry})
    b._romm_client = Server(dict(FILES))
    b._retroarch = SimpleNamespace(
        ps3_installer=lambda: ('/a/rpcs3.AppImage', drive, ''),
        ps3_running=lambda: False, _host_subprocess_env=lambda: None,
        ps3_link=lambda: ps3_link.Link(None, drive, tmp_path / 'link.json',
                                       lambda: False, tmp_path / 'lock'))
    run, _commands = packages.rpcs3()
    real = ps3_install.install
    monkeypatch.setattr(ps3_install, 'install', lambda *a, **k: real(*a, **{**k, 'run': run}))
    b.game, b.drive, b.entry = game, drive, entry
    return b


def here(ps3, *names):
    for n in names:
        packages.write(ps3.game / n, FILES[n])


def state(ps3):
    return asyncio.run(ps3.ps3_add_ons(ROM))


def choose(ps3, *a):
    return asyncio.run(ps3.set_ps3_add_ons(ROM, *a))


def in_drive(ps3):
    folder = ps3.drive / 'game' / T
    return {n: d.decode() for n, d in packages.tree(folder).items() if n != 'PARAM.SFO'}


def test_what_is_here_and_what_romm_has(ps3):
    here(ps3, 'update/G_01.05.pkg')
    # An older copy, empty when it was downloaded.
    packages.write(ps3.game / 'dlc/Car/Car.pkg', b'')
    here(ps3, 'dlc/Car/Car.rap')
    s = state(ps3)
    assert [u['version'] for u in s['updates']] == ['01.05']
    assert [(u['version'], u['count']) for u in s['server_updates']] == [('01.06', 1), ('02.00', 2)]
    assert s['server_updates'][1]['size'] == sum(
        len(FILES[f'update/G_{v}.pkg']) for v in ('01.06', '02.00'))
    assert [d['file_name'] for d in s['server_dlc']] == ['Car', 'Track']
    assert s['installed'] is None and s['why_not'] == ''
    assert s['problems'] == [{'file_name': 'Car.pkg', 'why': 'empty'}]


def test_only_what_is_missing_is_fetched(ps3):
    here(ps3, 'update/G_01.05.pkg', 'dlc/Track/Track.pkg')
    track = state(ps3)['dlc'][0]['id']
    assert choose(ps3, '02.00', [track, 'dlc/Car']) == {'status': 'ok'}
    assert ps3._romm_client.fetched == [
        'update/G_01.06.pkg', 'update/G_02.00.pkg', 'dlc/Car/Car.pkg', 'dlc/Car/Car.rap']
    assert in_drive(ps3) == {'eboot': '200', 'car': 'c', 'track': 't'}
    s = state(ps3)
    assert s['installed']['version'] == '02.00' and all(d['enabled'] for d in s['dlc'])
    assert not s['server_updates'] and not s['server_dlc'] and not ps3._ps3_add_ons.progress
    # Another choice needs nothing more from RomM.
    ps3._romm_client.fetched.clear()
    assert choose(ps3, '01.05', []) == {'status': 'ok'}
    assert in_drive(ps3) == {'eboot': '105'} and not ps3._romm_client.fetched
    assert choose(ps3, '', []) == {'status': 'ok'}
    assert in_drive(ps3) == {}


def test_an_older_one_missing_here_is_fetched_for_a_newer_one_that_is_here(ps3):
    here(ps3, 'update/G_01.05.pkg', 'update/G_02.00.pkg')
    assert [(u['version'], u['count']) for u in state(ps3)['updates']] == [('01.05', 0), ('02.00', 1)]
    assert choose(ps3, '02.00', []) == {'status': 'ok'}
    assert ps3._romm_client.fetched == ['update/G_01.06.pkg']


def test_dlc_can_be_turned_off_without_any_update(ps3):
    # A real DLC says the version of the game as released.
    sfo = packages.param_sfo(APP_VER='01.00', TITLE_ID=T).decode('latin1')
    ps3._romm_client.files = {}
    packages.write(ps3.game / 'dlc/A/a.pkg', pkg('A', {'a': '1', 'PARAM.SFO': sfo}))
    packages.write(ps3.game / 'dlc/B/b.pkg', pkg('B', {'b': '1', 'PARAM.SFO': sfo}))
    assert ps3._ps3_add_ons.install_downloaded(ROM, ps3.game) == ''
    s = state(ps3)
    assert (s['installed']['version'], s['installed']['update']) == ('01.00', '')
    assert choose(ps3, s['installed']['update'], [s['dlc'][0]['id']]) == {'status': 'ok'}
    assert in_drive(ps3) == {'a': '1'}


def test_progress_says_which_choice_it_is_for(ps3, monkeypatch):
    here(ps3, *FILES)
    seen, real = [], ps3_install.install

    def install(*args, **kw):
        seen.append(ps3._ps3_add_ons.progress[ROM]['what'])
        return real(*args, **kw)
    monkeypatch.setattr(ps3_install, 'install', install)
    track = next(d['id'] for d in state(ps3)['dlc'] if d['file_name'] == 'Track.pkg')
    for version, dlc in (('01.06', []), ('01.06', [track]), ('02.00', [track]), ('02.00', [])):
        assert choose(ps3, version, dlc) == {'status': 'ok'}
    assert seen == ['update', 'dlc', 'update', 'dlc']


def test_the_disc_s_own_update_is_not_put_over_a_newer_one(ps3):
    """RPCS3 installs INSDIR's package at the first start, and refuses to start
    the game when a newer update is there (Gran Turismo 5)."""
    packages.write(ps3.game / 'PS3_GAME/PARAM.SFO',
                   packages.param_sfo(TITLE_ID=T, APP_VER='01.00'))
    disc = ps3.game / 'PS3_GAME/INSDIR/DATA000.PKG'
    packages.write(disc, pkg('DISC', {'eboot': 'disc'}, '01.06'))
    here(ps3, *FILES)
    lock = ps3.drive / 'game/\uff04locks' / f'{T}_v01.00'
    launch = str(ps3.game / 'PS3_DISC.SFB')

    def play():
        assert asyncio.run(ps3._ready_to_boot(ps3.entry, launch)) == (launch, None)
        return lock.exists()
    assert play(), "the newest update covers the disc's"
    choose(ps3, '01.05', [])
    assert play(), "an older one was chosen: it stays"
    choose(ps3, '', [])
    assert not play(), "as released: RPCS3 installs what the disc brings"
    # What the user installed by hand counts too, once it is new enough.
    ps3_install.remove_own(ps3.drive, T, ps3_install.records_dir(), lambda: False)
    for version, want in (('01.05', False), ('02.10', True)):
        packages.write(ps3.drive / 'game' / T / 'PARAM.SFO',
                       packages.param_sfo(APP_VER=version, TITLE_ID=T))
        assert play() is want
    lock.unlink()
    packages.write(disc, pkg('DATA', {'level': '1'}))
    assert not play(), "a package that is no update is left to RPCS3"


def test_an_encrypted_disc_is_said_not_launched(ps3):
    eboot = ps3.game / 'PS3_GAME/USRDIR/EBOOT.BIN'
    launch = str(ps3.game / 'PS3_DISC.SFB')
    packages.write(eboot, b'\xddQ\x97\xbf' * 99)
    path, why = asyncio.run(ps3._ready_to_boot(ps3.entry, launch))
    assert path is None and 'encrypted' in why
    for good in (b'SCE\0' * 9, b'\x7fELF' * 9):
        packages.write(eboot, good)
        assert asyncio.run(ps3._ready_to_boot(ps3.entry, launch)) == (launch, None)
    # RetroDECK keeps its own ways.
    packages.write(eboot, b'\xddQ\x97\xbf' * 99)
    ps3._retroarch.ps3_installer = lambda: (None, None, 'retrodeck')
    assert asyncio.run(ps3._ready_to_boot(ps3.entry, launch)) == (launch, None)


def test_a_damaged_archive_does_not_stop_the_disc(ps3, tmp_path):
    path = ps3.game / 'dlc/x.zip'
    path.parent.mkdir(parents=True)
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr('x.pkg', pkg('CAR', {'car': 'c' * 200000}))
    raw = bytearray(path.read_bytes())
    raw[150000] ^= 1
    path.write_bytes(raw)
    launch = str(ps3.game / 'PS3_DISC.SFB')
    assert asyncio.run(ps3._ready_to_boot(ps3.entry, launch)) == (launch, None)
    assert 'damaged' in ps3._ps3_add_ons.install_downloaded(ROM, ps3.game)


def test_an_update_named_without_its_version(ps3):
    ps3._romm_client.files = {'update/patch.pkg': FILES['update/G_01.05.pkg']}
    assert state(ps3)['server_updates'][0]['version'] == ''
    assert choose(ps3, 'update/patch.pkg', []) == {'status': 'ok'}
    assert state(ps3)['installed']['version'] == '01.05'


def test_a_zipped_dlc_from_romm(ps3, tmp_path):
    with zipfile.ZipFile(tmp_path / 'z.zip', 'w') as z:
        z.writestr('in/Car.pkg', FILES['dlc/Car/Car.pkg'])
        z.writestr('in/Car.rap', RAP)
    ps3._romm_client.files = {'dlc/Car.zip': (tmp_path / 'z.zip').read_bytes()}
    assert choose(ps3, '', ['dlc/Car']) == {'status': 'ok'}
    assert in_drive(ps3) == {'car': 'c'}


def test_a_link_missing_from_romm_too(ps3):
    here(ps3, 'update/G_01.05.pkg')
    del ps3._romm_client.files['update/G_01.06.pkg']
    r = choose(ps3, '02.00', [])
    assert (r['status'], r['version']) == ('missing', '01.06')
    assert in_drive(ps3) == {}


def test_a_version_put_there_by_hand_is_asked_about_first(ps3):
    folder = ps3.drive / 'game' / T
    packages.write(folder / 'PARAM.SFO', packages.param_sfo(APP_VER='01.06', TITLE_ID=T))
    packages.write(folder / 'eboot', b'by hand')
    assert state(ps3)['installed'] == {
        'version': '01.06', 'update': '01.06', 'dlc': [], 'managed': False}
    assert choose(ps3, '02.00', []) == {'status': 'foreign', 'version': '01.06'}
    assert not ps3._romm_client.fetched and in_drive(ps3) == {'eboot': 'by hand'}
    # A download never touches it either.
    here(ps3, *FILES)
    assert ps3._ps3_add_ons.install_downloaded(ROM, ps3.game) == ''
    ps3._ps3_add_ons.forget(ps3.entry)
    assert in_drive(ps3) == {'eboot': 'by hand'}
    assert choose(ps3, '02.00', [], True) == {'status': 'ok'}
    assert in_drive(ps3) == {'eboot': '200'}
    assert (ps3.drive.parent / ps3_install.KEPT / T / 'eboot').read_bytes() == b'by hand'


def test_a_download_is_installed_whole_and_goes_with_the_game(ps3):
    here(ps3, *FILES)
    (ps3.game / 'dlc/Car/Car.rap').unlink()
    seen = []
    assert ps3._ps3_add_ons.install_downloaded(ROM, ps3.game, seen.append) == ''
    assert in_drive(ps3) == {'eboot': '200', 'track': 't'}, "the DLC without its licence is left out"
    assert seen[-1] == 100
    assert state(ps3)['dlc'][0]['no_licence'] is True
    save = ps3.drive / 'home/00000001/savedata' / f'{T}-S' / 'DATA'
    packages.write(save, b'mine')
    packages.write(ps3.drive / 'game' / T / 'written', b'by the game')
    ps3._ps3_add_ons.forget(ps3.entry)
    assert in_drive(ps3) == {'written': 'by the game'} and save.read_bytes() == b'mine'


def test_an_empty_drive_is_linked_before_anything_goes_in_it(ps3, tmp_path):
    """Or the user is asked which of two drives to keep, for no reason."""
    core = tmp_path / 'core/dev_hdd0'
    packages.write(core / 'home/00000001/savedata/S/D', b'saved')
    ps3.drive.parent.mkdir(parents=True)
    link = ps3_link.Link(core, ps3.drive, tmp_path / 'link.json', lambda: False, tmp_path / 'lock')
    ps3._retroarch.ps3_link = lambda: link
    here(ps3, *FILES)
    assert ps3._ps3_add_ons.install_downloaded(ROM, ps3.game) == ''
    assert ps3.drive.resolve() == core.resolve()
    assert in_drive(ps3) == {'eboot': '200', 'car': 'c', 'track': 't'}


def test_a_dlc_whose_package_was_deleted_is_not_dropped_in_silence(ps3):
    here(ps3, *FILES)
    ps3._romm_client.files = {}
    track = next(d['id'] for d in state(ps3)['dlc'] if d['file_name'] == 'Track.pkg')
    assert choose(ps3, '01.05', [track]) == {'status': 'ok'}
    (ps3.game / 'dlc/Track/Track.pkg').unlink()
    assert [(d['id'], d.get('gone')) for d in state(ps3)['dlc'] if d['enabled']] == [(track, True)]
    r = choose(ps3, '01.06', [track])
    assert (r['status'], r['file_name']) == ('gone', track)
    assert in_drive(ps3) == {'eboot': '105', 'track': 't'}
    assert choose(ps3, '01.06', []) == {'status': 'ok'}
    assert in_drive(ps3) == {'eboot': '106'}


def test_an_install_at_launch_shows_how_far_it_is(ps3, monkeypatch):
    here(ps3, *FILES)
    seen, real = [], ps3._show_unpacking
    monkeypatch.setattr(ps3, '_show_unpacking', lambda rom_id, pct: (
        real(rom_id, pct), seen.append(ps3._download_progress[rom_id]['percent'])))
    asyncio.run(ps3._ready_to_boot(ps3.entry, str(ps3.game / 'PS3_DISC.SFB')))
    assert seen[-1] == 100 and ROM not in ps3._download_progress


def test_play_waits_for_an_install(ps3):
    launch = str(ps3.game / 'PS3_DISC.SFB')
    assert asyncio.run(ps3._ready_to_boot(ps3.entry, launch)) == (launch, None)
    ps3._ps3_add_ons.progress[7] = {'state': 'installing'}
    path, why = asyncio.run(ps3._ready_to_boot(ps3.entry, launch))
    assert path is None and 'Wait' in why
    assert choose(ps3, '', [])['status'] == 'busy'


def test_everything_is_on_by_default_until_the_user_chooses(ps3):
    here(ps3, *FILES)
    launch = str(ps3.game / 'PS3_DISC.SFB')
    assert asyncio.run(ps3._ready_to_boot(ps3.entry, launch)) == (launch, None)
    assert in_drive(ps3) == {'eboot': '200', 'car': 'c', 'track': 't'}
    assert choose(ps3, '', []) == {'status': 'ok'}
    assert asyncio.run(ps3._ready_to_boot(ps3.entry, launch)) == (launch, None)
    assert in_drive(ps3) == {}, "turned off by the user, and it stays off"


def test_a_disc_still_plays_when_its_updates_can_not_be_installed(ps3, monkeypatch):
    here(ps3, *FILES)
    tries = []

    def install(*a, **k):
        tries.append(1)
        raise ps3_packages.PackageError('space', 'no room')
    monkeypatch.setattr(ps3_install, 'install', install)
    launch = str(ps3.game / 'PS3_DISC.SFB')
    for _ in range(2):
        assert asyncio.run(ps3._ready_to_boot(ps3.entry, launch)) == (launch, None)
    assert len(tries) == 1


def test_a_game_that_is_a_package_is_installed_then_played(ps3, tmp_path):
    game = tmp_path / 'roms/ps3/Psn.pkg'
    packages.write(game, pkg('GAME', {'USRDIR/EBOOT.BIN': 'e'}, content=5, title='NPEB00001'))
    entry = {**ps3.entry, 'local_path': str(game)}
    path, why = asyncio.run(ps3._ready_to_boot(entry, str(game)))
    assert (path, why) == (str(ps3.drive / 'game/NPEB00001'), None)
    assert ps3_games.resolve_rom(path) is not None
    ps3._retroarch.ps3_installer = lambda: (None, None, 'none')
    assert asyncio.run(ps3._ready_to_boot(entry, str(game))) == (str(game), None)


def test_an_image_is_identified_by_sigil(ps3, monkeypatch):
    iso = packages.write(ps3.game / 'G.iso', b'x') or ps3.game / 'G.iso'
    monkeypatch.setattr(ps3_add_ons.title_ids, 'title_id_from_rom',
                        lambda p, platform=None: T.lower() if p == iso else None)
    assert ps3_add_ons._title_id(ps3.game) == T


def test_no_section_without_add_ons_and_no_choice_without_rpcs3(ps3):
    files, ps3._romm_client.files = ps3._romm_client.files, {}
    assert state(ps3) == {'kind': None}
    ps3._romm_client.files = files
    ps3._retroarch.ps3_installer = lambda: (None, None, 'too-old')
    assert state(ps3)['why_not'] == 'too-old'
    assert choose(ps3, '02.00', [])['status'] == 'too-old'
    ps3._retroarch.ps3_installer = lambda: (None, None, 'retrodeck')
    assert state(ps3) == {'kind': None}
    assert not ps3._romm_client.fetched
