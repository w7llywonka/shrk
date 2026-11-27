#!/usr/bin/env bash
# Build the Linux release artifacts into dist/:
#   shrk-linux-<arch>.tar.gz          standalone binary (no Python needed) + README + LICENSE
#   shrk_cli-<version>-py3-none-any.whl and shrk_cli-<version>.tar.gz   (pip / pipx)
#
# Usage: packaging/build.sh            (creates build/venv with the build tools)
#   PYTHON=python3.12 packaging/build.sh
#   SHRK_SKIP_PYPKG=1 packaging/build.sh    # binary only
#
# Build on the oldest distro you want to support: the binary needs a glibc at
# least as new as the build machine's (the release workflow uses Ubuntu 22.04).
set -euo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
cd "$ROOT"

PYTHON=${PYTHON:-python3}
VENV=${SHRK_BUILD_VENV:-build/venv}
ARCH=$(uname -m)
NAME="shrk-linux-${ARCH}"

say() { printf '\033[1m==> %s\033[0m\n' "$*"; }

if [ ! -x "$VENV/bin/python" ]; then
  say "creating build venv in $VENV"
  "$PYTHON" -m venv "$VENV"
fi
VPY="$VENV/bin/python"
"$VPY" -m pip install --quiet --upgrade pip
"$VPY" -m pip install --quiet . pyinstaller build

say "building standalone binary with PyInstaller"
rm -rf build/pyinstaller
"$VPY" -m PyInstaller --noconfirm --clean \
  --distpath build/pyinstaller/dist --workpath build/pyinstaller/work \
  packaging/shrk.spec

BIN=build/pyinstaller/dist/shrk
"$BIN" --version
"$BIN" --write-icon build/pyinstaller/icon-check.png >/dev/null

say "packaging $NAME.tar.gz"
mkdir -p dist
STAGE="build/stage/$NAME"
rm -rf "build/stage"
mkdir -p "$STAGE"
cp "$BIN" "$STAGE/shrk"
cp README.md LICENSE "$STAGE/"
chmod 755 "$STAGE/shrk"
tar -C build/stage -czf "dist/$NAME.tar.gz" "$NAME"
(cd dist && sha256sum "$NAME.tar.gz" > "$NAME.tar.gz.sha256")

if [ -z "${SHRK_SKIP_PYPKG:-}" ]; then
  say "building wheel + sdist"
  rm -rf build/lib build/bdist.*  # stale setuptools output would end up in the wheel
  "$VPY" -m build --outdir dist .
fi

say "done"
ls -l dist/
