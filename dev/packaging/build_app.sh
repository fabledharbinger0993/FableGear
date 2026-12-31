#!/bin/bash
# Builds the self-contained FableGear.app (Python and all packages inside the bundle) with
# PyInstaller. Unlike build_release.sh, this packages the working tree, not committed HEAD.
#
# Usage:  bash dev/packaging/build_app.sh        -> dist/FableGear.app
#
# The app carries its own ffmpeg, ffprobe and fpcalc. They are built by build_tools.sh into
# build/tools/ the first time, and again whenever that script changes.
# Needs:  pip install -r fablegear/requirements.txt -r dev/requirements-build.txt
#         in the Python named by $PYTHON (default: python3).

set -euo pipefail

REPO="$(cd "$(dirname "$0")/../.." && pwd)"
PYTHON="${PYTHON:-python3}"

# Same rule as build_release.sh: only vX.Y.Z tags are versions.
TAG="$(git -C "$REPO" tag --merged HEAD --sort=-v:refname 2>/dev/null \
  | grep -E '^v[0-9]+\.[0-9]+\.[0-9]+$' | head -n 1 || true)"
TAG="${TAG:-v0.0.0}"
COMMIT="$(git -C "$REPO" rev-parse --short HEAD 2>/dev/null || echo unknown)"

TOOLS="$REPO/build/tools"
TOOLS_STAMP="$(cksum < "$REPO/dev/packaging/build_tools.sh")"
if [ "$(cat "$TOOLS/.stamp" 2>/dev/null)" != "$TOOLS_STAMP" ]; then
  bash "$REPO/dev/packaging/build_tools.sh" "$TOOLS"
  echo "$TOOLS_STAMP" > "$TOOLS/.stamp"
fi

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
echo "${TAG}+g${COMMIT}" > "$WORK/VERSION"

echo "Building FableGear.app  version $TAG  (commit $COMMIT)"
FABLEGEAR_BUILD_VERSION="${TAG#v}" FABLEGEAR_VERSION_FILE="$WORK/VERSION" \
FABLEGEAR_TOOLS_DIR="$TOOLS" \
  "$PYTHON" -m PyInstaller --noconfirm --clean \
    --distpath "$WORK/dist" --workpath "$WORK/build" \
    "$REPO/dev/packaging/FableGear.spec"

# Replace dist/FableGear.app only once the build has succeeded.
mkdir -p "$REPO/dist"
rm -rf "$REPO/dist/FableGear.app"
mv "$WORK/dist/FableGear.app" "$REPO/dist/FableGear.app"

echo "Done: $REPO/dist/FableGear.app ($(du -sm "$REPO/dist/FableGear.app" | cut -f1) MB)"
