"""The settings of emulators of their own: what is shown, and what is written."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from romm_sync_engine import core_settings, emulator_settings as es  # noqa: E402
from romm_sync_engine.emulator_config import files  # noqa: E402
from romm_sync_engine.emulator_settings_fr import FRENCH  # noqa: E402

RD = 'flatpak:net.retrodeck.retrodeck'
CONFIG = '.var/app/net.retrodeck.retrodeck/config'


def lay(home, name, text):
    path = home / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def at(key, game='', exe=RD):
    return es.EmulatorSettings(key, key, exe, game)


def value(settings, key):
    found = settings.listing()
    rows = core_settings.listing(found, settings.current())
    return next(o['value'] for s in rows for o in s['options'] if o['key'] == key)


def test_every_list_is_sound(_):
    for key, (specs, _make) in es._EMULATORS.items():
        ids = [s['id'] for s in specs]
        assert len(ids) == len(set(ids)), key
        for s in specs:
            values = [v for v, _ in s['values']]
            assert s['default'] in values and len(values) == len(set(values)), (key, s['id'])
            assert len({label for _, label in s['values']}) == len(values), (key, s['id'])
            assert s['info'].endswith('.'), (key, s['id'])


# The same in French, or a name.
SAME = {'Vulkan', 'OpenGL', 'FXAA', 'SMAA', 'FSR', 'CAS', 'HDR', 'Mailbox', 'Mega', 'Giga',
        'B-Spline', 'Mitchell-Netravali', 'Catmull-Rom', '4xRGSS', 'NxAGSS'}


def test_everything_has_its_french(_):
    said = set()
    for specs, _make in es._EMULATORS.values():
        for s in specs:
            said |= {s['name'], s['info'], s['section'], *(label for _, label in s['values'])}
    words = {t for t in said if re.search(r'[A-Za-z]{2}', t.replace('~', ''))} - SAME
    assert words - set(FRENCH) == set()
    assert set(FRENCH) - said == set(), 'no longer used'


def test_pcsx2(home):
    ini = lay(home, f'{CONFIG}/PCSX2/inis/PCSX2.ini',
              '[EmuCore]\nEnableCheats = false\n\n[EmuCore/GS]\nupscale_multiplier = 2.000000\n'
              'Renderer = 99\n\n[Folders]\nBios = bios\n')
    s = at('pcsx2')
    assert value(s, 'EmuCore/GS/upscale_multiplier') == '2'
    assert value(s, 'EmuCore/GS/fxaa') == 'false'
    # One chosen elsewhere that isn't known here stays to be seen and kept.
    assert value(s, 'EmuCore/GS/Renderer') == '99'
    s.write({'EmuCore/GS/upscale_multiplier': '3', 'EmuCore/GS/fxaa': 'true',
             'EmuCore/Speedhacks/EECycleRate': '-1', 'nonsense': 'x'})
    assert ini.read_text() == (
        '[EmuCore]\nEnableCheats = false\n\n[EmuCore/GS]\nfxaa = true\nupscale_multiplier = 3\n'
        'Renderer = 99\n\n[Folders]\nBios = bios\n\n[EmuCore/Speedhacks]\nEECycleRate = -1\n')


def test_off_can_be_a_number(home):      # as RetroDECK writes it
    lay(home, f'{CONFIG}/PCSX2/inis/PCSX2.ini', '[EmuCore/GS]\nVsyncEnable = 0\n')
    s = at('pcsx2')
    assert value(s, 'EmuCore/GS/VsyncEnable') == 'false'
    row = next(o for o in s.listing()['options'] if o['key'] == 'EmuCore/GS/VsyncEnable')
    assert len(row['values']) == 2


def test_a_games_own_file_wins_and_is_written_too(home):
    ini = lay(home, f'{CONFIG}/PCSX2/inis/PCSX2.ini', '[EmuCore/GS]\nfxaa = false\n')
    own = lay(home, f'{CONFIG}/PCSX2/gamesettings/SLUS-20312_ABCDEF12.ini',
              '[EmuCore/GS]\nupscale_multiplier = 4\n')
    lay(home, f'{CONFIG}/PCSX2/gamesettings/SLUS-20312_00000000.ini',
        '[EmuCore/GS]\nupscale_multiplier = 8\n')
    s = at('pcsx2', 'SLUS-20312 (ABCDEF12)')
    assert value(s, 'EmuCore/GS/upscale_multiplier') == '4'
    s.write({'EmuCore/GS/upscale_multiplier': '2', 'EmuCore/GS/fxaa': 'true'})
    assert 'upscale_multiplier = 2' in ini.read_text() and 'fxaa = true' in ini.read_text()
    assert own.read_text() == '[EmuCore/GS]\nupscale_multiplier = 2\n'


def test_a_setting_this_version_lacks_is_left_out(home):
    path = lay(home, f'{CONFIG}/rpcs3/config.yml',
               'Core:\n  SPU Block Size: Safe\nVideo:\n  Renderer: Vulkan\n  VSync: false\n'
               '  Resolution Scale: 100\n  Aspect ratio: 16:9\n')
    s = at('rpcs3', 'BLES01234')
    keys = [o['key'] for o in s.listing()['options']]
    assert 'Video/VSync' in keys and 'Video/VSync Mode' not in keys and 'Video/MSAA' not in keys
    own = lay(home, f'{CONFIG}/rpcs3/custom_configs/config_BLES01234.yml',
              'Video:\n  Resolution Scale: 200\n')
    assert value(s, 'Video/Resolution Scale') == '200'
    s.write({'Video/Resolution Scale': '150', 'Video/VSync': 'true', 'Video/MSAA': 'Disabled'})
    assert path.read_text() == (
        'Core:\n  SPU Block Size: Safe\nVideo:\n  Renderer: Vulkan\n  VSync: true\n'
        '  Resolution Scale: 150\n  Aspect ratio: 16:9\n')
    assert own.read_text() == 'Video:\n  Resolution Scale: 150\n'


def test_dolphin(home):
    config = home / CONFIG / 'dolphin-emu'
    config.mkdir(parents=True)
    s = at('dolphin', 'GALE01')     # it makes GFX.ini on the first change
    assert value(s, 'Settings/InternalResolution') == '1'
    s.write({'Settings/InternalResolution': '3', 'Hardware/VSync': 'True'})
    assert (config / 'GFX.ini').read_text() == \
        '[Settings]\nInternalResolution = 3\n\n[Hardware]\nVSync = True\n'
    own = lay(home, '.var/app/net.retrodeck.retrodeck/data/dolphin-emu/GameSettings/GALE01.ini',
              '[Video_Settings]\nInternalResolution = 2\n')
    assert value(s, 'Settings/InternalResolution') == '2'
    s.write({'Settings/InternalResolution': '4'})
    assert own.read_text() == '[Video_Settings]\nInternalResolution = 4\n'


def test_dolphin_only_has_the_tv_effects_it_came_with(home):
    (home / CONFIG / 'dolphin-emu').mkdir(parents=True)
    tv = 'Enhancements/PostProcessingShader'
    shown = lambda s: next(([v for v, _ in o['values']] for o in s.listing()['options']
                            if o['key'] == tv), None)
    s = at('dolphin')
    assert shown(s) is None                     # before version 2612
    lay(home, '.var/app/net.retrodeck.retrodeck/data/dolphin-emu/Shaders/crt_pi.glsl', 'x')
    assert shown(s) == ['', 'crt_pi']           # put there by the user
    s.write({tv: 'crt_pi'})
    assert 'PostProcessingShader = crt_pi' in s.place.path.read_text()
    assert value(at('dolphin'), tv) == 'crt_pi'
    s.write({tv: ''})
    assert value(at('dolphin'), tv) == ''
    s.write({tv: 'sepia'})                      # chosen in Dolphin: stays to be seen
    assert shown(at('dolphin')) == ['sepia', '', 'crt_pi']
    app = 'org.DolphinEmu.dolphin-emu'
    (home / f'.var/app/{app}/config/dolphin-emu').mkdir(parents=True)
    for name in ('crt_pi', 'crt_lottes_fast'):
        lay(home, f'.local/share/flatpak/app/{app}/current/active/files/share/dolphin-emu/sys/Shaders/{name}.glsl', 'x')
    assert shown(at('dolphin', exe=f'flatpak:{app}')) == ['', 'crt_pi', 'crt_lottes_fast']
    # An AppImage's are only there while it runs: here, a copy of sleep does.
    (home / '.config/dolphin-emu').mkdir(parents=True)
    lay(home, 'mnt/usr/share/dolphin-emu/sys/Shaders/crt_pi.glsl', 'x')
    program = home / 'mnt/usr/bin/dolphin-emu'
    program.parent.mkdir(parents=True)
    shutil.copy(shutil.which('sleep'), program)
    image = str(lay(home, 'Apps/dolphin-emu.AppImage', 'x'))
    assert shown(at('dolphin', exe=image)) is None
    running = subprocess.Popen([str(program), '30'])
    try:
        assert shown(at('dolphin', exe=image)) == ['', 'crt_pi']
    finally:
        running.kill()
        running.wait()


def test_json_keeps_its_types(home):
    path = lay(home, f'{CONFIG}/Ryujinx/Config.json', json.dumps(
        {'res_scale': 1, 'max_anisotropy': -1, 'docked_mode': True, 'aspect_ratio': 'Fixed16x9'}))
    place = es.Place(files.Json, path)
    es._EMULATORS['test'] = (es.RYUJINX, lambda *_: place)
    try:
        s = at('test')
        assert value(s, 'docked_mode') == 'true' and value(s, 'res_scale') == '1'
        s.write({'res_scale': '2', 'docked_mode': 'false', 'aspect_ratio': 'Stretched'})
    finally:
        del es._EMULATORS['test']
    assert json.loads(path.read_text()) == {
        'res_scale': 2, 'max_anisotropy': -1, 'docked_mode': False, 'aspect_ratio': 'Stretched'}


def test_eden_is_told_it_isnt_the_default(home):
    path = lay(home, 'eden/qt-config.ini',
               '[Renderer]\nresolution_setup\\default=true\nresolution_setup=3\n')
    own = lay(home, 'eden/custom/0100000000010000.ini',
              '[Renderer]\nresolution_setup\\use_global=true\nresolution_setup\\default=true\n'
              'resolution_setup=3\n')
    place = es._eden.__globals__['eden_config']
    before, place.config_dir_for = place.config_dir_for, lambda _exe: home / 'eden'
    try:
        s = at('eden', '0100000000010000')
        s.write({'Renderer/resolution_setup': '6'})
        assert path.read_text() == \
            '[Renderer]\nresolution_setup\\default=false\nresolution_setup=6\n'
        assert 'resolution_setup=3' in own.read_text(), 'this game follows the others'
        own.write_text(own.read_text().replace('use_global=true', 'use_global=false'))
        s.write({'Renderer/resolution_setup': '7'})
        assert value(s, 'Renderer/resolution_setup') == '7' and 'setup=7' in own.read_text()
    finally:
        place.config_dir_for = before


def test_toml(home):
    path = lay(home, f'{CONFIG}/xemu/xemu.toml',
               "[general]\nshow_welcome = false\n\n[display.quality]\nsurface_scale = 2\n"
               "[sys.files]\nhdd_path = '/a/b'\n")
    s = at('xemu')
    assert value(s, 'display/quality/surface_scale') == '2'
    s.write({'display/quality/surface_scale': '3', 'display/renderer': 'VULKAN',
             'display/window/vsync': 'false'})
    assert path.read_text() == (
        "[general]\nshow_welcome = false\n\n[display.quality]\nsurface_scale = 3\n"
        "[sys.files]\nhdd_path = '/a/b'\n\n[display]\nrenderer = 'VULKAN'\n"
        "\n[display.window]\nvsync = false\n")


def test_xenia_keeps_its_comments_and_sets_both_scales(home):
    text = ('[GPU]\ndraw_resolution_scale_x = 1                # Integer "scale" # of x.\n'
            'draw_resolution_scale_y = 1                # Same.\n'
            'vsync = true                               # Enable VSYNC.\n\n'
            '[Display]\npostprocess_antialiasing = ""              # Use: [none, fxaa]\n')
    path = lay(home, 'x/xenia-canary.config.toml', text)
    (home / 'x' / 'portable.txt').touch()
    s = at('xenia', exe=str(home / 'x' / 'xenia_canary'))
    assert value(s, 'Display/postprocess_antialiasing') == ''
    s.write({'GPU/draw_resolution_scale_x': '2', 'Display/postprocess_antialiasing': 'fxaa'})
    want = (text.replace('scale_x = 1', 'scale_x = 2').replace('scale_y = 1', 'scale_y = 2')
            .replace('= ""              #', '= "fxaa"          #'))
    assert path.read_text() == want
    s.write({'GPU/draw_resolution_scale_x': '1', 'Display/postprocess_antialiasing': ''})
    assert path.read_text() == text


def test_vita3ks_games_keep_theirs_in_xml(home):
    lay(home, f'{CONFIG}/Vita3K/config.yml', '---\nv-sync: true\nresolution-multiplier: 1\n...\n')
    own = lay(home, f'{CONFIG}/Vita3K/config/config_PCSE00001.xml',
              '<config><gpu resolution-multiplier="2" v-sync="true"/></config>')
    s = at('vita3k', 'PCSE00001')
    assert value(s, 'resolution-multiplier') == '2'
    s.write({'resolution-multiplier': '3'})
    assert 'resolution-multiplier="3"' in own.read_text()


def test_nothing_to_show(home):
    for key in es._EMULATORS:
        if key not in ('eden', 'ryujinx'):      # may be found elsewhere
            assert at(key).listing()['options'] == [], key
    assert at('unknown').listing()['options'] == []
    assert list(home.iterdir()) == []


if __name__ == '__main__':
    for name, fn in list(globals().items()):
        if name.startswith('test_') and callable(fn):
            with tempfile.TemporaryDirectory() as d:
                home = os.path.realpath(d)
                os.environ['HOME'] = home
                for k in ('XDG_CONFIG_HOME', 'XDG_DATA_HOME', 'DOLPHIN_EMU_USERPATH'):
                    os.environ.pop(k, None)
                fn(Path(home))
            print('ok', name)
    print('all passed')
