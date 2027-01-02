"""The settings of emulators of their own (PCSX2, Dolphin, RPCS3…) for the
in-game menu, in the shape core_settings.listing() takes.

A core says which settings it has; these emulators can't be asked. So the ones
worth changing from the couch are written down here, read from each emulator's
source. Two rules keep that from doing harm:

  * An emulator that writes every setting it knows is only shown the ones its
    file has: a setting a version lacks, or calls otherwise, is left out.
  * A value this list doesn't know is shown as it is and can be kept.

Language and region are not here (emulator_config sees to them), nor anything
Ludo sets itself: folders, memory cards, full screen.
"""
import json
import logging
import re
from pathlib import Path

from . import (cemu_saves, dolphin_standalone, eden_config, pcsx2_standalone,
               rpcs3_standalone, ryujinx, shadps4, xenia)
from .emulator_config import files
from .emulator_config.files import Ini, Json, QtIni, Toml, XmlAnyAttribute, XmlTag, Yaml
from .emulator_settings_fr import FRENCH
from .retrodeck_xemu import APP_ID, EXECUTABLE as RETRODECK


def processes(kind):
    """Those of a running emulator. Loaded when asked: it is for Linux only."""
    from . import ingame_standalone
    return ingame_standalone.processes(kind)


# Of a setting chosen here and waiting to be written (core_settings.Pending).
PREFIX = 'emulator:'

GRAPHICS, PICTURE, SCREEN, SPEED, SYSTEM, SOUND = (
    'Graphics', 'Image quality', 'Screen', 'Performance', 'System', 'Sound')

YES_NO = (('true', 'On'), ('false', 'Off'))
TRUE_FALSE = (('True', 'On'), ('False', 'Off'))

RESOLUTION = 'Internal resolution'
RESOLUTION_INFO = ('How finely the game is drawn. Higher is sharper and needs a '
                   'stronger graphics card.')
ASPECT = 'Aspect ratio'
ASPECT_INFO = 'The shape of the picture. Stretch fills the whole screen.'
VSYNC = 'V-Sync'
VSYNC_INFO = 'Stops the picture from tearing. Can add a little delay to the controls.'
RENDERER = 'Renderer'
RENDERER_INFO = ('What draws the picture. If a game shows glitches or runs slowly, try '
                 'another one.')
ANISO = 'Anisotropic filtering'
ANISO_INFO = 'Keeps floors and walls sharp when seen at an angle.'
AA = 'Anti-aliasing'
AA_INFO = 'Smooths jagged edges.'
SCALING = 'Scaling filter'
SCALING_INFO = 'How the picture is enlarged to fit the screen.'
ASYNC = 'Asynchronous shaders'
ASYNC_INFO = ('Fewer stutters when something new appears. It may be missing from the '
              'picture for a moment.')
CACHE = 'Shader cache'
CACHE_INFO = 'Keeps what was prepared for the next time, so that the game stutters less.'
FPS = 'Show frame rate'
TV, TV_INFO = 'TV effect', 'Makes the picture look like an old television.'
FPS_INFO = 'Shows the frames per second on the screen.'


def _s(section, name, info, key, values, default, text=False):
    """One setting. `key`: where it is in the file, or several places that take
    the same value. `text`: TOML wants the value quoted."""
    keys = key if isinstance(key, list) else [key]
    return {'section': section, 'name': name, 'info': info, 'keys': keys,
            'id': '/'.join(keys[0]), 'values': values, 'default': default, 'text': text}


def _times(numbers):
    return tuple((str(n), 'Original' if n == 1 else f'{n}x') for n in numbers)


def _lines(per, most):
    return tuple((str(n), f'Original ({per}p)' if n == 1 else f'{n}x (~{per * n}p)')
                 for n in range(1, most + 1))


def _gs(name):
    return 'EmuCore/GS', name


