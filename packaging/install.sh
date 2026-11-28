#!/usr/bin/env bash
# shrk installer for Linux.
#
#   curl -fsSL https://www.shrk.online/install.sh | bash
#
# - uses pipx when it's available (installs from GitHub),
# - otherwise downloads the standalone binary (no Python needed) into
#   ~/.local/share/shrk/bin and links it as ~/.local/bin/shrk,
# - adds shrk with its icon to the applications menu,
# - never uses sudo; safe to run again to update.
#
# Options (environment variables):
#   SHRK_INSTALL_METHOD=pipx|binary   force a method (default: pipx if present)
#   SHRK_VERSION=v0.1.0               binary: a specific release (default: latest)
#   SHRK_TARBALL_URL=...              binary: download from this URL instead
set -euo pipefail

REPO="w7llywonka/shrk"
ASSET="shrk-linux-x86_64.tar.gz"

main() {
  if [ -t 1 ]; then
    bold=$'\e[1m' dim=$'\e[2m' green=$'\e[32m' yellow=$'\e[33m' red=$'\e[31m' blue=$'\e[38;2;174;218;240m' reset=$'\e[0m'
  else
    bold="" dim="" green="" yellow="" red="" blue="" reset=""
  fi
  ok()   { echo "${green}●${reset} $*"; }
  warn() { echo "${yellow}○${reset} $*"; }
  die()  { echo "${red}✗${reset} $*" >&2; exit 1; }
  have() { command -v "$1" >/dev/null 2>&1; }

  echo "${blue}${bold}≋ shrk installer${reset}"

  [ "$(uname -s)" = "Linux" ] || die "This installer is for Linux. On Windows run: irm https://www.shrk.online/install.ps1 | iex"

  local bin_dir="$HOME/.local/bin"
  local app_dir="$HOME/.local/share/shrk/bin"
  local method="${SHRK_INSTALL_METHOD:-}"
  if [ -z "$method" ]; then
    if have pipx && have git; then method=pipx; else method=binary; fi
  fi
  case "$method" in pipx|binary) ;; *) die "SHRK_INSTALL_METHOD must be 'pipx' or 'binary'";; esac

  local shrk_bin=""
  if [ "$method" = pipx ]; then
    have pipx || die "pipx not found (install it with your package manager, e.g. sudo apt install pipx)"
    have git || die "git not found (pipx needs it to install from GitHub)"
    # a previous binary install would shadow / block the pipx link
    if [ -L "$bin_dir/shrk" ] && [ "$(readlink "$bin_dir/shrk")" = "$app_dir/shrk" ]; then
      rm -f "$bin_dir/shrk"
      rm -rf "$app_dir"
    fi
    echo "Installing with pipx from github.com/$REPO …"
    if pipx install --force "git+https://github.com/$REPO" >/dev/null; then
      pipx ensurepath >/dev/null 2>&1 || true
      shrk_bin="$(pipx environment --value PIPX_BIN_DIR 2>/dev/null || echo "$bin_dir")/shrk"
      ok "installed ${bold}shrk${reset} with pipx"
    elif [ -z "${SHRK_INSTALL_METHOD:-}" ]; then
      warn "pipx install failed (shrk needs Python 3.10+); using the standalone binary instead"
      method=binary
    else
      die "pipx install failed"
    fi
  fi

  if [ "$method" = binary ]; then
    local arch
    arch="$(uname -m)"
    [ "$arch" = x86_64 ] || die "No prebuilt binary for $arch yet. Install Python 3.10+ and pipx, then: pipx install git+https://github.com/$REPO"

    local url
    if [ -n "${SHRK_TARBALL_URL:-}" ]; then
      url="$SHRK_TARBALL_URL"
    elif [ -n "${SHRK_VERSION:-}" ]; then
      url="https://github.com/$REPO/releases/download/$SHRK_VERSION/$ASSET"
    else
      url="https://github.com/$REPO/releases/latest/download/$ASSET"
    fi

    local tmp
    tmp="$(mktemp -d)"
    # shellcheck disable=SC2064  # expand $tmp now
    trap "rm -rf '$tmp'" EXIT

    fetch() {  # fetch URL FILE
      if have curl; then curl -fsSL --retry 3 -o "$2" "$1"
      elif have wget; then wget -q -O "$2" "$1"
      else die "Need curl or wget to download shrk"; fi
    }

    echo "Downloading $url"
    fetch "$url" "$tmp/$ASSET" || die "Download failed: $url"

    if fetch "$url.sha256" "$tmp/$ASSET.sha256" 2>/dev/null; then
      if have sha256sum; then
        local want got
        want="$(cut -d' ' -f1 < "$tmp/$ASSET.sha256")"
        got="$(sha256sum "$tmp/$ASSET" | cut -d' ' -f1)"
        [ "$want" = "$got" ] || die "Checksum mismatch for $ASSET (expected $want, got $got)"
        ok "checksum verified"
      fi
    else
      warn "no checksum published for this download; skipping verification"
    fi

    mkdir -p "$tmp/x"
    tar -xzf "$tmp/$ASSET" -C "$tmp/x" --strip-components=1
    [ -f "$tmp/x/shrk" ] || die "The download doesn't contain the shrk binary"

    # replace a pipx install so there's only one shrk on PATH
    if have pipx && pipx list --short 2>/dev/null | grep -q '^shrk-cli '; then
      warn "removing the pipx install of shrk-cli (replaced by the standalone binary)"
      pipx uninstall shrk-cli >/dev/null 2>&1 || true
    fi

    mkdir -p "$app_dir" "$bin_dir"
    install -m 755 "$tmp/x/shrk" "$app_dir/shrk.new"
    mv -f "$app_dir/shrk.new" "$app_dir/shrk"
    for doc in README.md LICENSE; do
      if [ -f "$tmp/x/$doc" ]; then cp -f "$tmp/x/$doc" "$app_dir/$doc"; fi
    done
    if [ -e "$bin_dir/shrk" ] && [ ! -L "$bin_dir/shrk" ]; then
      die "$bin_dir/shrk exists and isn't a link; move it away and run the installer again"
    fi
    ln -sfn "$app_dir/shrk" "$bin_dir/shrk"
    shrk_bin="$bin_dir/shrk"
    ok "installed ${bold}shrk $("$shrk_bin" --version 2>/dev/null | cut -d' ' -f2)${reset} → $app_dir/shrk"
  fi

  # --- menu launcher + icon -------------------------------------------------
  local icon="$HOME/.local/share/icons/hicolor/256x256/apps/shrk.png"
  local apps="$HOME/.local/share/applications"
  if "$shrk_bin" --write-icon "$icon" >/dev/null 2>&1; then
    mkdir -p "$apps"
    cat > "$apps/shrk.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=shrk
