#!/usr/bin/env bash
# Build libsigil.so for Ludo.
#
# argosy-sigil (https://github.com/rommapp/argosy-sigil, MPL-2.0) reads the
# game-native title ID out of a ROM, and names the save files an emulator keeps
# for it. Argosy, the Android RomM client, uses the same library for both, which
# is the point of bundling it: two clients that read a game's identity the same
# way agree on which save is whose.
#
# The full upstream build: every extractor (3DS and Wii U included), the CHD,
# CSO, zip and ZArchive readers, and the save-unit resolver. Its dependencies
# (zlib, zstd, lzma, libchdr, tiny-AES-c) are vendored as submodules and linked
# statically, so the result still needs nothing but libc.
#
#   ./scripts/build_sigil.sh [build-dir]                  # on this machine, with its toolchain
#   ./scripts/build_sigil.sh --arch aarch64 [build-dir]   # in the pinned container, for that arch
#   ./scripts/build_sigil.sh --arch x86_64 --verify       # build, compare with the committed one, install nothing
#
# --arch builds inside a debian:bookworm container for the architecture named,
# whatever this machine is (docker or podman; a foreign arch needs QEMU
# user-mode emulation, which Docker Desktop ships and docker/setup-qemu-action
# installs). Every committed binary comes from that one toolchain, so a
# maintainer on any machine regenerates the aarch64 library with one command,
# and CI's `sigil` job rebuilds both architectures and compares. Without --arch
# the build runs on this machine, as before.
#
# --verify builds the same way, then compares the result with the binary
# committed for that architecture: the exported symbols and the glibc floor,
# which is what matters for loading. Byte identity is not promised across
# toolchains, so it is reported, not required. Nothing is installed.
#
# Then point Ludo at the result, or let it pick up the copy installed into the
# engine package:
#   export LUDO_SIGIL_LIB=<build-dir>/libsigil.so
set -euo pipefail

# The commit Ludo is built and tested against. Bump deliberately, and rebuild
# every architecture: engine/romm_sync_engine/bin/SIGIL_COMMIT records the
# commit the committed binaries came from, and CI fails when a fresh build of
# this commit no longer matches one of them.
SIGIL_REPO="${SIGIL_REPO:-https://github.com/rommapp/argosy-sigil}"
SIGIL_COMMIT="${SIGIL_COMMIT:-4d94424}"
# The toolchain the committed binaries come from (gcc 12.2, glibc 2.36).
SIGIL_IMAGE="${SIGIL_IMAGE:-debian:bookworm}"
# The newest glibc symbol version a build may require. SteamOS 3 ships 2.36,
# Debian 12 2.36, Ubuntu 22.04 2.35; a build that needs more than this would
# load on the machine that made it and on little else.
SIGIL_GLIBC_FLOOR="${SIGIL_GLIBC_FLOOR:-GLIBC_2.33}"

usage() { sed -n '15,33p' "$0" | sed 's/^# \{0,1\}//'; }

ARCH=""; VERIFY=0; BUILD_DIR=""; IN_CONTAINER=0
while [ $# -gt 0 ]; do
  case "$1" in
    --arch) ARCH="${2:?--arch needs x86_64 or aarch64}"; shift 2 ;;
    --arch=*) ARCH="${1#--arch=}"; shift ;;
    --verify) VERIFY=1; shift ;;
    --in-container) IN_CONTAINER=1; shift ;;   # internal: this script re-run inside the image
    -h|--help) usage; exit 0 ;;
    -*) echo "unknown option: $1" >&2; usage >&2; exit 2 ;;
    *) BUILD_DIR="$1"; shift ;;
  esac
done

# Resolved before any cd: "$0" may be relative.
REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BUILD_DIR="${BUILD_DIR:-$PWD/sigil-build}"
SRC_DIR="$BUILD_DIR/argosy-sigil"
BIN_ROOT="$REPO_ROOT/engine/romm_sync_engine/bin"

normalise_arch() {
  case "$1" in
    amd64|x86_64) echo x86_64 ;;
    arm64|aarch64) echo aarch64 ;;
    *) echo "$1" ;;
  esac
}
HOST_ARCH="$(normalise_arch "$(uname -m)")"