PCSX2 = (
    _s(GRAPHICS, RENDERER, RENDERER_INFO, _gs('Renderer'),
       (('-1', 'Automatic'), ('14', 'Vulkan'), ('12', 'OpenGL'), ('13', 'Software')), '-1'),
    _s(GRAPHICS, RESOLUTION, RESOLUTION_INFO, _gs('upscale_multiplier'), _lines(360, 8), '1'),
    _s(GRAPHICS, 'Texture filtering', 'How textures are smoothed.', _gs('filter'),
       (('0', 'Nearest'), ('1', 'Bilinear (forced)'), ('2', 'Bilinear (as on PS2)'),
        ('3', 'Bilinear (forced, except sprites)')), '2'),
    _s(GRAPHICS, ANISO, ANISO_INFO, _gs('MaxAnisotropy'),
       (('0', 'Off'), ('2', '2x'), ('4', '4x'), ('8', '8x'), ('16', '16x')), '0'),
    _s(GRAPHICS, 'Blending accuracy',
       'Higher fixes wrong shadows, lights and colours in some games, and is slower.',
       _gs('accurate_blending_unit'),
       (('0', 'Minimum'), ('1', 'Basic'), ('2', 'Medium'), ('3', 'High'), ('4', 'Full (slow)'),
        ('5', 'Maximum (very slow)')), '1'),
    _s(GRAPHICS, 'Dithering', 'The fine dot pattern the PS2 uses to blend colours.',
       _gs('dithering_ps2'),
       (('0', 'Off'), ('1', 'Scaled'), ('2', 'Unscaled'), ('3', 'Force 32-bit')), '2'),
    _s(SCREEN, ASPECT, ASPECT_INFO, _gs('AspectRatio'),
       (('Auto 4:3/3:2', 'Automatic (4:3 or 3:2)'), ('4:3', '4:3'), ('16:9', '16:9'),
        ('10:7', '10:7'), ('Stretch', 'Stretch')), 'Auto 4:3/3:2'),
    _s(SCREEN, 'Widescreen patches',
       'Shows more at the sides in the games that have a patch for it. Use it with the '
       '16:9 aspect ratio.', ('EmuCore', 'EnableWideScreenPatches'), YES_NO, 'false'),
    _s(SCREEN, 'No-interlacing patches',
       'Removes the shaking of some games that have a patch for it.',
       ('EmuCore', 'EnableNoInterlacingPatches'), YES_NO, 'false'),
    _s(SCREEN, 'Deinterlacing', 'Try another one if the picture shakes or shows lines.',
       _gs('deinterlace_mode'),
       (('0', 'Automatic'), ('1', 'Off'), ('2', 'Weave, top first'), ('3', 'Weave, bottom first'),
        ('4', 'Bob, top first'), ('5', 'Bob, bottom first'), ('6', 'Blend, top first'),
        ('7', 'Blend, bottom first'), ('8', 'Adaptive, top first'),
        ('9', 'Adaptive, bottom first')), '0'),
    _s(SCREEN, SCALING, SCALING_INFO, _gs('linear_present_mode'),
       (('0', 'Off'), ('1', 'Smooth'), ('2', 'Sharp')), '1'),
    _s(SCREEN, 'Integer scaling',
       'Enlarges by whole numbers only: sharper in some 2D games, with a border around.',
       _gs('IntegerScaling'), YES_NO, 'false'),
    _s(SCREEN, VSYNC, VSYNC_INFO, _gs('VsyncEnable'), YES_NO, 'false'),
    _s(SCREEN, FPS, FPS_INFO, _gs('OsdShowFPS'), YES_NO, 'false'),
    _s(PICTURE, 'FXAA', AA_INFO, _gs('fxaa'), YES_NO, 'false'),
    _s(PICTURE, 'Sharpening', 'Makes the picture crisper (FidelityFX CAS).', _gs('CASMode'),
       (('0', 'Off'), ('1', 'Sharpen'), ('2', 'Sharpen and resize')), '0'),
    _s(PICTURE, TV, TV_INFO, _gs('TVShader'),
       (('0', 'Off'), ('1', 'Scanlines'), ('2', 'Diagonal'), ('3', 'Triangular'), ('4', 'Wave'),
        ('5', 'Lottes CRT'), ('6', '4xRGSS'), ('7', 'NxAGSS')), '0'),
    _s(SPEED, 'EE cycle rate',
       'Slows down or speeds up the emulated processor. Higher can smooth out games that '
       'dropped frames on the real console, and needs a faster computer.',
       ('EmuCore/Speedhacks', 'EECycleRate'),
       (('-3', '50%'), ('-2', '60%'), ('-1', '75%'), ('0', '100%'), ('1', '130%'),
        ('2', '180%'), ('3', '300%')), '0'),
    _s(SPEED, 'EE cycle skipping', 'Helps a few games and makes most others worse.',
       ('EmuCore/Speedhacks', 'EECycleSkip'),
       (('0', 'Off'), ('1', 'Mild'), ('2', 'Moderate'), ('3', 'Maximum')), '0'),
    _s(SPEED, 'Multithreaded VU1',
       'Faster with four or more processor cores. A few games may hang with it.',
       ('EmuCore/Speedhacks', 'vuThread'), YES_NO, 'false'),
)

