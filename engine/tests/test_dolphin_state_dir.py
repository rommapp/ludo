"""GameCube states live in states/dolphin-emu/, where the libretro core reads them.

Run with `python3 engine/tests/test_dolphin_state_dir.py`.

The Dolphin core names itself "dolphin-emu", and RetroArch (sorting states by
core) reads and writes states/dolphin-emu/. Ludo mapped the core to "Dolphin",
so before each launch it moved the game's states into states/Dolphin/, where
the core never looked: quick saves made in a session were gone at the next one.
States already stranded in states/Dolphin/ come back on the next launch.
"""

import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

home = tempfile.mkdtemp()
os.environ['HOME'] = home

from romm_sync_engine.sync_core import AutoSyncManager, RetroArchInterface  # noqa: E402

FAILURES = []


def check(name, got, want):
    ok = got == want
    print(f"{'ok  ' if ok else 'FAIL'} {name}: got={got!r} want={want!r}")
    if not ok:
        FAILURES.append(name)


class FakeRetroArch:
    def __init__(self, states, real):
        self.save_dirs = {'states': states}
        self._real = real

    def get_save_subdir_mode(self, save_type='saves'):
        return 'core'

    def get_retroarch_directory_name(self, name):
        return self._real.get_retroarch_directory_name(name)


def main():
    real = RetroArchInterface()
    for name in ('dolphin', 'dolphin_emu', 'dolphin-emu'):
        check(f"{name} -> folder", real.get_retroarch_directory_name(name), 'dolphin-emu')
    check("upload label", real.get_romm_emulator_name('dolphin-emu'), 'dolphin_emu')

    states = Path(home, 'states')
    stranded = states / 'Dolphin'
    stranded.mkdir(parents=True)
    old = stranded / 'Mario Power Tennis.state'
    old.write_bytes(b'quick save made yesterday')
    auto = stranded / 'Mario Power Tennis.state.auto'
    auto.write_bytes(b'auto state')
    other = states / 'dolphin-emu' / 'Pokemon XD - Gale of Darkness.state'
    other.parent.mkdir(parents=True)
    other.write_bytes(b'another game')
    past = time.time() - 3600
    os.utime(old, (past, past))

    mgr = AutoSyncManager.__new__(AutoSyncManager)
    mgr.retroarch = FakeRetroArch(states, real)
    mgr._launch_stems = {}
    mgr.log = lambda msg: None
    game = {'rom_id': 6964, 'name': 'Mario Power Tennis',
            'local_path': '/roms/gc/Mario Power Tennis.rvz'}
    mgr.reconcile_game_states(game, 'dolphin')

    target = states / 'dolphin-emu'
    check("quick save back where the core reads",
          (target / 'Mario Power Tennis.state').read_bytes(), b'quick save made yesterday')
    check("auto state back too", (target / 'Mario Power Tennis.state.auto').exists(), True)
    check("stranded copy gone", old.exists(), False)
    check("other game untouched", other.read_bytes(), b'another game')
    _, where, _ = mgr.state_location_for_game(game, 'dolphin')
    check("launch reads dolphin-emu", where, target)

    print()
    print(f"{len(FAILURES)} failure(s)" if FAILURES else "all checks passed")
    return 1 if FAILURES else 0


if __name__ == '__main__':
    sys.exit(main())
