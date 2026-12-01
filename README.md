# ≋ shrk

One terminal app for **Claude, ChatGPT, Gemini, OpenRouter and local models**. Instead of keeping a separate desktop app open for each, you pick the model you want with `/model` and switch mid-conversation; the conversation carries over.

```
  ████████    ████    ████  ██████████    ████    ████
████    ████  ████    ████  ████    ████  ████  ████
████          ████    ████  ████    ████  ████████
  ████████    ████████████  ██████████    ██████
        ████  ████    ████  ████  ████    ████████
████    ████  ████    ████  ████    ████  ████  ████
  ████████    ████    ████  ████    ████  ████    ████
```

## How subscriptions work

Your **Claude Pro/Max, ChatGPT Plus/Pro and Google** plans are used through each company's official CLI. shrk runs it in the background and shows everything in one UI. You never open those CLIs yourself, and nothing is billed per token.

| Provider | Engine | Sign in |
|---|---|---|
| Claude (Pro / Max) | Claude Code (`claude`) | `/login claude` |
| ChatGPT (Plus / Pro / Team) | Codex CLI (`codex`) | `/login chatgpt` |
| Gemini (Google account / AI Pro) | Gemini CLI (`gemini`) | `/login gemini` |

Using the official CLIs is the supported way to use these plans outside their own apps. Copying login tokens into a third-party client breaks the providers' terms and can get the account blocked.

You can also use:
- **API keys:** Anthropic, OpenAI, Gemini (AI Studio) and OpenRouter. Run `/key <provider>` or use `/settings` → API keys.
- **Local models:** any OpenAI-compatible server, such as Ollama, LM Studio, llama.cpp or vLLM. Run `/import model.gguf` to load a GGUF file into Ollama, or `/import http://host:port/v1` to add a server.

## Install

shrk runs on **Linux** and **Windows 10/11** (64-bit). Downloads and docs: **https://shrk.online**

### Linux

```bash
curl -fsSL https://www.shrk.online/install.sh | bash
```

Uses `pipx` if you have it, otherwise installs the standalone binary (no Python needed) into `~/.local/share/shrk/bin` and links `~/.local/bin/shrk`. It adds **shrk** to the applications menu with its pixel-shark icon and tells you which engines are still missing. It never uses sudo; run it again to update.

### Windows

In PowerShell (no admin rights needed):

```powershell
irm https://www.shrk.online/install.ps1 | iex
```

From Command Prompt instead: `powershell -c "irm https://www.shrk.online/install.ps1 | iex"`.

Installs `shrk.exe` into `%LOCALAPPDATA%\Programs\shrk`, adds it to your user PATH and adds a Start Menu shortcut (opens in Windows Terminal if you have it). Run it again, or type `/update` in shrk, to update. Settings and API keys live in `%APPDATA%\shrk`, conversations in `%LOCALAPPDATA%\shrk`; the standalone build stores API keys in Windows Credential Manager.

### Standalone downloads