RPCS3 = (
    _s(GRAPHICS, RENDERER, RENDERER_INFO, ('Video', 'Renderer'),
       (('Vulkan', 'Vulkan'), ('OpenGL', 'OpenGL')), 'Vulkan'),
    _s(GRAPHICS, RESOLUTION, RESOLUTION_INFO, ('Video', 'Resolution Scale'),
       (('50', '50%'), ('75', '75%'), ('100', 'Original (720p)'), ('150', '150% (1080p)'),
        ('200', '200% (1440p)'), ('300', '300% (4K)')), '100'),
    _s(GRAPHICS, AA, AA_INFO, ('Video', 'MSAA'),
       (('Auto', 'Automatic'), ('Disabled', 'Off')), 'Auto'),
    _s(GRAPHICS, ANISO, ANISO_INFO, ('Video', 'Anisotropic Filter Override'),
       (('0', 'Automatic'), ('2', '2x'), ('4', '4x'), ('8', '8x'), ('16', '16x')), '0'),
    _s(GRAPHICS, 'Shader mode', ASYNC_INFO, ('Video', 'Shader Mode'),
       (('Legacy Recompiler (single-threaded)', 'Wait for each shader'),
        ('Async Recompiler (multi-threaded)', 'Asynchronous'),
        ('Async Recompiler with Shader Interpreter', 'Asynchronous, with interpreter'),
        ('Shader Interpreter only', 'Interpreter only (slow)')),
       'Async Recompiler with Shader Interpreter'),
    _s(GRAPHICS, 'Write color buffers', 'Fixes missing or wrong effects in some games. Slower.',
       ('Video', 'Write Color Buffers'), YES_NO, 'false'),
    _s(GRAPHICS, 'Strict rendering', 'Draws exactly as the console does, without the higher '
       'internal resolution. Slower.', ('Video', 'Strict Rendering Mode'), YES_NO, 'false'),
    _s(SCREEN, ASPECT, ASPECT_INFO, ('Video', 'Aspect ratio'),
       (('16:9', '16:9'), ('4:3', '4:3')), '16:9'),
    _s(SCREEN, 'Stretch to the screen', 'Fills the whole screen, whatever its shape.',
       ('Video', 'Stretch To Display Area'), YES_NO, 'false'),
    _s(SCREEN, 'Frame limit', 'The most frames per second the game may show.',
       ('Video', 'Frame limit'),
       (('Auto', 'Automatic'), ('Off', 'Off'), ('30', '30'), ('50', '50'), ('60', '60'),
        ('120', '120'), ('Display', 'As the screen'), ('PS3 Native', 'As on PS3')), 'Auto'),
    _s(SCREEN, VSYNC, VSYNC_INFO, ('Video', 'VSync'), YES_NO, 'false'),
    _s(SCREEN, VSYNC, VSYNC_INFO, ('Video', 'VSync Mode'),
       (('Disabled', 'Off'), ('Adaptive', 'Adaptive'), ('Full', 'On')), 'Disabled'),
    _s(SCREEN, SCALING, SCALING_INFO, ('Video', 'Output Scaling Mode'),
       (('Nearest', 'Nearest'), ('Bilinear', 'Bilinear'),
        ('FidelityFX Super Resolution', 'FSR')), 'Bilinear'),
    _s(SPEED, 'Multithreaded RSX', 'Faster with many processor cores.',
       ('Video', 'Multithreaded RSX'), YES_NO, 'false'),
    _s(SPEED, 'Relaxed ZCULL sync', 'Faster in some games. May make lights and objects flicker.',
       ('Video', 'Relaxed ZCULL Sync'), YES_NO, 'false'),
    _s(SPEED, 'SPU block size', 'Mega and Giga can be faster. If the game crashes, go back '
       'to Safe.', ('Core', 'SPU Block Size'),
       (('Safe', 'Safe'), ('Mega', 'Mega'), ('Giga', 'Giga')), 'Safe'),
)

CEMU = (
    _s(GRAPHICS, RENDERER, RENDERER_INFO, ('content', 'api'),
       (('1', 'Vulkan'), ('0', 'OpenGL')), '1'),
    _s(GRAPHICS, ASYNC, ASYNC_INFO, ('content', 'AsyncCompile'), YES_NO, 'true'),
    _s(GRAPHICS, 'Accurate GPU sync', 'Waits for the picture as the console does. Some games '
       'need it. Slower.', ('content', 'GX2DrawdoneSync'), YES_NO, 'true'),
    _s(SCREEN, VSYNC, VSYNC_INFO, ('content', 'VSync'),
       (('0', 'Off'), ('1', 'Double buffering'), ('2', 'Triple buffering'),
        ('3', 'As the console')), '0'),
    _s(SCREEN, 'Upscaling filter', 'How a picture smaller than the screen is enlarged.',
       ('content', 'UpscaleFilter'),
       (('0', 'Bilinear'), ('1', 'Bicubic'), ('2', 'Bicubic (Hermite)'), ('3', 'Nearest')), '1'),
    _s(SCREEN, 'Downscaling filter', 'How a picture larger than the screen is made smaller.',
       ('content', 'DownscaleFilter'),
       (('0', 'Bilinear'), ('1', 'Bicubic'), ('2', 'Bicubic (Hermite)'), ('3', 'Nearest')), '0'),
    _s(SCREEN, ASPECT, ASPECT_INFO, ('content', 'FullscreenScaling'),
       (('0', 'Keep the shape'), ('1', 'Stretch')), '0'),
)

