"""Configuration stored at ~/.config/shrk/config.toml (%APPDATA%\\shrk on Windows).

The config is a plain nested dict merged over DEFAULTS, accessed with dotted
paths ("appearance.theme"). Everything in it is editable from /settings.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

try:  # Python 3.11+
    import tomllib
except ModuleNotFoundError:  # pragma: no cover
    import tomli as tomllib  # type: ignore[no-redef]

import tomli_w

from .oscompat import app_dirs

# Linux: ~/.config/shrk + ~/.local/share/shrk (XDG); Windows: %APPDATA%\shrk + %LOCALAPPDATA%\shrk
CONFIG_DIR, DATA_DIR = app_dirs()
CONFIG_FILE = CONFIG_DIR / "config.toml"


def migrate_old_dirs() -> None:
    """Carry settings, keys and history over from the app's old name."""
    for new in (CONFIG_DIR, DATA_DIR):
        for old_name in ("mew", "claudegpt"):
            old = new.parent / old_name
            if old.is_dir() and not new.exists():
                try:
                    old.rename(new)
                except OSError:
                    pass


DEFAULTS: dict[str, Any] = {
    "general": {
        "default_model": "claude:sonnet",
        "save_history": True,
        "system_prompt": "",
        "max_tool_rounds": 25,
        "carry_context_on_switch": True,
        "check_updates": True,
        "web_search": True,
    },
    "appearance": {
        "theme": "shrk",
        "logo": "shark",  # shark | kitten | none
        "compact": False,
        "show_timestamps": False,
        "show_thinking": True,
        "show_tool_output": True,
        "banner": True,
        "animations": True,
        "sidebars": True,  # token graph (left) and usage meters (right) on wide terminals
    },
    "github": {
        # where /repo clones repos that aren't already checked out
        "repos_dir": "~/shrk-repos",
    },
    "agent": {
        # ask | auto-edit | full-auto | read-only
        "permission_mode": "ask",
    },
    "subscriptions": {
        "claude": {
            "enabled": True,
            "binary": "claude",
            # acceptEdits | auto | manual | dontAsk | plan | bypassPermissions
            "permission_mode": "acceptEdits",
            # exact ids; short aliases (opus, sonnet…) also work and are resolved on use
            "models": ["claude-fable-5-2", "claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"],
            "extra_args": "",
        },
        "chatgpt": {
            "enabled": True,
            "binary": "codex",
            # read-only | workspace-write | danger-full-access
            "sandbox": "workspace-write",
            "models": ["default"],  # the real list comes from Codex; add extra ids here
            "reasoning_effort": "default",
            "extra_args": "",
        },
        "gemini": {
            "enabled": True,
            "binary": "gemini",
            # default | auto_edit | yolo
            "approval_mode": "auto_edit",
            "models": ["default", "gemini-2.5-pro", "gemini-2.5-flash"],
            "extra_args": "",
        },
    },
    "api": {
        "anthropic": {"enabled": True, "base_url": "https://api.anthropic.com", "max_tokens": 8192},
        "openai": {"enabled": True, "base_url": "https://api.openai.com/v1"},
        "gemini": {
            "enabled": True,
            "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        },
        "openrouter": {
            "enabled": True,
            "base_url": "https://openrouter.ai/api/v1",
            "favorites": [],
        },
    },
    "local": {
        "autodetect": True,
        "endpoints": [
            {"name": "ollama", "url": "http://localhost:11434/v1", "tools": True},
            {"name": "lmstudio", "url": "http://localhost:1234/v1", "tools": True},
        ],
    },
    "keybindings": {
        "model_picker": "ctrl+k",
        "settings": "ctrl+s",
        "new_chat": "ctrl+n",
        "history": "ctrl+r",
        "paste_image": "alt+v",
        "cancel": "escape",
    },
}


def deep_merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = deep_merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def diff_from(base: dict, data: dict) -> dict:
    """Only the values in `data` that differ from `base`. Saving just these
    means defaults changed in an update still reach settings you never set."""
    out: dict[str, Any] = {}
    for key, value in data.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            sub = diff_from(base[key], value)
            if sub:
                out[key] = sub
        elif key not in base or base[key] != value:
            out[key] = copy.deepcopy(value)
    return out


class Config:
    def __init__(self, data: dict | None = None, path: Path = CONFIG_FILE) -> None:
        self.path = path
        self.data: dict[str, Any] = deep_merge(DEFAULTS, data or {})

    # -- persistence -----------------------------------------------------
    @classmethod
    def load(cls, path: Path = CONFIG_FILE) -> "Config":
        data: dict[str, Any] = {}
        error = ""
        if path.exists():
            try:
                # utf-8-sig: Notepad / PowerShell 5.1 may save the file with a BOM
                data = tomllib.loads(path.read_text(encoding="utf-8-sig"))
            except (tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
                backup = path.with_suffix(".toml.broken")
                try:
                    path.replace(backup)
                    error = f"Your config file had an error ({exc}), so shrk started with defaults. The old file is at {backup}"
                except OSError:
                    error = f"Your config file had an error ({exc}); using defaults for now."
            except OSError as exc:
                error = f"Couldn't read {path} ({exc}); using defaults for now."
        cfg = cls(data, path)
        cfg.load_error = error
        return cfg

    load_error: str = ""

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(tomli_w.dumps(diff_from(DEFAULTS, self.data)), encoding="utf-8")
        tmp.replace(self.path)

    def to_toml(self) -> str:
        return tomli_w.dumps(self.data)

    def replace_from_toml(self, text: str) -> None:
        """Validate and replace the whole config (raises TOMLDecodeError)."""
        parsed = tomllib.loads(text)
        self.data = deep_merge(DEFAULTS, parsed)

    # -- access ----------------------------------------------------------
    def get(self, dotted: str, default: Any = None) -> Any:
        node: Any = self.data
        for part in dotted.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    def set(self, dotted: str, value: Any) -> None:
        parts = dotted.split(".")
        node = self.data
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        node[parts[-1]] = value

    def __getitem__(self, dotted: str) -> Any:
        return self.get(dotted)