Comment=Claude, ChatGPT, Gemini, OpenRouter and local models in one terminal
Exec=$shrk_bin
Icon=$icon
Terminal=true
Categories=Development;Utility;
DESKTOP
    update-desktop-database "$apps" >/dev/null 2>&1 || true
    ok "added shrk (with its shark icon) to the applications menu"
  else
    warn "couldn't write the menu icon; skipping the launcher"
  fi

  # --- subscription engines -----------------------------------------------
  echo
  echo "${bold}Subscription engines${reset} ${dim}(the official CLIs; shrk runs them in the background)${reset}"
  local_have() { have "$1" || [ -x "$HOME/.local/bin/$1" ]; }

  if local_have claude; then ok "Claude Code      → Claude Pro/Max  (sign in: /login claude)"
  else warn "Claude Code      → curl -fsSL https://claude.ai/install.sh | bash"; fi

  local node_major=0
  if have node; then node_major="$(node -p 'process.versions.node.split(".")[0]' 2>/dev/null || echo 0)"; fi
  if [ "${node_major:-0}" -lt 20 ] 2>/dev/null; then
    warn "Node 20+         → needed for the ChatGPT and Gemini engines (distro Node is often too old). With nvm:"
    echo "                   curl -o- https://raw.githubusercontent.com/nvm-sh/nvm/v0.40.3/install.sh | bash"
    echo "                   then open a new terminal and run: nvm install --lts"
  else
    ok "node $(node -v)"
  fi
  if local_have codex; then ok "Codex CLI        → ChatGPT Plus/Pro  (sign in: /login chatgpt)"
  else warn "Codex CLI        → npm install -g @openai/codex"; fi
  if local_have gemini; then ok "Gemini CLI       → Google account / AI Pro  (sign in: /login gemini)"
  else warn "Gemini CLI       → npm install -g @google/gemini-cli"; fi
  if local_have ollama; then ok "Ollama           → local models"
  else echo "${dim}○ Ollama (optional) → curl -fsSL https://ollama.com/install.sh | sh${reset}"; fi

  echo
  case ":$PATH:" in
    *":$bin_dir:"*) echo "Run ${blue}${bold}shrk${reset} to start." ;;
    *)
      echo "Run ${blue}${bold}shrk${reset} to start. ${dim}$bin_dir isn't on your PATH yet: open a new terminal"
      echo "(or log out and in), or add this to ~/.bashrc:  export PATH=\"\$HOME/.local/bin:\$PATH\"${reset}"
      ;;
  esac
}

main "$@"