DOLPHIN = (
    _s(GRAPHICS, RESOLUTION, RESOLUTION_INFO, ('Settings', 'InternalResolution'),
       (('0', 'As the screen'), *_lines(480, 8)), '1'),
    _s(GRAPHICS, AA, AA_INFO, ('Settings', 'MSAA'),
       (('1', 'Off'), ('2', '2x'), ('4', '4x'), ('8', '8x')), '1'),
    _s(GRAPHICS, ANISO, ANISO_INFO, ('Enhancements', 'MaxAnisotropy'),
       (('-1', 'Automatic'), ('0', 'Off'), ('1', '2x'), ('2', '4x'), ('3', '8x'),
        ('4', '16x')), '-1'),
    _s(GRAPHICS, 'Texture filtering', 'How textures are smoothed.',
       ('Enhancements', 'ForceTextureFiltering'),
       (('0', 'Automatic'), ('1', 'Nearest'), ('2', 'Bilinear (forced)')), '0'),
    _s(GRAPHICS, 'Per-pixel lighting', 'Smoother light. A few games look wrong with it.',
       ('Settings', 'EnablePixelLighting'), TRUE_FALSE, 'False'),
    _s(GRAPHICS, 'Custom textures', 'Uses the texture packs put in Dolphin\'s folder.',
       ('Settings', 'HiresTextures'), TRUE_FALSE, 'False'),
    _s(SCREEN, ASPECT, ASPECT_INFO, ('Settings', 'AspectRatio'),
       (('0', 'Automatic'), ('1', '16:9'), ('2', '4:3'), ('3', 'Stretch')), '0'),
    _s(SCREEN, 'Widescreen hack', 'Shows more at the sides in games made for 4:3. Things may '
       'appear or vanish at the edges.', ('Settings', 'wideScreenHack'), TRUE_FALSE, 'False'),
    _s(SCREEN, SCALING, SCALING_INFO, ('Enhancements', 'OutputResampling'),
       (('0', 'Automatic'), ('1', 'Bilinear'), ('2', 'B-Spline'), ('3', 'Mitchell-Netravali'),
        ('4', 'Catmull-Rom'), ('5', 'Sharp bilinear'), ('6', 'Area')), '0'),
    _s(PICTURE, TV, TV_INFO, ('Enhancements', 'PostProcessingShader'),
       (('', 'Off'), ('crt_pi', 'CRT Pi'), ('crt_lottes_fast', 'Lottes CRT')), ''),
    _s(SCREEN, VSYNC, VSYNC_INFO, ('Hardware', 'VSync'), TRUE_FALSE, 'False'),
    _s(SCREEN, FPS, FPS_INFO, ('Settings', 'ShowFPS'), TRUE_FALSE, 'False'),
    _s(SPEED, 'Shader compilation', 'What to do when something new appears: wait for it, or '
       'draw it another way until it is ready.', ('Settings', 'ShaderCompilationMode'),
       (('0', 'Wait for each shader'), ('1', 'Ubershaders only (slow)'),
        ('2', 'Ubershaders until ready'), ('3', 'Leave it out until ready')), '0'),
    _s(SPEED, 'Prepare shaders before starting', 'The game starts later and stutters less.',
       ('Settings', 'WaitForShadersBeforeStarting'), TRUE_FALSE, 'False'),
    _s(SPEED, 'Skip EFB access', 'Faster. Some effects and pointers need it turned off.',
       ('Hacks', 'EFBAccessEnable'), (('False', 'On'), ('True', 'Off')), 'False'),
    _s(SPEED, 'EFB copies to texture only', 'Faster. Turn it off if effects are missing.',
       ('Hacks', 'EFBToTextureEnable'), TRUE_FALSE, 'True'),
    _s(SPEED, 'XFB copies to texture only', 'Faster. Turn it off if videos or screens are '
       'missing.', ('Hacks', 'XFBToTextureEnable'), TRUE_FALSE, 'True'),
)

EDEN = (
    _s(GRAPHICS, RESOLUTION, RESOLUTION_INFO, ('Renderer', 'resolution_setup'),
       (('1', '0.5x'), ('2', '0.75x'), ('3', 'Original'), ('4', '1.25x'), ('5', '1.5x'),
        ('6', '2x'), ('7', '3x'), ('8', '4x')), '3'),
    _s(GRAPHICS, AA, AA_INFO, ('Renderer', 'anti_aliasing'),
       (('0', 'Off'), ('1', 'FXAA'), ('2', 'SMAA')), '0'),
    _s(GRAPHICS, ANISO, ANISO_INFO, ('Renderer', 'max_anisotropy'),
       (('0', 'Automatic'), ('1', 'As the game asks'), ('2', '2x'), ('3', '4x'), ('4', '8x'),
        ('5', '16x')), '0'),
    _s(GRAPHICS, ASYNC, ASYNC_INFO, ('Renderer', 'use_asynchronous_shaders'), YES_NO, 'false'),
    _s(GRAPHICS, CACHE, CACHE_INFO, ('Renderer', 'use_disk_shader_cache'), YES_NO, 'true'),
    _s(SCREEN, ASPECT, ASPECT_INFO, ('Renderer', 'aspect_ratio'),
       (('0', '16:9'), ('1', '4:3'), ('2', '21:9'), ('3', '16:10'), ('4', 'Stretch')), '0'),
    _s(SCREEN, VSYNC, VSYNC_INFO, ('Renderer', 'use_vsync'),
       (('0', 'Off'), ('1', 'Mailbox'), ('2', 'On'), ('3', 'Relaxed')), '2'),
    _s(SYSTEM, 'Console mode', 'Docked looks better and needs a stronger graphics card.',
       ('System', 'use_docked_mode'), (('1', 'Docked'), ('0', 'Handheld')), '1'),
)

