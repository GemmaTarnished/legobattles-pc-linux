#!/usr/bin/env bash
# Build and boot the LEGO Battles PC port on Linux from a copy of this repo.
# Takes your European ROM as the first argument and does the whole pipeline:
# verify ROM -> extract -> build patched recompiler -> lift -> build runner -> boot.
#
# DEPENDENCIES (install these yourself BEFORE running; this script does NOT):
#   sudo apt install build-essential cmake python3 libsdl2-dev zlib1g-dev git
#   Needs a C++20 compiler, GNU make, Python 3 and sha1sum. ccache is optional.
#   OpenGL drivers are needed at runtime for the default 3D renderer.
#
# EXTERNAL TREES (not in this repo, not downloaded by this script):
#   NDSRECOMP  compatible ndsrecomp checkout: https://github.com/mstan/ndsrecomp
#              Treated as READ-ONLY. Must contain runner/, recompiler/, cmake/,
#              vendor/, tools/ and generated/ (the four BIOS C banks; see
#              port/BIOS-BANKS.md if they are missing).
#              No version is pinned upstream: compatibility is enforced by the
#              exact-text anchors in port/runner/apply_hooks.py and
#              port/recomp/apply_finder_patch.py.
#   IMGUI      Dear ImGui on the DOCKING branch, with imgui.cpp,
#              imgui_draw.cpp, imgui_widgets.cpp, imgui_tables.cpp and
#              backends/imgui_impl_sdl2*.cpp / imgui_impl_sdlrenderer2*.cpp.
#
# YOUR COPY OF THIS REPO must include the uncommitted Linux/texture source
# changes from the original working tree (the Linux branches in the three
# build scripts plus port/runner/src/lb_tex*.cpp, lb_model_textures.cpp, etc.).
# A plain clone of upstream origin/main will NOT build on Linux; the preflight
# below checks for that and stops with a clear message.
#
# USAGE:
#   export NDSRECOMP=/absolute/path/to/ndsrecomp
#   export IMGUI=/absolute/path/to/imgui
#   ./build-and-boot-linux.sh "/path/to/LEGO Battles (Europe).nds" [runner args...]
#
# OPTIONAL ENVIRONMENT:
#   LB_ROM=/path/to/rom.nds   ROM as an alternative to the first argument
#   LB_TOOLS=/parent/dir     parent containing ndsrecomp/ and imgui/
#   LB_JOBS=2                parallel build jobs (keep low: lifted shards are huge)
#   LB_GENERATED_DIR=/dir    use pre-lifted banks: skips extraction and lift
#   LB_SKIP_EXTRACT=1        reuse an existing out/eur
#   LB_SKIP_RECOMP=1         reuse an existing port/recomp/build-linux/nds_recompile
#   LB_SKIP_LIFT=1           reuse an existing non-empty port/generated
#   LB_BOOT=0                build only, do not launch
#   Extra arguments after the ROM are passed to nds_runner (e.g. --local-wireless on).
set -euo pipefail

die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }
say() { printf '\n== %s ==\n' "$*"; }

# ---------------------------------------------------------------- arguments
ROM="${1:-${LB_ROM:-}}"
[ -n "$ROM" ] || die "usage: $0 <European ROM .nds> [runner args...] (or set LB_ROM)"
if [ "$#" -gt 0 ]; then shift; fi
EXTRA=( "$@" )
[ -f "$ROM" ] || die "ROM not found: $ROM"
ROM="$(cd "$(dirname "$ROM")" && pwd)/$(basename "$ROM")"

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

# ---------------------------------------------------------------- preflight
for tool in python3 cmake make gcc g++ sha1sum; do
    command -v "$tool" >/dev/null 2>&1 || die "missing required tool: $tool (see dependency note at top)"
done

