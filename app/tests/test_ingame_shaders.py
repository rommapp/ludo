"""The in-game menu's shaders: which are offered, kept, and started with."""
import io
from types import SimpleNamespace

import pytest
from PIL import Image

from ludo_app.ingame_menu import InGameMenu
from romm_sync_engine import shaders


def png(colour):
    out = io.BytesIO()
    Image.new('RGB', (40, 30), colour).save(out, 'PNG')
    return out.getvalue()


class Session:
    """A RetroArch whose video driver takes one kind and ignores the other."""
    port = 1

    def __init__(self, found, takes):
        self.shaders, self.takes, self.shader_kind = found, takes, None
        self.on, self.log, self.used = '', [], None

    def shader_in_use(self, path):
        self.used = path if self.used is None else self.used

    def show_shader(self, path):
        self.log.append(path)
        if not path or path.endswith(self.takes):
            self.on = path
        return png((len(self.on) * 3 % 255, 90, 0)), (40, 30)

    def use_shader(self, path):
        self.used = self.on = path

    def put_shader_back(self):
        self.on = self.used

    def resume(self, covered=False):
        self.log.append('resume')
        return True


def make(tmp_path, takes='.slangp', own=False):
    packs, presets = tmp_path / 'packs', tmp_path / 'config'
    for kind, (folder, ext) in shaders.KINDS.items():
        for where in shaders.LOOKS.values():
            if kind in where:
                f = packs / folder / (where[kind] + ext)
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_text('')
    if own:
        presets.mkdir()
        (presets / 'global.slangp').write_text('')
    s = Session(shaders.Shaders('/app/s', packs, [presets], 'FCEUmm', '/r/nes/a.nes'), takes)
    ra = SimpleNamespace(ingame_menu=True, ingame_combo=(), ingame_session=lambda *a: s)
    m = InGameMenu(SimpleNamespace(_retroarch=ra, _auto_sync=None), tmp_path / 'menu')
    m.launched({'rom_id': 1, 'name': 'A'}, '/r/nes/a.nes', 'fceumm', 'NES')
    return m, s


@pytest.mark.asyncio
@pytest.mark.parametrize('takes', ['.slangp', '.glslp'])
async def test_the_kind_is_found_out_and_a_choice_used_from_then_on(tmp_path, takes):
    m, s = make(tmp_path, takes)
    assert m.chosen_shader('NES') is None
    r = await m.shaders()
    assert r['success'] and r['in_use'] == 'off' and r['console'] == 'NES'
    ids = [x['id'] for x in r['shaders']]
    assert ids[:2] == ['off', 'tv'] and ('videotape' in ids) == (takes == '.slangp')
    assert [x['id'] for x in r['shaders'] if x['heavy']] == ['royale_full']
    assert set(r['pictures']) == {'off', 'tv'} and r['pictures']['tv']['size'] == (40, 30)
    assert (await m.show_shader('curved'))['picture'].startswith('data:image/')
    assert (await m.use_shader('curved'))['success']
    assert m.chosen_shader('NES').endswith('crt-geom' + takes) and m.chosen_shader('SNES') is None
    assert (await m.shaders())['in_use'] == 'curved'
    assert (await m.use_shader('off'))['success']
    assert m.chosen_shader('NES') is None           # RetroArch has none by itself


@pytest.mark.asyncio
async def test_only_looked_at_is_gone_when_the_game_goes_on(tmp_path):
    m, s = make(tmp_path)
    await m.shaders()
    await m.show_shader('tv')
    assert s.on.endswith('crt-easymode.slangp')
    await m.resume()
    assert s.on == '' and s.log[-1] == 'resume'


@pytest.mark.asyncio
async def test_the_players_own_stays_until_another_is_chosen(tmp_path):
    m, s = make(tmp_path, own=True)
    r = await m.shaders()
    assert r['in_use'] == 'own' and s.used.endswith('global.slangp')
    assert [x['id'] for x in r['shaders']][:2] == ['off', 'own']
    await m.use_shader('off')
    assert m.chosen_shader('NES') == ''             # not even theirs
    await m.use_shader('own')
    assert m.chosen_shader('NES') is None


@pytest.mark.asyncio
async def test_none_offered_where_none_shows(tmp_path):
    m, s = make(tmp_path, takes='.nothing')
    assert (await m.shaders())['success'] is False
    assert (await m.use_shader('tv'))['success'] is False and m.chosen_shader('NES') is None
    s.shaders = None
    assert not m._has_shaders(s)