RYUJINX = (
    _s(GRAPHICS, RENDERER, RENDERER_INFO, ('graphics_backend',),
       (('Vulkan', 'Vulkan'), ('OpenGl', 'OpenGL')), 'Vulkan'),
    _s(GRAPHICS, RESOLUTION, RESOLUTION_INFO, ('res_scale',), _times(range(1, 5)), '1'),
    _s(GRAPHICS, AA, AA_INFO, ('anti_aliasing',),
       (('None', 'Off'), ('Fxaa', 'FXAA'), ('SmaaLow', 'SMAA (low)'),
        ('SmaaMedium', 'SMAA (medium)'), ('SmaaHigh', 'SMAA (high)'),
        ('SmaaUltra', 'SMAA (ultra)')), 'None'),
    _s(GRAPHICS, ANISO, ANISO_INFO, ('max_anisotropy',),
       (('-1', 'Automatic'), ('2', '2x'), ('4', '4x'), ('8', '8x'), ('16', '16x')), '-1'),
    _s(GRAPHICS, CACHE, CACHE_INFO, ('enable_shader_cache',), YES_NO, 'true'),
    _s(SCREEN, ASPECT, ASPECT_INFO, ('aspect_ratio',),
       (('Fixed16x9', '16:9'), ('Fixed4x3', '4:3'), ('Fixed16x10', '16:10'),
        ('Fixed21x9', '21:9'), ('Fixed32x9', '32:9'), ('Stretched', 'Stretch')), 'Fixed16x9'),
    _s(SCREEN, SCALING, SCALING_INFO, ('scaling_filter',),
       (('Bilinear', 'Bilinear'), ('Nearest', 'Nearest'), ('Fsr', 'FSR'), ('Area', 'Area')),
       'Bilinear'),
    _s(SYSTEM, 'Console mode', 'Docked looks better and needs a stronger graphics card.',
       ('docked_mode',), (('true', 'Docked'), ('false', 'Handheld')), 'true'),
)

SHADPS4 = (
    _s(GRAPHICS, 'Upscaling (FSR)', 'Enlarges a small picture with more detail.',
       ('GPU', 'fsr_enabled'), YES_NO, 'false'),
    _s(GRAPHICS, 'Sharpening', 'Makes the picture crisper (FidelityFX RCAS).',
       ('GPU', 'rcas_enabled'), YES_NO, 'true'),
    _s(GRAPHICS, 'GPU readbacks', 'Fixes missing effects in some games. Slower.',
       ('GPU', 'readbacks_mode'), (('0', 'Off'), ('1', 'Relaxed'), ('2', 'Precise')), '0'),
    _s(GRAPHICS, 'Linear image readbacks', 'Fixes missing effects in some games. Slower.',
       ('GPU', 'readback_linear_images_enabled'), YES_NO, 'false'),
    _s(GRAPHICS, 'Direct memory access', 'Some games need it to draw everything. Slower.',
       ('GPU', 'direct_memory_access_enabled'), YES_NO, 'false'),
    _s(SCREEN, VSYNC, VSYNC_INFO, ('GPU', 'present_mode'),
       (('Mailbox', 'Mailbox'), ('Fifo', 'On'), ('Immediate', 'Off')), 'Mailbox'),
    _s(SCREEN, 'HDR', 'For screens that can show it, in games that have it.',
       ('GPU', 'hdr_allowed'), YES_NO, 'false'),
    _s(SCREEN, FPS, FPS_INFO, ('General', 'show_fps_counter'), YES_NO, 'false'),
    _s(SYSTEM, 'PS4 Pro mode', 'Runs the game as on a PS4 Pro. Needs a stronger graphics card.',
       ('General', 'neo_mode'), YES_NO, 'false'),
)

VITA3K = (
    _s(GRAPHICS, RESOLUTION, RESOLUTION_INFO, ('resolution-multiplier',),
       (('0.5', '0.5x'), *_lines(544, 6)), '1'),
    _s(GRAPHICS, ANISO, ANISO_INFO, ('anisotropic-filtering',),
       (('1', 'Off'), ('2', '2x'), ('4', '4x'), ('8', '8x'), ('16', '16x')), '1'),
    _s(GRAPHICS, 'High accuracy', 'Draws more precisely. Slower.', ('high-accuracy',),
       YES_NO, 'false'),
    _s(GRAPHICS, 'Disable surface sync', 'Faster. Turn it off if parts of the picture are '
       'missing.', ('disable-surface-sync',), YES_NO, 'true'),
    _s(GRAPHICS, ASYNC, ASYNC_INFO, ('async-pipeline-compilation',), YES_NO, 'true'),
    _s(SCREEN, 'Screen filter', SCALING_INFO, ('screen-filter',),
       (('Nearest', 'Nearest'), ('Bilinear', 'Bilinear'), ('Bicubic', 'Bicubic'),
        ('FXAA', 'FXAA'), ('FSR', 'FSR')), 'Bilinear'),
    _s(SCREEN, 'Stretch to the screen', 'Fills the whole screen, whatever its shape.',
       ('stretch_the_display_area',), YES_NO, 'false'),
    _s(SCREEN, VSYNC, VSYNC_INFO, ('v-sync',), YES_NO, 'true'),
    _s(SCREEN, FPS, FPS_INFO, ('performance-overlay',), YES_NO, 'false'),
    _s(SYSTEM, 'PS TV mode', 'Runs the game as on a PlayStation TV.', ('pstv-mode',),
       YES_NO, 'false'),
)

