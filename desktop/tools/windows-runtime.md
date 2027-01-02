# Windows x64 backend

The desktop shell expects `python/python.exe` and `app-src/desktop/backend/server.py` under
Electron's resources directory. This build produces those directories and notices.
The renderer, installer and release workflow are separate.

## Build and exercise it

Use Windows x64 with CPython 3.14 (including pip), Git, CMake, Visual Studio's
C++ workload and 7-Zip. From a clean Ludo checkout in PowerShell run

```powershell
$pin = (Get-Content engine/romm_sync_engine/bin/SIGIL_COMMIT -Raw).Trim()
git clone https://github.com/rommapp/argosy-sigil sigil-build/source
git -C sigil-build/source checkout --detach $pin
git -C sigil-build/source submodule update --init --recursive
python desktop/tools/prepare_windows_runtime.py --sigil sigil-build/source
& desktop/runtime/windows-x64/python/python.exe -B desktop/tests/windows_runtime.py
```

Pass `--output` to stage a fresh directory elsewhere. Existing output is never
overwritten. Keep the tree outside ASAR. The embedded interpreter ignores the
user site, registry and Python environment. It ships without pip. The backend
checks native file hashes and required imports before it announces readiness.

The smoke test starts the real server with only System32 on PATH, calls an RPC
and closes the owner pipe. It also hides each native dependency in turn, checks
ZIP and 7z on Unicode paths, runs the engine's synthetic conversion tests and
restores two saves on a disposable sparse NTFS image. It requires no ROMs,
accounts or running RomM server. A hosted Windows runner has build tools installed,
so a clean Windows 11 installation remains a separate release check.

## Refresh dependencies

* Use the same Sigil revision, submodules and header as `scripts/build_sigil.sh`.
  The version string alone cannot identify the V2 sync layout. The DLL is built
  from source with the static MSVC runtime. Sigil and vendored notices are copied
  into `notices/`.
* The CPython embeddable ZIP and [7-Zip Extra](https://www.7-zip.org/download.html)
  are pinned by SHA-256 in `prepare_windows_runtime.py`. Verify new hashes against
  the official release pages. Only the standalone x64 `7za.exe` and its license
  are extracted from Extra. The corresponding [7-Zip source](https://github.com/ip7z/7zip/tree/26.06)
  is available under the terms in that license.
* For the wheel lock, use an empty directory on Windows x64 with CPython 3.14.
  Resolve the engine and desktop requirements with
  `uv pip compile engine/pyproject.toml desktop/backend/requirements.txt --python-version 3.14 --python-platform x86_64-pc-windows-msvc --only-binary :all: --generate-hashes -o resolved.txt`.
  Run `python -m pip download --only-binary=:all: --require-hashes -r resolved.txt -d wheels`.
  Keep each selected distribution's exact version and the matching wheel hash
  from `Get-ChildItem wheels/*.whl | ForEach-Object { python -m pip hash $_.FullName }`
  in `windows-requirements.txt`.
  Check the desktop requirements against both projects' runtime dependencies.
  Rerun the embedded job after any change. Wheel metadata and license files stay
  with their distributions.