From the [latest release](https://github.com/w7llywonka/shrk/releases/latest), each with a `.sha256` checksum:

| | |
|---|---|
| Linux x86_64 (glibc 2.35+: Ubuntu 22.04+, Mint 21+, Debian 12+) | [`shrk-linux-x86_64.tar.gz`](https://github.com/w7llywonka/shrk/releases/latest/download/shrk-linux-x86_64.tar.gz) |
| Windows x64 | [`shrk-windows-x86_64.zip`](https://github.com/w7llywonka/shrk/releases/latest/download/shrk-windows-x86_64.zip) |

Unpack it and run `shrk` / `shrk.exe` from a terminal, or put it somewhere on your PATH.

### With pipx (Python 3.10+, any OS)

```bash
pipx install git+https://github.com/w7llywonka/shrk
pipx inject shrk-cli keyring   # optional: keep API keys in the system keyring
```

From a checkout on Linux Mint / Ubuntu, `./install.sh` does the same plus the menu launcher (it installs `pipx` and `python3-venv` with sudo if they're missing, after asking, and replaces older `claudegpt` / `mew` installs, moving their settings, keys and history over).

### The engines

The subscription engines are the official CLIs; install the ones you want.

```bash
# Linux
curl -fsSL https://claude.ai/install.sh | bash          # Claude Code
# Node 20+ for ChatGPT + Gemini (distro Node is often too old), e.g. with nvm:
curl -o- https://raw.githubusercontent.com/nvm-sh/nvm/v0.40.3/install.sh | bash
nvm install --lts
npm install -g @openai/codex @google/gemini-cli
curl -fsSL https://ollama.com/install.sh | sh             # optional: local models
```

```powershell
# Windows (PowerShell)
irm https://claude.ai/install.ps1 | iex                  # Claude Code (needs Git for Windows)
winget install OpenJS.NodeJS.LTS                         # Node 20+, then open a new terminal
npm install -g @openai/codex @google/gemini-cli
# optional, local models: https://ollama.com/download/windows
```

Then run `shrk`. You can also pass a working directory and model, e.g. `shrk ~/project -m chatgpt:default`. To check every provider without opening the UI, run `shrk --doctor`.

## Commands

| | |
|---|---|
| `/model [ref]` | Model picker across every provider (or `ctrl+k`) |
| `/settings [tab]` | Edit everything (or `ctrl+s`): general, appearance, subscriptions, API keys, local models, agent permissions, shortcuts, raw TOML |
| `/login`, `/logout` | Sign a subscription (or GitHub) in or out |
| `/repo [owner/name \| url \| off]` | Connect a GitHub repo to this chat (clones it if needed) |
| `/key <provider>` | Add an API key |
| `/import <file.gguf \| url>` | Add a local model |
| `/goal <what you want>` | Hand the model a goal: it states how it will know it's done, plans, works through it with its tools and verifies the result, rather than treating it as a one-off question |
| `/new`, `/history` | New chat (`ctrl+n`), resume a saved one (`ctrl+r`) |
| `/theme [name]` | `shrk` (ocean, default), `shrk-light`, `shrk-reef`, tokyo-night, catppuccin, nord, gruvbox, dracula…; turn the waves and bubbles off in `/settings` → Appearance → Animations |
| `/update` | Check for and install a newer release. Also available in Settings → General → Check for updates now, or with `shrk --update`. |
| `/image <file \| clear>` | Attach an image to your next message. `alt+v` pastes one from the clipboard (needs `wl-clipboard` or `xclip` on Linux). Only offered for models that can read images. |
| `/usage` | Subscription quotas where reported, recorded chat tokens, and available API balances |
| `/effort [level]` | Show or change reasoning effort for the active Claude or ChatGPT subscription |
| `/speed [mode]` | Show or change ChatGPT speed. Standard, Fast, and Ultrafast depend on model and plan. Use `default` to inherit Codex settings. |
| `/cd <dir>`, `/clear`, `/doctor`, `/help`, `/exit` | |

- Press `esc` to stop a reply.
- `ctrl+p` opens the command palette.
- `ctrl+q` quits.
- `alt+v` attaches the image on your clipboard to your next message.
- Models can search the web. Claude and ChatGPT use their built-in search, and API and local models get `web_search` and `web_fetch` tools. Turn it off in `/settings` → General → Web search.
- On terminals at least 120 columns wide, the left panel graphs your total token use per day and the right panel shows quota meters and this chat's tokens. Hide them in `/settings` → Appearance → Usage sidebars.

Model refs take the form `provider:model`. For example: `claude:opus`, `chatgpt:default`, `gemini:gemini-2.5-pro`, `openrouter:deepseek/deepseek-chat`, `local-ollama:llama3.2:latest`.

## Agents and permissions

Every model can work on files in the current directory, but permissions are controlled differently depending on the model type:

- **Subscription engines** use their own tools, and you set how much they're allowed to do in `/settings` → Subscriptions:
  - Claude: permission mode
  - Codex: sandbox
  - Gemini: approval mode
- **API and local models** get shrk's own tools: read, list, search, write, edit and bash. When one of them wants to use a tool, shrk asks you first (allow / always / deny). You can change that in `/settings` → Agent.

## Files

- Config: `~/.config/shrk/config.toml`
- API keys: system keyring if `keyring` is installed (`pipx inject shrk-cli keyring`), otherwise `~/.config/shrk/secrets.toml` (mode 600)
- Conversations: `~/.local/share/shrk/sessions/`

## Development

```bash
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'
.venv/bin/pytest
.venv/bin/shrk
```