XEMU = (
    _s(GRAPHICS, RENDERER, RENDERER_INFO, ('display', 'renderer'),
       (('OPENGL', 'OpenGL'), ('VULKAN', 'Vulkan')), 'OPENGL', True),
    _s(GRAPHICS, RESOLUTION, RESOLUTION_INFO, ('display', 'quality', 'surface_scale'),
       _lines(480, 8), '1'),
    _s(GRAPHICS, CACHE, CACHE_INFO, ('perf', 'cache_shaders'), YES_NO, 'true'),
    _s(SCREEN, ASPECT, 'The shape of the picture.', ('display', 'ui', 'aspect_ratio'),
       (('auto', 'Automatic'), ('native', 'As the game draws it'), ('4x3', '4:3'),
        ('16x9', '16:9')), 'auto', True),
    _s(SCREEN, 'Picture size', 'How the picture fills the screen.', ('display', 'ui', 'fit'),
       (('scale', 'As large as fits'), ('stretch', 'Stretch'), ('center', 'Original size')),
       'scale', True),
    _s(SCREEN, SCALING, SCALING_INFO, ('display', 'filtering'),
       (('linear', 'Bilinear'), ('nearest', 'Nearest')), 'linear', True),
    _s(SCREEN, VSYNC, VSYNC_INFO, ('display', 'window', 'vsync'), YES_NO, 'true'),
    _s(SOUND, 'Accurate sound', 'Adds the effects the console\'s sound chip made. Much slower.',
       ('audio', 'use_dsp'), YES_NO, 'false'),
    _s(SOUND, '3D sound', 'Places sounds around you with headphones.', ('audio', 'hrtf'),
       YES_NO, 'true'),
)

XENIA = (
    _s(GRAPHICS, RESOLUTION, 'How finely the game is drawn. Higher is sharper, needs a '
       'stronger graphics card, and some effects look wrong.',
       [('GPU', 'draw_resolution_scale_x'), ('GPU', 'draw_resolution_scale_y')],
       _lines(720, 3), '1'),
    _s(GRAPHICS, AA, AA_INFO, ('Display', 'postprocess_antialiasing'),
       (('', 'Off'), ('fxaa', 'FXAA'), ('fxaa_extreme', 'FXAA (extreme)')), '', True),
    _s(GRAPHICS, ANISO, ANISO_INFO, ('GPU', 'anisotropic_override'),
       (('-1', 'As the game asks'), ('0', 'Off'), ('1', '1x'), ('2', '2x'), ('3', '4x'),
        ('4', '8x'), ('5', '16x')), '-1'),
    _s(GRAPHICS, ASYNC, ASYNC_INFO, ('GPU', 'async_shader_compilation'), YES_NO, 'true'),
    _s(GRAPHICS, 'Accuracy', 'Accurate fixes wrong colours and shadows in some games. Slower.',
       ('GPU', 'render_target_path_vulkan'),
       (('', 'Automatic'), ('fbo', 'Fast'), ('fsi', 'Accurate')), '', True),
    _s(SCREEN, SCALING, SCALING_INFO, ('Display', 'postprocess_scaling_and_sharpening'),
       (('', 'Bilinear'), ('cas', 'CAS'), ('fsr', 'FSR')), '', True),
    _s(SCREEN, VSYNC, VSYNC_INFO, ('GPU', 'vsync'), YES_NO, 'true'),
    _s(SCREEN, 'Frame limit', 'The most frames per second the game may show.',
       ('GPU', 'framerate_limit'),
       (('0', 'Automatic'), ('30', '30'), ('60', '60'), ('120', '120')), '0'),
)


# ── Where each keeps them ───────────────────────────────────────────────────

class Place:
    """An emulator's own settings file, and that of one of its games."""

    def __init__(self, form, path, own_dir=None, own_form=None, own_key=None, sparse=False,
                 starts_empty=False, lacks=None):
        self.form, self.path = form, Path(path)
        self.own_dir, self.own_form = own_dir and Path(own_dir), own_form or form
        # The name a setting has in a game's file, or None when it has none.
        self.own_key = own_key or (lambda key, text: key)
        # Its file holds only what isn't the default.
        self.sparse = sparse
        # It makes this file only once something is changed.
        self.starts_empty = starts_empty
        # The values of a setting (by its id) this version doesn't have.
        self.lacks = lacks or (lambda _id: ())

    def own_file(self, game):
        """The game's own settings, None when it has none."""
        want = _plain(game)
        if not self.own_dir or len(want) < 6:
            return None
        try:
            found = [p for p in self.own_dir.iterdir()
                     if _plain(re.sub(r'^config_', '', p.name).split('.')[0]) == want]
        except OSError:
            return None
        found = [p / 'Config.json' if p.is_dir() else p for p in found]
        found = [p for p in found if p.is_file()]
        return found[0] if len(found) == 1 else None


