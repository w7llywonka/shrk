"""API key storage.

Keys go into the system keyring (GNOME Keyring / KWallet via Secret Service)
when the optional `keyring` package is installed and working. Otherwise they
live in ~/.config/shrk/secrets.toml with 0600 permissions. Environment
variables always win, so existing setups keep working.
"""

from __future__ import annotations

import os
from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover
    import tomli as tomllib  # type: ignore[no-redef]

import tomli_w

from .config import CONFIG_DIR

SERVICE = "shrk"
SECRETS_FILE = CONFIG_DIR / "secrets.toml"

ENV_VARS = {
    "anthropic": ["ANTHROPIC_API_KEY"],
    "openai": ["OPENAI_API_KEY"],
    "gemini": ["GEMINI_API_KEY", "GOOGLE_API_KEY"],
    "openrouter": ["OPENROUTER_API_KEY"],
}

KEY_NAMES = {
    "anthropic": "Anthropic (console.anthropic.com)",
    "openai": "OpenAI (platform.openai.com)",
    "gemini": "Google AI Studio (aistudio.google.com)",
    "openrouter": "OpenRouter (openrouter.ai/keys)",
}


def _keyring():
    try:
        import keyring  # type: ignore
        from keyring.backends import fail  # type: ignore

        if isinstance(keyring.get_keyring(), fail.Keyring):
            return None
        return keyring
    except Exception:
        return None


class SecretStore:
    def __init__(self, path: Path = SECRETS_FILE, use_keyring: bool = True) -> None:
        self.path = path
        self.kr = _keyring() if use_keyring else None

    @property
    def backend(self) -> str:
        if self.kr:
            return "system keyring"
        return f"{self.path} (your user profile)" if os.name == "nt" else f"{self.path} (chmod 600)"

    def _read_file(self) -> dict[str, str]:
        self._unreadable = False
        if not self.path.exists():
            return {}
        try:
            return dict(tomllib.loads(self.path.read_text(encoding="utf-8-sig")))  # tolerate a BOM
        except Exception:
            self._unreadable = True
            return {}

    def _write_file(self, data: dict[str, str]) -> None:
        if getattr(self, "_unreadable", False) and self.path.exists():
            # don't overwrite keys we couldn't read: keep the old file for recovery
            backup = self.path.with_suffix(".toml.broken")
            try:
                self.path.replace(backup)
            except OSError:
                pass
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(tomli_w.dumps(data))
        os.chmod(self.path, 0o600)

    def source(self, name: str) -> str | None:
        """Where a key comes from: 'env', 'keyring', 'file' or None."""
        for var in ENV_VARS.get(name, []):
            if os.environ.get(var):
                return "env"
        if self.kr:
            try:
                if self.kr.get_password(SERVICE, name):
                    return "keyring"
            except Exception:
                pass
        if self._read_file().get(name):
            return "file"
        return None

    def get(self, name: str) -> str | None:
        for var in ENV_VARS.get(name, []):
            if os.environ.get(var):
                return os.environ[var]
        if self.kr:
            try:
                value = self.kr.get_password(SERVICE, name)
                if value:
                    return value
            except Exception:
                pass
        return self._read_file().get(name) or None

    def set(self, name: str, value: str) -> None:
        value = value.strip()
        if not value:
            return self.delete(name)
        if self.kr:
            try:
                self.kr.set_password(SERVICE, name, value)
                return
            except Exception:
                pass
        data = self._read_file()
        data[name] = value
        self._write_file(data)

    def delete(self, name: str) -> None:
        if self.kr:
            try:
                self.kr.delete_password(SERVICE, name)
            except Exception:
                pass
        data = self._read_file()
        if name in data:
            del data[name]
            self._write_file(data)


def mask(value: str | None) -> str:
    if not value:
        return ""
    if len(value) <= 10:
        return "•" * len(value)
    return f"{value[:4]}{'•' * 8}{value[-4:]}"
