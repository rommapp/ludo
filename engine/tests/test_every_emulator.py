"""A new emulator isn't done when it starts: this fails until the in-game menu
knows its save folders, its settings, and whether it has save states."""
import ast
import inspect
import re
import sys
import textwrap
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from romm_sync_engine import emulator_settings, pcsx2_standalone, sync_core  # noqa: E402

Client = next(c for c in vars(sync_core).values()
              if inspect.isclass(c) and '_standalone_save_roots' in vars(c))

# Can the menu save and load a state in it? Yes takes a session of its own, as
# ingame_pcsx2 is. No is an answer as well, once looked into: these have no
# states, or nothing another program can ask for them.
STATES = {
    'pcsx2': True, 'armsx2': True,
    'cemu': False, 'dolphin': False, 'eden': False, 'rpcs3': False, 'ryujinx': False,
    'shadps4': False, 'vita3k': False, 'xemu': False, 'xenia': False,
}


def every_emulator():
    source = inspect.getsource(Client._retrodeck_emulator_status)
    inside_retrodeck = set(re.findall(r"\('(\w+)', '[^']+', retrodeck_\w+\)", source))
    assert inside_retrodeck, 'RetroDECK\'s own are listed in another way now'
    return (set(sync_core.STANDALONE_EMULATORS) | set(sync_core.OPTIONAL_STANDALONE_EMULATORS)
            | set(pcsx2_standalone.specs('aarch64')) | inside_retrodeck)   # ARMSX2: ARM only


def test_settings():
    assert set(emulator_settings._EMULATORS) == every_emulator()


def test_states():
    assert set(STATES) == every_emulator()
    assert {key for key, has in STATES.items() if has} == set(pcsx2_standalone.KEYS)


def test_save_folders():
    """What Exit waits for, so that it never closes one that is still saving."""
    tree = ast.parse(textwrap.dedent(inspect.getsource(Client._standalone_save_roots)))
    known = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare) and ast.unparse(node.left) == 'key':
            keys = eval(ast.unparse(node.comparators[0]), vars(sync_core))
            known |= {keys} if isinstance(keys, str) else set(keys)
    assert every_emulator() - known == set()


if __name__ == '__main__':
    for name, fn in list(globals().items()):
        if name.startswith('test_') and callable(fn):
            fn()
            print('ok', name)
    print('all passed')