def _plain(name):
    return re.sub(r'[^0-9A-Za-z]', '', str(name or '')).upper()


def _retrodeck(name, kind='config'):
    return Path.home() / '.var/app' / APP_ID / kind / name


def _pcsx2(exe, _settings, key='pcsx2'):
    data = pcsx2_standalone.data_dir(exe, key)
    return Place(Ini, data / 'inis/PCSX2.ini', data / 'gamesettings', sparse=True)


def _rpcs3(exe, _settings):
    folder = _retrodeck('rpcs3') if exe == RETRODECK else rpcs3_standalone.config_dir(exe)
    return Place(Yaml, folder / 'config.yml', folder / 'custom_configs')


def _cemu(exe, _settings):
    return Place(XmlTag, cemu_saves.install_for(exe).settings_file)


def _dolphin(exe, _settings):
    data, config = dolphin_standalone.own_folders(exe)

    def lacks(setting):
        # The television ones came with version 2612.
        if setting != 'Enhancements/PostProcessingShader':
            return ()
        have = dolphin_standalone.shaders(exe, [p.pid for p in processes('dolphin')])
        return {'crt_pi', 'crt_lottes_fast'} - have
    return Place(Ini, config / 'GFX.ini', data / 'GameSettings', sparse=True,
                 starts_empty=config.is_dir(), lacks=lacks,
                 own_key=lambda key, _text: (f'Video_{key[0]}', key[1]))


def _eden(exe, _settings):
    folder = eden_config.config_dir_for(exe)

    def own_key(key, text):
        mark = (*key[:-1], f'{key[-1]}\\use_global')
        return key if QtIni.get(text, mark) == 'false' else None
    return Place(QtIni, folder / 'qt-config.ini', folder / 'custom', own_key=own_key)


def _ryujinx(exe, settings):
    folder = ryujinx.data_dir_for(exe, settings)
    return Place(Json, folder / 'Config.json', folder / 'games')


def _shadps4(exe, _settings):
    folder = shadps4.data_dir(exe)
    return folder and Place(Json, folder / 'config.json', folder / 'custom_configs')


def _vita3k(exe, _settings):
    if exe != RETRODECK:
        return None
    folder = _retrodeck('Vita3K')
    return Place(Yaml, folder / 'config.yml', folder / 'config', XmlAnyAttribute)


def _xemu(exe, _settings):
    if exe == RETRODECK:
        places = [_retrodeck('xemu/xemu.toml'), _retrodeck('xemu/xemu/xemu.toml', 'data'),
                  _retrodeck('xemu/xemu.toml', 'data')]
    elif exe.startswith('flatpak:'):
        places = [Path.home() / '.var/app' / exe.split(':', 1)[1] / 'data/xemu/xemu/xemu.toml']
    else:
        places = [Path.home() / '.local/share/xemu/xemu/xemu.toml']
    # Without one it hasn't been set up, and there is nothing to add to.
    found = next((p for p in places if p.is_file()), None)
    return found and Place(Toml, found, sparse=True)


def _xenia(exe, _settings):
    folder = xenia.data_dir(exe)
    return Place(Toml, folder / xenia.CONFIG, folder / 'config')


_EMULATORS = {
    'pcsx2': (PCSX2, _pcsx2),
    'armsx2': (PCSX2, lambda exe, settings: _pcsx2(exe, settings, 'armsx2')),
    'rpcs3': (RPCS3, _rpcs3), 'cemu': (CEMU, _cemu), 'dolphin': (DOLPHIN, _dolphin),
    'eden': (EDEN, _eden), 'ryujinx': (RYUJINX, _ryujinx), 'shadps4': (SHADPS4, _shadps4),
    'vita3k': (VITA3K, _vita3k), 'xemu': (XEMU, _xemu), 'xenia': (XENIA, _xenia),
}


# ── One emulator, for one game ──────────────────────────────────────────────

def _known(spec, value):
    """The value as the list has it. A file can say it otherwise
    (``1.000000``, ``True``, 0 for off); one not in the list stays."""
    known = [v for v, _ in spec['values']]
    if {v.lower() for v in known} == {'true', 'false'}:
        value = {'0': 'false', '1': 'true', 'no': 'false', 'yes': 'true',
                 'off': 'false', 'on': 'true'}.get(value.lower(), value)
    return next((v for v in known if _same(v, value)), value)


def _same(a, b):
    if a.lower() == b.lower():
        return True
    try:
        return float(a) == float(b)
    except ValueError:
        return False