# ---------------------------------------------------------------------------
# --arch, from the host: run this same script inside the pinned image, for the
# architecture asked, with the repository and the build directory mounted. The
# container runs as root (apt needs it) and hands every file it wrote back to
# the caller's uid before it exits.
if [ -n "$ARCH" ] && [ "$IN_CONTAINER" = 0 ]; then
  ARCH="$(normalise_arch "$ARCH")"
  case "$ARCH" in
    x86_64) PLATFORM=linux/amd64 ;;
    aarch64) PLATFORM=linux/arm64 ;;
    *) echo "--arch: x86_64 or aarch64, not $ARCH" >&2; exit 2 ;;
  esac
  ENGINE="$(command -v docker || command -v podman || true)"
  [ -n "$ENGINE" ] || { echo "--arch needs docker or podman" >&2; exit 1; }
  mkdir -p "$BUILD_DIR"
  BUILD_DIR="$(cd "$BUILD_DIR" && pwd)"
  echo "==> $SIGIL_IMAGE for $ARCH ($PLATFORM) via $(basename "$ENGINE")"
  exec "$ENGINE" run --rm --platform "$PLATFORM" \
    -v "$REPO_ROOT:/ludo" -v "$BUILD_DIR:/build" -w /build \
    -e SIGIL_REPO -e SIGIL_COMMIT -e SIGIL_GLIBC_FLOOR \
    -e "SIGIL_WANT_ARCH=$ARCH" -e "SIGIL_VERIFY=$VERIFY" \
    -e "HOST_UID=$(id -u)" -e "HOST_GID=$(id -g)" \
    "$SIGIL_IMAGE" bash -c '
      set -euo pipefail
      [ "$(uname -m)" = "$SIGIL_WANT_ARCH" ] || { echo "the container runs as $(uname -m), not $SIGIL_WANT_ARCH: QEMU user-mode emulation is missing" >&2; exit 1; }
      export DEBIAN_FRONTEND=noninteractive
      apt-get update -qq >/dev/null
      apt-get install -y -qq --no-install-recommends gcc libc6-dev make cmake git ca-certificates binutils >/dev/null
      # The mounted checkout and build belong to another uid; git refuses them
      # otherwise. Not from /ludo: the .git file of a worktree points outside the
      # container, and git reads the cwd before any command, config included.
      git config --global --add safe.directory "*"
      status=0
      /ludo/scripts/build_sigil.sh --in-container --arch "$SIGIL_WANT_ARCH" ${SIGIL_VERIFY:+$([ "$SIGIL_VERIFY" = 1 ] && echo --verify)} /build || status=$?
      # Hand back what was written: the build tree, and the files installed in the repo.
      chown -R "$HOST_UID:$HOST_GID" /build
      for f in /ludo/engine/romm_sync_engine/bin /ludo/engine/tests/sigil.h; do
        [ -e "$f" ] && chown -R "$HOST_UID:$HOST_GID" "$f"
      done
      exit $status
    '
fi

ARCH="$(normalise_arch "${ARCH:-$HOST_ARCH}")"
[ "$ARCH" = "$HOST_ARCH" ] || { echo "cannot build $ARCH on a $HOST_ARCH machine without --arch (the container path)" >&2; exit 1; }

for tool in gcc git cmake objdump nm; do
  command -v "$tool" >/dev/null || { echo "$tool is required"; exit 1; }
done

mkdir -p "$BUILD_DIR"
# From the build directory, not the repository: git reads the cwd's .git before
# cloning, and a worktree's .git file points outside the container's mounts.
cd "$BUILD_DIR"
if [ ! -d "$SRC_DIR/.git" ]; then
  echo "==> cloning argosy-sigil"
  git clone "$SIGIL_REPO" "$SRC_DIR"
fi
cd "$SRC_DIR"
git fetch --quiet origin
git checkout --quiet "$SIGIL_COMMIT"
FULL_COMMIT="$(git rev-parse HEAD)"
echo "==> argosy-sigil $(git rev-parse --short HEAD) ($FULL_COMMIT)"
git submodule update --init --depth 1

echo "==> compiling ($ARCH)"
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release \
  -DSIGIL_BUILD_SHARED=ON -DSIGIL_BUILD_CLI=OFF -DSIGIL_BUILD_TESTS=ON >/dev/null
cmake --build build -j"$(nproc)" >/dev/null 2>&1
echo "==> upstream unit tests"
(cd build && ctest --output-on-failure | grep -E 'tests passed|tests failed')

LIB="$(readlink -f build/libsigil.so)"
if ldd "$LIB" | grep -vqE 'linux-vdso|libc\.so|ld-linux'; then
  echo "!! libsigil.so links more than libc:"
  ldd "$LIB"
  exit 1
fi
cp "$LIB" "$BUILD_DIR/libsigil.so"

