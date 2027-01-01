"""A core's own settings: reading the list, and which options file gets what."""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from romm_sync_engine import core_settings as cs  # noqa: E402

DEFAULTS = {'a': '0', 'b': '0'}


def lay(root, **files):
    paths = {}
    for name, text in files.items():
        paths[name] = root / f'{name}.opt'
        if text is not None:
            paths[name].write_text(text)
    return paths


def test_only_the_file_in_use_and_the_cores_change(root):
    p = lay(root, Core='a = "0"\nb = "1"\n# note\n', Game='a = "2"\n', Same='a = "0"\n', Own='a = "3"\n')
    f = cs.Files(p['Core'], p['Core'], [p['Game'], p['Same'], p['Own']], root / 'roms' / 'Game.sfc')
    assert f.used == p['Game'] and f.current() == {'a': '2'}
    f.write({'a': '1'}, DEFAULTS)
    assert p['Core'].read_text() == 'a = "1"\nb = "1"\n# note\n'
    assert [cs.values_in(p[n])['a'] for n in ('Game', 'Same', 'Own')] == ['1', '1', '3']


def test_a_folders_file_is_used_and_own_files_can_be_off(root):
    p = lay(root, Core='', snes='a = "1"\n')
    game = root / 'snes' / 'Game.sfc'
    assert cs.Files(p['Core'], p['Core'], [p['snes']], game).used == p['snes']
    assert cs.Files(p['Core'], p['Core'], [p['snes']], game, own_files=False).used == p['Core']


def test_a_new_file_starts_from_the_shared_one(root):
    p = lay(root, Core=None, shared='a = "1"\nb = "2"\n')
    f = cs.Files(p['Core'], p['shared'])
    assert f.current() == {'a': '1', 'b': '2'}
    f.write({'a': '0'}, DEFAULTS)
    assert cs.values_in(p['Core']) == {'a': '0', 'b': '2'}
    assert cs.values_in(p['shared'])['a'] == '1'


def test_a_link_stays_a_link(root):
    p = lay(root, real='a = "0"\n')
    link = root / 'Core.opt'
    link.symlink_to(p['real'])
    cs.Files(link, link).write({'a': '1'}, DEFAULTS)
    assert link.is_symlink() and cs.values_in(p['real']) == {'a': '1'}


def option(key, values=('0', '1'), category='', default='0'):
    return {'key': key, 'name': key, 'info': '', 'category': category, 'default': default,
            'values': [[v, v] for v in values]}


def test_what_is_shown(root):
    found = {'categories': {'v': 'Video'}, 'hidden': ['gone'], 'options': [
        option('a'), option('gone'), option('one', ['0']), option('pcsx2_bios'),
        option('b', category='v'), option('c', category='nameless')]}
    got = cs.listing(found, {'a': 'dropped', 'b': '1'}, {'b': '0', 'c': 'bad'})
    assert [(s['name'], [(o['key'], o['was'], o['value']) for o in s['options']]) for s in got] == [
        ('', [('a', '0', '0'), ('c', '0', '0')]), ('Video', [('b', '1', '0')])]
    assert cs.listing({'options': [option('a', default='gone')]}, {})[0]['options'][0]['default'] == '0'


def test_put_off_until_written(root):
    p = lay(root, Core='a = "0"\n')
    pending = cs.Pending(root / 'x' / 'pending.json')
    assert not pending
    pending.keep('Core', {'a': '1'}, DEFAULTS, 'Game.sfc')
    pending.keep('Unknown', {'a': '1'})
    pending.write(lambda core, content: cs.Files(p['Core'], p['Core']) if core == 'Core' else None)
    assert cs.values_in(p['Core']) == {'a': '1'}
    assert pending.get('Core') == {} and pending.get('Unknown') == {'a': '1'}


CORE = r'''
#include <stddef.h>
struct value { const char *v, *l; };
struct def { const char *key, *desc, *desc2, *info, *info2, *cat; struct value values[128]; const char *dflt; };
struct cat { const char *key, *desc, *info; };
struct options { struct cat *cats; struct def *defs; };
struct intl { struct options *us, *local; };
struct var { const char *key, *value; };
struct shown { const char *key; _Bool visible; };
struct info { const char *name, *version, *ext; _Bool a, b; };
typedef _Bool (*env_t)(unsigned, void *);
void retro_get_system_info(struct info *i) { i->name = "Tiny"; }
void retro_init(void) {}
static struct cat cats[] = {{"v", "Video", ""}, {0}};
static struct def us[] = {{"tiny_size", "Video > Size", "Size", "How big", 0, "v", {{"1", "One"}, {"2", 0}, {0}}, "2"},
  {"tiny_more", "More", 0, 0, 0, 0, {{"on", 0}, {"off", 0}, {0}}, "on"}, {0}};
static struct def fr[] = {{"tiny_size", "Taille", 0, 0, 0, 0, {{"1", "Un"}, {0}}, 0}, {0}};
void retro_set_environment(env_t env) {
  unsigned lang = 0; env(39, &lang);
#ifdef OLD
  struct var vars[] = {{"tiny_size", "Size; 1|2"}, {0, 0}}; env(16, vars);
#else
  struct options u = {cats, us}, f = {0, fr}; struct intl i = {&u, lang == 2 ? &f : 0};
  env(68, &i); struct shown s = {"tiny_more", 0}; env(55, &s);
#endif
}
'''


def test_a_core_is_asked(root):
    cc = shutil.which('cc') or shutil.which('gcc')
    if not cc:
        print('   (no compiler here: skipped)')
        return
    (root / 'c.c').write_text(CORE)
    for name, flags in (('new', []), ('old', ['-DOLD'])):
        subprocess.run([cc, '-shared', '-fPIC', *flags, '-o', root / f'{name}.so', root / 'c.c'], check=True)

    def ask(name, language='en'):
        argv, env = cs.reader_command('/usr/bin/retroarch', root / f'{name}.so', root, language)
        return cs.read(argv, env)
    en, fr, old = ask('new'), ask('new', 'fr'), ask('old')
    size = en['options'][0]
    assert en['core'] == 'Tiny' and en['categories'] == {'v': 'Video'} and en['hidden'] == ['tiny_more']
    assert (size['name'], size['info'], size['default']) == ('Size', 'How big', '2')
    assert size['values'] == [['1', 'One'], ['2', '2']]
    assert (fr['options'][0]['name'], fr['options'][0]['values'][0]) == ('Taille', ['1', 'Un'])
    assert old['options'][0]['values'] == [['1', '1'], ['2', '2']]


def test_a_core_that_is_no_core(root):
    (root / 'x.so').write_text('no')
    try:
        cs.read(*cs.reader_command('retroarch', root / 'x.so', root))
    except cs.Unreadable:
        return
    raise AssertionError('it was believed')


def test_asked_inside_the_flatpak(root):
    for exe, app in (('flatpak run net.retrodeck.retrodeck', 'net.retrodeck.retrodeck'),
                     ('flatpak run org.libretro.RetroArch', 'org.libretro.RetroArch')):
        argv, _ = cs.reader_command(exe, '/c.so', root)
        assert argv[:2] == ['flatpak', 'run'] and app in argv and '--unshare=network' in argv


if __name__ == '__main__':
    for name, fn in list(globals().items()):
        if name.startswith('test_') and callable(fn):
            with tempfile.TemporaryDirectory() as d:
                fn(Path(os.path.realpath(d)))
            print('ok', name)
    print('all passed')
