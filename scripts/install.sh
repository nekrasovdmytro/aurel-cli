#!/bin/sh
# Install aurel for this user — no sudo, nothing outside ~/.aurel/app and ~/.local/bin/aurel.
#
#   curl -fsSL https://raw.githubusercontent.com/nekrasovdmytro/aurel-cli/main/scripts/install.sh | sh
#
# What it does, step by step:
#   1. downloads SHA256SUMS and the wheel (aurel_cli-X.Y.Z-py3-none-any.whl) of a GitHub release
#   2. checks the wheel's SHA-256 against SHA256SUMS — a mismatch stops everything
#   3. makes a private Python venv in ~/.aurel/app with your python3 (3.9+) and installs the wheel into it (no other packages)
#   4. links ~/.local/bin/aurel → ~/.aurel/app/bin/aurel and runs `aurel --version`
# Running it again upgrades. Your settings, keys and conversations in ~/.aurel are never touched.
# Uninstall: rm -rf ~/.aurel/app ~/.local/bin/aurel
#
# Settings (environment): AUREL_VERSION=0.2.0 (default: the latest release) · AUREL_PYTHON=python3.12 · AUREL_HOME=~/.aurel
#                         AUREL_BIN_DIR=~/.local/bin · AUREL_RELEASE_URL=<a folder with SHA256SUMS + the wheel> (mirrors, tests)
set -eu

REPO="nekrasovdmytro/aurel-cli"
AUREL_DIR="${AUREL_HOME:-$HOME/.aurel}"
APP="$AUREL_DIR/app"
OLD="$AUREL_DIR/app.old"
BIN_DIR="${AUREL_BIN_DIR:-$HOME/.local/bin}"
PY="${AUREL_PYTHON:-python3}"

say() { printf '%s\n' "$*"; }
fail() { printf '✗ %s\n' "$*" >&2; exit 1; }

release_url() {
  if [ -n "${AUREL_RELEASE_URL:-}" ]; then printf '%s' "${AUREL_RELEASE_URL%/}"
  elif [ -n "${AUREL_VERSION:-}" ]; then printf 'https://github.com/%s/releases/download/v%s' "$REPO" "${AUREL_VERSION#v}"
  else printf 'https://github.com/%s/releases/latest/download' "$REPO"; fi
}

download() {  # download URL FILE (https only, unless AUREL_RELEASE_URL itself is http://)
  case "$1" in http://*) proto='=http,https' ;; *) proto='=https' ;; esac
  if command -v curl >/dev/null 2>&1; then curl -fsSL --proto "$proto" --proto-redir "$proto" -o "$2" "$1"
  elif command -v wget >/dev/null 2>&1; then wget -q -O "$2" "$1"
  else fail "needs curl or wget"; fi
}

sha256() {  # sha256 FILE → the hex digest
  if command -v sha256sum >/dev/null 2>&1; then sha256sum "$1" | cut -d' ' -f1
  elif command -v shasum >/dev/null 2>&1; then shasum -a 256 "$1" | cut -d' ' -f1
  else "$PY" -c 'import hashlib,sys; print(hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest())' "$1"; fi
}

# ── 0. a Python that is new enough ──
command -v "$PY" >/dev/null 2>&1 || fail "$PY not found — install Python 3.9 or newer (python.org, brew install python, apt install python3)"
"$PY" -c 'import sys; sys.exit(sys.version_info < (3, 9))' || fail "aurel needs Python 3.9+, $PY is $("$PY" -V 2>&1)"
"$PY" -c 'import venv, ensurepip' 2>/dev/null || fail "$PY can't make a venv — on Debian/Ubuntu: sudo apt install python3-venv"

TMP=$(mktemp -d "${TMPDIR:-/tmp}/aurel-install.XXXXXX")
trap 'rm -rf "$TMP"' EXIT INT TERM

# ── 1. download ──
URL=$(release_url)
say "Downloading aurel from $URL"
download "$URL/SHA256SUMS" "$TMP/SHA256SUMS" || fail "couldn't download $URL/SHA256SUMS"
# a line of SHA256SUMS is «<64 hex>  <file name>» (sha256sum / shasum -a 256 output); only a plain wheel name is accepted
WHEEL=$(awk '{f=$2; sub(/^\*/, "", f)} length($1) == 64 && $1 ~ /^[0-9a-f]+$/ && f ~ /^aurel_cli-[0-9][0-9A-Za-z.]*-py3-none-any\.whl$/ {print f; exit}' "$TMP/SHA256SUMS")
[ -n "$WHEEL" ] || fail "SHA256SUMS lists no aurel wheel"
WANT=$(awk -v w="$WHEEL" '{f=$2; sub(/^\*/, "", f)} f == w {print $1; exit}' "$TMP/SHA256SUMS")
download "$URL/$WHEEL" "$TMP/$WHEEL" || fail "couldn't download $URL/$WHEEL"

# ── 2. check the hash ──
GOT=$(sha256 "$TMP/$WHEEL")
[ "$GOT" = "$WANT" ] || fail "SHA-256 of $WHEEL doesn't match SHA256SUMS (got $GOT, want $WANT) — nothing was installed"
say "✓ SHA-256 checked: $WHEEL"

# ── 3. a fresh venv (the old one is kept until the new one works) ──
mkdir -p "$AUREL_DIR"
chmod 700 "$AUREL_DIR"
rm -rf "$OLD"
[ -d "$APP" ] && mv "$APP" "$OLD"
restore() { rm -rf "$APP"; [ -d "$OLD" ] && mv "$OLD" "$APP"; fail "$1"; }
"$PY" -m venv "$APP" || restore "couldn't make the venv in $APP"
"$APP/bin/python" -m pip install --quiet --no-index --no-deps --disable-pip-version-check "$TMP/$WHEEL" \
  || restore "pip couldn't install $WHEEL"
echo curl > "$APP/installed-by"           # `aurel update` / `aurel doctor` read this to say how to upgrade
"$APP/bin/aurel" --version >/dev/null 2>&1 || restore "the installed aurel doesn't start"
rm -rf "$OLD"

# ── 4. the command ──
mkdir -p "$BIN_DIR"
if [ -e "$BIN_DIR/aurel" ] && [ ! -L "$BIN_DIR/aurel" ]; then
  say "! $BIN_DIR/aurel exists and is not ours — left as it is. aurel is in $APP/bin/aurel"
else
  ln -sf "$APP/bin/aurel" "$BIN_DIR/aurel"
fi
say "✓ $("$APP/bin/aurel" --version) installed in $APP"
case ":$PATH:" in
  *":$BIN_DIR:"*) say "Start: aurel   (aurel doctor checks the setup · aurel --help lists everything)" ;;
  *) say "! $BIN_DIR is not on your PATH. Add it (e.g. to ~/.zshrc or ~/.bashrc):"
     say "    export PATH=\"$BIN_DIR:\$PATH\""
     say "  then: aurel" ;;
esac
