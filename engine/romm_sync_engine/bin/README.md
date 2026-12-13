# Bundled binaries

## `libsigil.so` — argosy-sigil (x86-64)

Reads the game-native title ID out of a ROM -- every disc and cartridge
platform Ludo syncs, a game zipped whole, and Switch NSP/XCI, whose ID lives in
an NCA header encrypted under a key from `prod.keys`. Argosy reads games with
the same library, which is what keeps the two clients agreeing on whose save is
whose. See `title_ids` for how it
is used and `switch_content` for what depends on it.

It lives **inside the package**, not in a sibling `bin/`, because that is the
one location both builds already carry. The Decky zip vendors
`romm_sync_engine` wholesale (`cp -rL py_modules/*`), and the desktop app
imports the engine straight from the tree — so a file here reaches a user
without either build script learning anything new. A top-level `bin/` does not:
`decky-build.sh` never copies one, which is why the `7zz` beside this comment's
sibling README has never actually shipped.

Without it nothing breaks: identification falls back to reading filenames,
which is correct for tagged dumps and blind for everything else. That fallback
was the *only* behaviour before this was bundled, and it is why a plainly named
"Metroid Dread.xci" could not be told apart from its own update.

- Version: upstream commit `939434f` (2026-12-07), the one line of
  `SIGIL_COMMIT` here, written by `scripts/build_sigil.sh` for every
  architecture at once. The library's own version string (`1.0.0` for this
  build, `0.1.0-dev` for every earlier one) says nothing about a commit, so
  that file is the record; `SIGIL_COMMIT` in the script pins what it builds.
- Source: https://github.com/rommapp/argosy-sigil (MPL-2.0)
- Built by: `scripts/build_sigil.sh --arch x86_64` (cmake, gcc 12.2 and
  glibc 2.36 in a `debian:bookworm` container), which installs its result here
- Contents: every extractor (3DS and Wii U included), the CHD, CSO, zip and
  ZArchive readers, and the save-unit resolver. zlib, zstd, lzma, libchdr and
  tiny-AES-c are vendored upstream and linked in statically.
- Links: libc only. Highest requirement `GLIBC_2.33` — fine on SteamOS 3
  (2.36+), Arch, Fedora, Debian 12, Ubuntu 22.04+; too new for Ubuntu 20.04.
- Loading: `title_ids` refuses a build without `sigil_save_resolve`, i.e. one
  older than this, because it reports the same version and would silently
  read far fewer formats.

To refresh: bump `SIGIL_COMMIT` in `scripts/build_sigil.sh`, run it with
`--arch x86_64` and `--arch aarch64` (docker or podman, from any machine), and
commit every result with `SIGIL_COMMIT` here. CI's `sigil` job rebuilds both in
the same container and fails when a committed binary no longer exports what a
fresh build does, or needs a newer glibc; `engine/tests/test_sigil_bundle.py`
checks the committed files agree with each other and with the pin.

## Other architectures

`libsigil.so` here is the x86-64 build. Builds for other architectures live in a
subdirectory named for `uname -m`, e.g. `aarch64/libsigil.so` for ARM handhelds
running Decky. `title_ids` tries the matching subdirectory first. Run
`scripts/build_sigil.sh --arch <arch>` (it installs into the right place) and
commit the result. An arch with no build of its own falls back to
filename-only identification, as described above.

- `aarch64/libsigil.so`: upstream commit `939434f`, the same as the x86-64
  build, by `scripts/build_sigil.sh --arch aarch64` (`debian:bookworm` arm64,
  gcc 12.2, glibc 2.36). All 81 upstream tests pass; the exported symbols are
  the x86-64 build's. Links libc only, highest requirement `GLIBC_2.33`, the
  same floor as the x86-64 build. The build before it (`4d94424`) was tested on an AYN Odin 3 running Armada OS
  (glibc 2.43). The one before that was `8a3b008`, from before Sigil's
  save collect/restore API: `sigil_saves.available()` was False on ARM, and
  identification lacked the fixes between the two commits.

## `7zz` — 7-Zip 26.06

`x86_64/7zz` and `aarch64/7zz` unpack `.7z` downloads. Disc games (`.cue` +
`.bin`, `.gdi`, multi-track sets) must be unpacked before RetroArch can load
them; only single-file cartridge games load straight from an archive. SteamOS
and handheld distros ship no `7z`, and the Decky zip carries no `py7zr`, so
without these a `.7z` disc game failed to launch there. `sync_core._find_7z()`
tries the subdirectory for `uname -m` first, and restores the executable bit
if an installer dropped it.

Both are the official builds, unmodified, from
https://github.com/ip7z/7zip/releases/tag/26.06 (7-Zip, 2026-11-06):

- `7z2606-linux-x64.tar.xz` sha256 `2b539cf067b2ad48e1baa5093dbaa8818b73542d1222a0ffde9dc5f2922ea62e`
  - `x86_64/7zz` sha256 `f94066e93f9a807547a3bff1021b3ec79d5ea4f57dfead018e9698182ad283b5`, highest requirement `GLIBC_2.16`
- `7z2606-linux-arm64.tar.xz` sha256 `edcc408aacce77da5223728f2eceb5e9f6dc713b8a9df934ad21e2a7f7560627`
  - `aarch64/7zz` sha256 `798bf71d3e2c33ae098c32965b9868e1b4ae8bfaeeba9bed06d9eabceffcd1a4`, highest requirement `GLIBC_2.17`
- License: the 7-Zip License (main code GNU LGPL v2.1+; parts BSD 3-clause; the
  unRAR code under its own restriction). See https://www.7-zip.org/license.txt

The aarch64 build was tested on an Anbernic RG556 listing a 363 MB PSX `.7z`.
