#!/bin/sh
# Install the unofficial crew CLI on macOS or Linux.
# A second run upgrades the tool already on this machine.
set -eu

repo="git+https://github.com/emeffinsteve/crew-cli.git"
tool="crew-cli"

fail() {
  echo "error: $*" >&2
  exit 1
}

if ! command -v curl >/dev/null 2>&1; then
  fail "curl is required. Install curl, then run this again."
fi

if ! command -v uv >/dev/null 2>&1; then
  echo "Installing uv..."
  tmp=$(mktemp)
  curl -LsSf https://astral.sh/uv/install.sh -o "$tmp" || fail "Could not download the uv installer."
  sh "$tmp" || fail "The uv installer failed."
  rm -f "$tmp"
  PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
  export PATH
fi

command -v uv >/dev/null 2>&1 || fail "uv is not on PATH after install. Open a new terminal and run this again."

if uv tool list 2>/dev/null | grep -q "$tool"; then
  echo "Upgrading $tool..."
  uv tool upgrade "$tool" || uv tool install --force "$repo" || fail "Could not upgrade $tool."
else
  echo "Installing $tool..."
  uv tool install "$repo" || fail "Could not install $tool."
fi

uv tool update-shell || fail "Could not add crew to your shell config."

echo "If this terminal cannot find crew yet, open a new one."
echo "Run: crew --help"
