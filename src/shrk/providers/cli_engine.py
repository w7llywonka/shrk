"""Run an official provider CLI headless and read its JSON-lines output.

Subscription providers (Claude Code, Codex, Gemini CLI) are driven through
this: the CLI owns the login and talks to its provider; we only render the
events it prints.
"""

from __future__ import annotations

import asyncio
import json
import os
import shlex
from pathlib import Path
from typing import Any, AsyncIterator

from .. import oscompat
from .base import KIND_SUBSCRIPTION, Provider, Status

STREAM_LIMIT = 64 * 1024 * 1024  # single JSON lines can be large (file reads)


def find_binary(name: str) -> str | None:
    """Locate a CLI, including the usual user-level install dirs that may not
    be on PATH when launched from a desktop shortcut. On Windows this also
    finds npm's .cmd shims and %APPDATA%\\npm, %USERPROFILE%\\.local\\bin etc."""
    home = Path.home()
    candidates = [
        home / ".local/bin",
        home / ".npm-global/bin",
        home / ".bun/bin",
        home / ".volta/bin",
        Path("/usr/local/bin"),
    ]
    nvm = home / ".nvm/versions/node"
    if not oscompat.is_windows() and nvm.is_dir():
        candidates += [p / "bin" for p in sorted(nvm.iterdir(), key=_node_version, reverse=True)]
    found = oscompat.find_binary(name, candidates)
    if found and not oscompat.is_windows():
        _ensure_on_path(Path(found).parent)
    return found


def _node_version(p: Path) -> tuple[int, ...]:
    """'v22.11.0' -> (22, 11, 0), so v22 sorts above v9 (a plain string sort doesn't)."""
    try:
        return tuple(int(x) for x in p.name.lstrip("v").split("."))
    except ValueError:
        return (0,)


def _ensure_on_path(folder: Path) -> None:
    """npm-installed CLIs start with `#!/usr/bin/env node`. When shrk is opened
    from the applications menu, nvm's node folder isn't on PATH (nvm sets it up
    in .bashrc), so the CLI would fail with "env: 'node': No such file". Adding
    the folder we found it in to PATH fixes that for every child process."""
    path = os.environ.get("PATH", "")
    if str(folder) not in path.split(os.pathsep):
        os.environ["PATH"] = path + os.pathsep + str(folder) if path else str(folder)


async def run_capture(argv: list[str], timeout: float = 15, cwd: str | None = None) -> tuple[int, str, str]:
    try:
        proc = await asyncio.create_subprocess_exec(
            *oscompat.resolve_command(argv),
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=cwd,
        )
    except OSError as exc:
        return 127, "", str(exc)
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        return 124, "", "timed out"
    return proc.returncode or 0, out.decode(errors="replace"), err.decode(errors="replace")


class JsonLineProcess:
    """Spawn a process, feed stdin, yield parsed JSON objects from stdout.
    Non-JSON lines are yielded as {"_raw": line}. The process is killed if
    the consumer is cancelled (Esc in the UI)."""

    def __init__(self, argv: list[str], cwd: str, stdin_text: str | None = None, env: dict | None = None):
        self.argv = argv
        self.cwd = cwd
        self.stdin_text = stdin_text
        self.env = env
        self.returncode: int | None = None
        self.stderr = ""

    async def __aiter__(self) -> AsyncIterator[dict[str, Any]]:
        proc = await asyncio.create_subprocess_exec(
            *oscompat.resolve_command(self.argv),
            cwd=self.cwd,
            stdin=asyncio.subprocess.PIPE if self.stdin_text is not None else asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env={**os.environ, **(self.env or {})},
            limit=STREAM_LIMIT,
            **oscompat.new_group_kwargs(),
        )
        err_chunks: list[bytes] = []

        async def drain_stderr() -> None:
            assert proc.stderr
            while chunk := await proc.stderr.read(65536):
                err_chunks.append(chunk)

        err_task = asyncio.create_task(drain_stderr())
        try:
            if self.stdin_text is not None and proc.stdin:
                try:
                    proc.stdin.write(self.stdin_text.encode())
                    await proc.stdin.drain()
                    proc.stdin.close()
                except (BrokenPipeError, ConnectionResetError):
                    pass  # the CLI exited early; its stderr (read below) says why
            assert proc.stdout
            while True:
                line = await proc.stdout.readline()
                if not line:
                    break
                text = line.decode(errors="replace").strip()
                if not text:
                    continue
                try:
                    obj = json.loads(text)
                except json.JSONDecodeError:
                    yield {"_raw": text}
                    continue
                if isinstance(obj, dict):
                    yield obj
            self.returncode = await proc.wait()
            await err_task
        finally:
            if proc.returncode is None:
                await oscompat.terminate_tree(proc)
                try:
                    await asyncio.wait_for(proc.wait(), 3)
                except asyncio.TimeoutError:
                    proc.kill()
            err_task.cancel()
            self.stderr = b"".join(err_chunks).decode(errors="replace")


class CliProvider(Provider):
    """Base for subscription engines."""

    kind = KIND_SUBSCRIPTION
    section = ""  # key under [subscriptions]
    default_binary = ""  # executable name when the setting is empty (chatgpt -> codex)
    install_hint = ""
    login_argv: list[str] = []

    def cfg(self, name: str, default: Any = None) -> Any:
        return self.config.get(f"subscriptions.{self.section}.{name}", default)

    @property
    def enabled(self) -> bool:
        return bool(self.cfg("enabled", True))

    @property
    def binary(self) -> str | None:
        return find_binary(self.cfg("binary") or self.default_binary or self.section)

    def extra_args(self) -> list[str]:
        raw = self.cfg("extra_args", "") or ""
        if oscompat.is_windows():  # POSIX rules would eat the backslashes in C:\paths
            return [tok[1:-1] if len(tok) > 1 and tok[0] == tok[-1] == '"' else tok for tok in shlex.split(raw, posix=False)]
        return shlex.split(raw)

    def login_command(self) -> list[str] | None:
        b = self.binary
        return [b, *self.login_argv] if b else None

    def logout_command(self) -> list[str] | None:
        return None

    async def status(self) -> Status:  # pragma: no cover - overridden
        if not self.binary:
            return Status(False, "not installed", self.install_hint)
        return Status(True, "installed")
