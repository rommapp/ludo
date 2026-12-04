"""The bundled libsigil.so builds agree with each other and with the pin.

One library per architecture is committed under romm_sync_engine/bin, and the
only thing that rebuilt them was a maintainer's hand. These checks catch what
drifts between two hands: bin/SIGIL_COMMIT (one line, written by
scripts/build_sigil.sh) must be the full hash of the commit the script pins;
every committed library must export the same symbols as the x86-64 one (a
build of another commit lacks or adds entry points) and require no newer glibc
than the floor the README promises. The symbol checks need binutils (nm,
objdump) and skip without them; the pin check always runs.
"""
import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from romm_sync_engine import title_ids  # noqa: E402

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
BIN = ROOT / 'engine' / 'romm_sync_engine' / 'bin'
SCRIPT = ROOT / 'scripts' / 'build_sigil.sh'
GLIBC_FLOOR = 'GLIBC_2.33'
failures = []


def check(name, got, want):
    if got != want:
        failures.append(name)
        print(f'FAIL {name}: got={got!r} want={want!r}')


def pinned_commit():
    m = re.search(r'^SIGIL_COMMIT="\$\{SIGIL_COMMIT:-([0-9a-f]+)\}"', SCRIPT.read_text(), re.M)
    return m.group(1) if m else None


def committed_libraries():
    return sorted(BIN.glob('**/libsigil.so'))


def exports(lib):
    out = subprocess.run(['nm', '-D', '--defined-only', str(lib)], capture_output=True, text=True, check=True).stdout
    return sorted(line.split()[-1] for line in out.splitlines() if line.strip())


def glibc_floor(lib):
    out = subprocess.run(['objdump', '-T', str(lib)], capture_output=True, text=True, check=True).stdout
    versions = set(re.findall(r'GLIBC_[0-9.]+', out))
    return max(versions, key=lambda v: tuple(int(x) for x in v.split('_')[1].split('.')), default=None)


def pin_file_matches_script():
    pin = pinned_commit()
    check('the script pins a commit', bool(pin), True)
    recorded = title_ids.bundled_commit()
    check('bin/SIGIL_COMMIT exists and is one full hash', bool(recorded and re.fullmatch(r'[0-9a-f]{40}', recorded)), True)
    if pin and recorded:
        check('bin/SIGIL_COMMIT is the commit the script pins', recorded.startswith(pin), True)
    # Every architecture that ships has a build; x86-64 is the reference.
    check('the x86-64 library is committed', (BIN / 'libsigil.so').exists(), True)


def libraries_agree():
    if not (shutil.which('nm') and shutil.which('objdump')):
        print('skip: no binutils (nm, objdump)')
        return
    libs = committed_libraries()
    reference = BIN / 'libsigil.so'
    ref_exports = exports(reference)
    check('the reference library exports the saves API', 'sigil_save_resolve' in ref_exports, True)
    for lib in libs:
        rel = lib.relative_to(BIN)
        floor = glibc_floor(lib)
        newer = floor and tuple(map(int, floor.split('_')[1].split('.'))) > tuple(map(int, GLIBC_FLOOR.split('_')[1].split('.')))
        check(f'{rel} needs no glibc newer than {GLIBC_FLOOR}', (floor, bool(newer)), (floor, False))
        if lib != reference:
            got, want = exports(lib), ref_exports
            if got != want:
                # Sigil's own entry points first: they say which API is missing.
                by_api = lambda n: (not n.startswith('sigil_'), n)  # noqa: E731
                missing = sorted(set(want) - set(got), key=by_api)[:5]
                extra = sorted(set(got) - set(want), key=by_api)[:5]
                print(f'  {rel}: {len(got)} exports vs {len(want)}; missing e.g. {missing}; extra e.g. {extra}')
            check(f'{rel} exports the same symbols as the x86-64 build', got == want, True)


def main():
    pin_file_matches_script()
    libraries_agree()
    if failures:
        print(f'{len(failures)} failure(s)')
        return 1
    print('ok')
    return 0


if __name__ == '__main__':
    sys.exit(main())