def _shown(value):
    return json.dumps(value) if isinstance(value, (bool, int, float)) else str(value)


class EmulatorSettings:
    """What core_settings.Files is to a core: current() and write(), and
    listing(), what the emulator has to choose from."""

    def __init__(self, key, name, executable, game='', settings=None):
        self.key, self.name, self.executable = key, name, str(executable or '')
        self.game = str(game or '')
        found = _EMULATORS.get(key)
        self._all, make = found or ((), None)
        self.place = make(self.executable, settings) if make and self.executable else None
        self._text = self._main()

    @property
    def pending_key(self):
        return f'{PREFIX}{self.key}:{self.executable}'

    @classmethod
    def from_pending(cls, pending_key, game, settings=None):
        key, _, executable = pending_key[len(PREFIX):].partition(':')
        return cls(key, key, executable, game, settings)

    @staticmethod
    def _read(path):
        try:
            return files.read(path) if path else None
        except FileNotFoundError:
            return None
        except OSError as e:
            logging.warning(f'could not read {path}: {e}')
            return None

    def _main(self):
        if not self.place:
            return None
        text = self._read(self.place.path)
        return '' if text is None and self.place.starts_empty \
            and not self.place.path.exists() else text

    def running(self):
        """It writes its settings back when it closes."""
        return bool(processes('pcsx2' if self.key == 'armsx2' else self.key))

    def _here(self, spec):
        """The setting as the emulator's file has it, None when it doesn't."""
        value = self.place.form.get(self._text, spec['keys'][0])
        return None if value is None else _shown(value)

    def _settings(self):
        """(setting, its value or None) of those this version has."""
        if self._text is None:
            return
        for spec in self._all:
            try:
                value = self._here(spec)
            except (ValueError, IndexError) as e:
                logging.debug(f"{self.key}: {spec['id']}: {e}")
                continue
            if value is not None or self.place.sparse:
                yield spec, value

    def _own(self):
        """(file, text) of the game's own settings, or (None, '')."""
        path = self.place and self.place.own_file(self.game)
        text = self._read(path) if path else None
        return (path, text) if text is not None else (None, '')

    def _own_value(self, spec, text):
        try:
            key = self.place.own_key(spec['keys'][0], text)
            value = self.place.own_form.get(text, key) if key else None
        except (ValueError, IndexError):
            return None
        return None if value is None else _shown(value)

    def current(self):
        """What the game started with, in the words of listing()."""
        path, text = self._own()
        found = {}
        for spec, value in self._settings():
            own = self._own_value(spec, text) if path else None
            value = own if own is not None else value
            if value is not None:
                found[spec['id']] = _known(spec, value)
        return found

    def listing(self, language='en'):
        """As core_settings.read() has it."""
        def say(text):
            return FRENCH.get(text, text) if str(language).lower().startswith('fr') else text
        current, options, sections = self.current(), [], {}
        for spec, _ in self._settings():
            lacks = self.place.lacks(spec['id'])
            values = [[v, say(label)] for v, label in spec['values'] if v not in lacks]
            if len(values) < 2:
                continue
            now = current.get(spec['id'], spec['default'])
            if now not in [v for v, _ in values]:
                values.insert(0, [now, now or '-'])     # chosen in the emulator
            sections[spec['section']] = say(spec['section'])
            options.append({'key': spec['id'], 'name': say(spec['name']),
                            'info': say(spec['info']), 'category': spec['section'],
                            'values': values, 'default': spec['default']})
        return {'core': self.name, 'options': options, 'categories': sections, 'hidden': []}

    def _put(self, form, text, key, spec, value):
        """The value in the words of the file it goes into."""
        old = form.get(text, key)
        if form is Json:
            value = _typed(value, old)
        elif form is Toml and spec['text']:
            value = f"'{value}'" if old is None else value
        text = form.put(text, key, value)
        if form is QtIni:
            # Eden ignores a value marked as the default.
            text = form.put(text, (*key[:-1], f'{key[-1]}\\default'), 'false')
        return text

    def write(self, new, _defaults=None):
        """Into the emulator's file, and into the game's own where that says
        something else. Read anew: it may have been written since."""
        self._text = self._main()
        specs = {spec['id']: spec for spec, _ in self._settings()}
        path, own = self._own()
        text, own_text = self._text, own
        for name, value in new.items():
            spec = specs.get(name)
            if spec is None:
                continue
            for key in spec['keys']:
                text = self._put(self.place.form, text, key, spec, value)
                own_key = path and self.place.own_key(key, own_text)
                if own_key and self.place.own_form.get(own_text, own_key) is not None:
                    own_text = self._put(self.place.own_form, own_text, own_key, spec, value)
        if text != self._text:
            files.write(self.place.path, text)
        if path and own_text != own:
            files.write(path, own_text)
        self._text = text


def _typed(value, like):
    """A JSON value of the kind the file already has there."""
    if isinstance(like, bool):
        return value == 'true'
    if isinstance(like, (int, float)):
        number = float(value)
        return int(number) if number.is_integer() and isinstance(like, int) else number
    return value
