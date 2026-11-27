#!/usr/bin/env bash
# Build the release files and install them the three ways people will: the curl installer, pipx (when present), and the
# Homebrew formula (only with --brew: it installs into this machine's Homebrew — CI runs it on a clean macOS runner).
# Everything else happens in a temp folder with its own HOME. Run from the repo root: scripts/test-install.sh [--brew]
set -euo pipefail
PY="${PYTHON:-python3}"
WORK=$(mktemp -d "${TMPDIR:-/tmp}/aurel-test-install.XXXXXX")
PORT="${PORT:-8799}"
trap 'kill "${SERVER:-0}" "${BAD:-0}" 2>/dev/null || true; rm -rf "$WORK"' EXIT

echo "── build"
"$PY" -m build --outdir "$WORK/dist" . >/dev/null
rm -rf aurel_cli.egg-info
VERSION=$("$PY" -c 'import re; print(re.search(r"VERSION = \"(.+?)\"", open("aurel/cli.py").read()).group(1))')
WHEEL="$WORK/dist/aurel_cli-$VERSION-py3-none-any.whl"
SDIST="$WORK/dist/aurel_cli-$VERSION.tar.gz"
[ -f "$WHEEL" ] && [ -f "$SDIST" ] || { echo "✗ expected $WHEEL and $SDIST"; ls "$WORK/dist"; exit 1; }
if unzip -l "$WHEEL" | grep -E " (agent_harness|legacy|tests)/" >/dev/null; then echo "✗ repo-only folders are in the wheel"; exit 1; fi
(cd "$WORK/dist" && { command -v sha256sum >/dev/null && sha256sum ./*.whl ./*.tar.gz || shasum -a 256 ./*.whl ./*.tar.gz; } \
  | sed 's|  \./|  |' > SHA256SUMS)
cat "$WORK/dist/SHA256SUMS"

echo "── curl installer"
(cd "$WORK/dist" && exec "$PY" -m http.server "$PORT" --bind 127.0.0.1 >/dev/null 2>&1) &
SERVER=$!
sleep 1
H="$WORK/home"
mkdir -p "$H"
run() { env -i HOME="$H" PATH="$H/.local/bin:/usr/bin:/bin" AUREL_PYTHON="$PY_FOR_VENV" "$@"; }
PY_FOR_VENV=$(command -v "$PY")
run AUREL_RELEASE_URL="http://127.0.0.1:$PORT" sh scripts/install.sh
[ "$(run aurel --version)" = "aurel $VERSION" ] || { echo "✗ aurel --version"; exit 1; }
run aurel doctor --offline | grep "installed with curl"

echo "── a changed wheel is refused, the installed one stays"
mkdir -p "$WORK/bad"
cp "$WORK/dist/SHA256SUMS" "$WHEEL" "$WORK/bad/"
printf 'x' >> "$WORK/bad/$(basename "$WHEEL")"
(cd "$WORK/bad" && exec "$PY" -m http.server "$((PORT + 1))" --bind 127.0.0.1 >/dev/null 2>&1) &
BAD=$!
sleep 1
if run AUREL_RELEASE_URL="http://127.0.0.1:$((PORT + 1))" sh scripts/install.sh; then echo "✗ a bad hash was installed"; exit 1; fi
kill $BAD && wait $BAD 2>/dev/null || true
[ "$(run aurel --version)" = "aurel $VERSION" ] || { echo "✗ the old install broke"; exit 1; }

if command -v pipx >/dev/null; then
  echo "── pipx"
  PIPX_HOME="$WORK/pipx" PIPX_BIN_DIR="$WORK/pipx/bin" pipx install --python "$PY_FOR_VENV" "$WHEEL" >/dev/null
  [ "$("$WORK/pipx/bin/aurel" --version)" = "aurel $VERSION" ] || { echo "✗ pipx aurel --version"; exit 1; }
  PIPX_HOME="$WORK/pipx" HOME="$H" "$WORK/pipx/bin/aurel" doctor --offline | grep "installed with pipx"
fi

if [ "${1:-}" = "--brew" ]; then
  echo "── Homebrew (local tap aureltest/ci)"
  export HOMEBREW_NO_AUTO_UPDATE=1 HOMEBREW_NO_ANALYTICS=1 HOMEBREW_NO_INSTALL_CLEANUP=1
  brew tap-new --no-git aureltest/ci >/dev/null
  TAP="$(brew --repository)/Library/Taps/aureltest/homebrew-ci"
  scripts/brew-formula.sh "$SDIST" "file://$SDIST" > "$TAP/Formula/aurel.rb"
  brew install --formula aureltest/ci/aurel
  brew test aureltest/ci/aurel
  [ "$("$(brew --prefix)/bin/aurel" --version)" = "aurel $VERSION" ] || { echo "✗ brew aurel --version"; exit 1; }
  brew uninstall aureltest/ci/aurel && brew untap aureltest/ci
fi
echo "✓ install checks passed"
