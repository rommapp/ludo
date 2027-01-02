"""The shaders offered in the in-game menu, and what a game starts with.

Run with `python3 engine/tests/test_shaders.py`.
"""
import io
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from romm_sync_engine import shaders  # noqa: E402
from test_ingame import setup  # noqa: E402
from test_ingame_session import retroarch  # noqa: E402


def touch(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('')


def pack(folder, *kinds):
    for kind in kinds:
        base, ext = shaders.KINDS[kind]
        for where in shaders.LOOKS.values():
            if kind in where:
                touch(folder / base / (where[kind] + ext))


def test_only_what_is_there_and_fits_the_driver():
    with tempfile.TemporaryDirectory() as d:
        here = Path(d)
        pack(here, 'slang', 'glsl')
        s = shaders.Shaders('/app/share/shaders', here)
        assert s.available('slang') == ['off', *shaders.LOOKS]
        assert 'videotape' not in s.available('glsl')
        # RetroArch is given the path as it sees it.
        assert s.path('tv', 'slang') == '/app/share/shaders/shaders_slang/crt/crt-easymode.slangp'
        (here / 'shaders_slang/crt/crt-geom.slangp').unlink()
        assert 'curved' not in s.available('slang')
        assert s.path('off', 'slang') == '' and s.path('nonsense', 'slang') is None


def test_the_players_own_is_found_where_retroarch_looks():
    with tempfile.TemporaryDirectory() as d:
        cfg = Path(d)
        s = shaders.Shaders('/x', cfg / 'none', [cfg], 'FCEUmm', '/roms/nes/Nova.nes')
        assert s.own() is None and 'own' not in s.available('slang')
        for name in ('global.slangp', 'FCEUmm/FCEUmm.glslp', 'FCEUmm/nes.slangp', 'FCEUmm/Nova.slangp'):
            touch(cfg / name)               # each goes before the last
            assert s.own() == str(cfg / name)
        assert s.available('slang') == ['off', 'own']


def test_retrodecks_folders():
    with tempfile.TemporaryDirectory() as d:
        conf = Path(d) / 'config' / 'retroarch'
        pack(Path(d) / 'shaders', 'slang')
        touch(conf / 'config' / 'global.slangp')
        cfg = {'video_shader_dir': f'{d}/shaders', 'video_shader_enable': 'true',
               'rgui_config_directory': '/var/config/retroarch/config'}
        ra = retroarch(Path(d), cfg)
        ra.find_retroarch_config_dir = lambda: conf
        ra.get_retroarch_directory_name = lambda core: 'FCEUmm'
        found = ra.shaders_for('fceumm', '/roms/nes/a.nes')
        assert found.own() == str(conf / 'config' / 'global.slangp')
        assert found.available('slang')[:3] == ['off', 'own', 'tv']
        cfg['video_shader_enable'] = 'false'        # RetroArch loads none then
        assert ra.shaders_for('fceumm').own() is None
        # Before RetroDECK has moved them to its own folder.
        pack(conf / 'shaders', 'slang')
        cfg['video_shader_dir'] = '/var/config/retroarch/shaders'
        assert ra.shaders_for('fceumm').path('tv', 'slang').startswith('/var/config/')


def test_a_choice_is_kept_per_console():
    with tempfile.TemporaryDirectory() as d:
        c = shaders.Chosen(Path(d) / 'in' / 's.json')
        assert c.get('NES') is None
        c.set('NES', 'tv', '/a')
        c.set('SNES', 'off', '')
        assert c.get('nes') == {'look': 'tv', 'path': '/a'} and c.get('SNES')['path'] == ''
        c.set('NES', None, None)
        assert c.get('NES') is None and c.get('SNES')
        (Path(d) / 'in' / 's.json').write_text('{broken')
        assert c.get('SNES') is None


def test_the_overlay_turns_shaders_on_only_for_one_that_was_chosen():
    with tempfile.TemporaryDirectory() as d:
        folder = Path(d)
        ra = retroarch(folder)
        ra.ingame_menu = False
        (folder / 'retroarch.cfg').write_text('video_shader_enable = "false"\n')
        line = 'video_shader_enable = "true"'
        assert line not in Path(ra._launch_overlay_config(None)).read_text()
        assert line in Path(ra._launch_overlay_config(None, shader=True)).read_text()
        # RetroArch saves it as it closes; the player's own comes back.
        (folder / 'retroarch.cfg').write_text(line + '\n')
        ra.restore_overlaid_settings()
        assert (folder / 'retroarch.cfg').read_text() == 'video_shader_enable = "false"\n'


def test_a_chosen_shader_that_cannot_be_read_stops_no_game():
    with tempfile.TemporaryDirectory() as d:
        ra = retroarch(Path(d))
        assert ra._shader_for('NES') is None

        def broken(platform):
            raise OSError('no')
        ra.shader_source = broken
        assert ra._shader_for('NES') is None
        ra.shader_source = {'NES': '/a', 'SNES': ''}.get
        assert [ra._shader_for(p) for p in ('NES', 'SNES', 'GBA')] == ['/a', '', None]


def test_looking_at_others_leaves_the_one_in_use():
    ra, s, _ = setup()
    s._own_picture = lambda timeout: b'png'
    s._size, s._shape = (4, 3), 4 / 3

    def sent():
        s.status()                          # all before it has arrived
        return [c for c in ra.log if c.startswith('SET_SHADER')]
    s.shader_in_use('/mine')
    s.put_shader_back()
    assert sent() == []
    assert s.show_shader('/a') == (b'png', (4, 3))
    s.show_shader('')
    s.put_shader_back()
    s.put_shader_back()
    assert sent() == ['SET_SHADER /a', 'SET_SHADER ', 'SET_SHADER /mine']
    s.show_shader('/a')
    s.use_shader('/a')
    s.put_shader_back()
    assert sent()[3:] == ['SET_SHADER /a']


def test_the_notice_makes_no_picture_another_one():
    from PIL import Image

    def png(colour, notice=False):
        im = Image.new('RGB', (200, 200), colour)
        if notice:
            im.paste((0, 0, 0), (5, 188, 195, 200))
        out = io.BytesIO()
        im.save(out, 'PNG')
        return out.getvalue()
    assert shaders.same_picture(png('red'), png('red', True))
    assert not shaders.same_picture(png('red'), png((240, 0, 0)))



def test_the_piece_shown_has_something_in_it():
    from PIL import Image
    im = Image.new('RGB', (960, 720), 'skyblue')
    for i in range(6):
        im.paste((90, 40, 0), (700 + i * 20, 200, 710 + i * 20, 280))
    out = io.BytesIO()
    im.save(out, 'PNG')
    x, y = shaders.busiest(out.getvalue())
    assert 0.7 < x < 0.87 and 0.25 < y < 0.42, (x, y)
    flat = io.BytesIO()
    Image.new('RGB', (960, 720), 'skyblue').save(flat, 'PNG')
    assert shaders.busiest(b'broken') == (0.5, 0.5) and shaders.busiest(flat.getvalue()) == (0.5, 0.5)


if __name__ == '__main__':
    for name, fn in list(globals().items()):
        if name.startswith('test_'):
            fn()
            print('ok', name)