# What a loader sees: the versioned glibc symbols the build requires, and the
# symbols it exports. The floor must stay within the promise above; a build
# that needs a newer glibc comes from a newer toolchain, and the fix is to
# build in the container (--arch) rather than to raise the promise.
glibc_floor() { objdump -T "$1" | grep -o 'GLIBC_[0-9.]*' | sort -uV | tail -1; }
exports() { nm -D --defined-only "$1" | awk '{print $NF}' | sort; }
FLOOR="$(glibc_floor "$BUILD_DIR/libsigil.so")"
if [ "$(printf '%s\n' "$SIGIL_GLIBC_FLOOR" "$FLOOR" | sort -V | tail -1)" != "$SIGIL_GLIBC_FLOOR" ]; then
  echo "!! this build needs $FLOOR; the committed binaries promise $SIGIL_GLIBC_FLOOR at most."
  echo "   Build in the pinned container instead: scripts/build_sigil.sh --arch $ARCH"
  exit 1
fi

# x86-64 keeps the original bin/libsigil.so; every other arch gets its own
# subdirectory (bin/aarch64/libsigil.so), which title_ids tries first on that
# arch. See engine/romm_sync_engine/bin/README.md.
BUNDLE_DIR="$BIN_ROOT"
[ "$ARCH" = x86_64 ] || BUNDLE_DIR="$BIN_ROOT/$ARCH"
COMMITTED="$BUNDLE_DIR/libsigil.so"

if [ "$VERIFY" = 1 ]; then
  echo "==> comparing with $COMMITTED"
  [ -f "$COMMITTED" ] || { echo "!! no committed binary for $ARCH"; exit 1; }
  status=0
  if ! diff <(exports "$COMMITTED") <(exports "$BUILD_DIR/libsigil.so") >"$BUILD_DIR/exports.diff"; then
    echo "!! the exported symbols differ (< committed, > fresh build):"
    cat "$BUILD_DIR/exports.diff"
    status=1
  else
    echo "   exports: $(exports "$COMMITTED" | wc -l) symbols, identical"
  fi
  CFLOOR="$(glibc_floor "$COMMITTED")"
  if [ "$CFLOOR" != "$FLOOR" ]; then
    echo "!! glibc floor: committed $CFLOOR, fresh build $FLOOR"; status=1
  else
    echo "   glibc floor: $FLOOR, identical"
  fi
  if [ -f "$BIN_ROOT/SIGIL_COMMIT" ] && [ "$(cat "$BIN_ROOT/SIGIL_COMMIT")" != "$FULL_COMMIT" ]; then
    echo "!! bin/SIGIL_COMMIT says $(cat "$BIN_ROOT/SIGIL_COMMIT"), this build is $FULL_COMMIT"; status=1
  fi
  if cmp -s "$COMMITTED" "$BUILD_DIR/libsigil.so"; then
    echo "   bytes: identical"
  else
    echo "   bytes: differ (expected across toolchains; the symbols and the floor are the contract)"
  fi
  [ "$status" = 0 ] && echo "==> $ARCH: the committed binary matches a fresh build of $SIGIL_COMMIT" \
                    || echo "==> $ARCH: the committed binary does not match a fresh build of $SIGIL_COMMIT"
  exit $status
fi

# Install into the engine package, which is where a shipped build lives: both
# the Decky zip and the desktop app carry romm_sync_engine wholesale, so a file
# there reaches users without either build script changing. title_ids finds it
# with no env var set.
if [ -d "$BIN_ROOT" ]; then
  mkdir -p "$BUNDLE_DIR"
  cp "$BUILD_DIR/libsigil.so" "$COMMITTED"
  # One line, the full hash, for every architecture: the record of what the
  # committed binaries were built from, since the library's own version string
  # says nothing about a commit.
  echo "$FULL_COMMIT" > "$BIN_ROOT/SIGIL_COMMIT"
  echo "==> installed into $COMMITTED"
fi
# The header the bundled build came from, so test_sigil_saves can check the
# ctypes mirrors in sigil_saves.py against it.
cp "$SRC_DIR/include/sigil.h" "$REPO_ROOT/engine/tests/sigil.h"

echo
echo "built: $BUILD_DIR/libsigil.so ($(git rev-parse --short HEAD), $ARCH)"
echo "  glibc floor: $FLOOR"
echo
echo "Ludo picks this up automatically. To force a specific build instead:"
echo "  export LUDO_SIGIL_LIB=$BUILD_DIR/libsigil.so"
echo "  python3 scripts/eden_doctor.py"