TOOLS="${LB_TOOLS:-$ROOT/../../../tools}"
NDSRECOMP="${NDSRECOMP:-$TOOLS/ndsrecomp}"
IMGUI="${IMGUI:-$TOOLS/imgui}"
export NDSRECOMP IMGUI
for d in "$NDSRECOMP/runner" "$NDSRECOMP/recompiler" "$NDSRECOMP/cmake" \
         "$NDSRECOMP/generated" "$IMGUI/backends"; do
    [ -d "$d" ] || die "missing $d -- set NDSRECOMP and IMGUI (see note at top)"
done
[ -f "$NDSRECOMP/generated/arm9_bios.c" ] || die \
    "missing BIOS banks in $NDSRECOMP/generated -- see port/BIOS-BANKS.md"

export LB_JOBS="${LB_JOBS:-2}"

EU_SHA=da60469bd143eb8f47ecf0d7951181b4783c91b4
USA_SHA=f25d090feb840e9b4b07546b6929d897e3fb3965
SHA="$(sha1sum "$ROM" | awk '{print tolower($1)}')"
case "$SHA" in
    "$EU_SHA")  say "European ROM verified ($SHA)" ;;
    "$USA_SHA") die "this is the USA ROM; the lift needs the European image ($EU_SHA)" ;;
    *)          die "unexpected ROM SHA-1 $SHA; expected $EU_SHA" ;;
esac

# ---------------------------------------------------------------- extract
if [ -z "${LB_GENERATED_DIR:-}" ] && \
   { [ "${LB_SKIP_EXTRACT:-0}" != 1 ] || [ ! -f out/eur/arm9/section_static_02000000.bin ]; }; then
    say "extracting ROM into out/eur"
    python3 tools/nds_extract.py "$ROM" out/eur
else
    say "skipping ROM extraction"
fi

# ---------------------------------------------------------------- recompiler
if [ -z "${LB_GENERATED_DIR:-}" ] && \
   { [ "${LB_SKIP_RECOMP:-0}" != 1 ] || [ ! -x port/recomp/build-linux/nds_recompile ]; }; then
    say "building the patched recompiler"
    bash port/recomp/build.sh
else
    say "using existing recompiler"
fi

# ---------------------------------------------------------------- lift
if [ -n "${LB_GENERATED_DIR:-}" ]; then
    [ -d "$LB_GENERATED_DIR" ] || die "LB_GENERATED_DIR does not exist: $LB_GENERATED_DIR"
    say "using pre-lifted banks from $LB_GENERATED_DIR"
elif [ "${LB_SKIP_LIFT:-0}" = 1 ] && [ -d port/generated ] && [ -n "$(ls -A port/generated)" ]; then
    say "reusing existing port/generated"
else
    say "auditing the lift"
    bash port/lift.sh audit
    say "emitting lifted game banks (this takes a while)"
    bash port/lift.sh emit
fi

# ---------------------------------------------------------------- runner
say "building the runner (LB_JOBS=$LB_JOBS)"
bash port/runner/build.sh
BIN="$ROOT/port/runner/build-linux/nds_runner"
[ -x "$BIN" ] || die "the build did not produce $BIN"

# ---------------------------------------------------------------- boot
if [ "${LB_BOOT:-1}" = 1 ]; then
    BUILD="$ROOT/port/runner/build-linux"
    mkdir -p "$BUILD/bios" "$BUILD/saves"
    say "booting -- F1 or Esc opens settings, close the window to quit"
    cd "$ROOT"
    if [ "${#EXTRA[@]}" -gt 0 ]; then
        exec "$BIN" "$BUILD/bios" 2000000000 \
            --rom "$ROM" --config "$ROOT/port/game.toml" \
            --interactive --boot direct \
            --save-path "$BUILD/saves/legobattles.sav" \
            --generated-firmware --network off --freebios "${EXTRA[@]}"
    else
        exec "$BIN" "$BUILD/bios" 2000000000 \
            --rom "$ROM" --config "$ROOT/port/game.toml" \
            --interactive --boot direct \
            --save-path "$BUILD/saves/legobattles.sav" \
            --generated-firmware --network off --freebios
    fi
else
    say "build complete: $BIN (LB_BOOT=0, not launching)"
fi
