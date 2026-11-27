#!/usr/bin/env bash
# shrk installer for Linux Mint / Ubuntu / Debian.
# Installs the `shrk` command with pipx and adds a menu launcher with an icon.
set -euo pipefail

cd "$(dirname "$0")"
bold=$'\e[1m'; dim=$'\e[2m'; green=$'\e[32m'; yellow=$'\e[33m'; blue=$'\e[38;2;174;218;240m'; reset=$'\e[0m'
ok()   { echo "${green}●${reset} $*"; }
warn() { echo "${yellow}○${reset} $*"; }

echo "${blue}${bold}≋ shrk installer${reset}"

# --- Python + pipx --------------------------------------------------------
if ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then
  echo "Python 3.10+ is required."; exit 1
fi
ok "python $(python3 -V | cut -d' ' -f2)"

if ! command -v pipx >/dev/null || ! python3 -c 'import venv, ensurepip' 2>/dev/null; then
  warn "pipx / python3-venv missing"
  read -r -p "Install them now with: sudo apt install -y pipx python3-venv ? [Y/n] " ans
  if [[ "${ans:-Y}" =~ ^[Yy]$ ]]; then
    sudo apt update && sudo apt install -y pipx python3-venv
  else
    echo "Install them, then run ./install.sh again."; exit 1
  fi
fi
ok "pipx $(pipx --version)"

# --- install the app (replacing older claudegpt / mew installs) ----------
for old in claudegpt mew-cli; do pipx uninstall "$old" >/dev/null 2>&1 || true; done
rm -f "$HOME/.local/share/applications/claudegpt.desktop" "$HOME/.local/share/applications/mew.desktop" "$HOME/.local/share/icons/hicolor/256x256/apps/mew.png"
pipx install --force ${MEW_EDITABLE:+--editable} . >/dev/null
pipx ensurepath >/dev/null 2>&1 || true
ok "installed ${bold}shrk${reset}"

# --- menu launcher + icon ---------------------------------------------------
icon="$HOME/.local/share/icons/hicolor/256x256/apps/shrk.png"
"$HOME/.local/bin/shrk" --write-icon "$icon" >/dev/null
apps="$HOME/.local/share/applications"
mkdir -p "$apps"
cat > "$apps/shrk.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=shrk
Comment=Claude, ChatGPT, Gemini, OpenRouter and local models in one terminal
Exec=$HOME/.local/bin/shrk
Icon=$icon
Terminal=true
Categories=Development;Utility;
DESKTOP
update-desktop-database "$apps" >/dev/null 2>&1 || true
ok "added shrk (with its shark icon) to the applications menu"

# --- subscription engines -------------------------------------------------
echo
echo "${bold}Subscription engines${reset} ${dim}(the official CLIs; they run in the background, you never open them)${reset}"
have() { command -v "$1" >/dev/null || [ -x "$HOME/.local/bin/$1" ]; }

if have claude; then ok "Claude Code      → Claude Pro/Max  (sign in: /login claude)"
else warn "Claude Code      → curl -fsSL https://claude.ai/install.sh | bash"; fi

node_major=0
if command -v node >/dev/null; then node_major=$(node -p 'process.versions.node.split(".")[0]'); fi
if (( node_major < 20 )); then
  warn "Node 20+         → needed for the ChatGPT and Gemini engines. Mint's apt Node is too old; use nvm:"
  echo "                   curl -o- https://raw.githubusercontent.com/nvm-sh/nvm/v0.40.3/install.sh | bash"
  echo "                   then open a new terminal and run: nvm install --lts"
else
  ok "node $(node -v)"
fi
if have codex; then ok "Codex CLI        → ChatGPT Plus/Pro  (sign in: /login chatgpt)"
else warn "Codex CLI        → npm install -g @openai/codex"; fi
if have gemini; then ok "Gemini CLI       → Google account / AI Pro  (sign in: /login gemini)"
else warn "Gemini CLI       → npm install -g @google/gemini-cli"; fi
if have ollama; then ok "Ollama           → local models"
else echo "${dim}○ Ollama (optional) → curl -fsSL https://ollama.com/install.sh | sh${reset}"; fi

echo
echo "Run ${blue}${bold}shrk${reset} (open a new terminal first if the command isn't found)."
