"""Small platform helpers so shrk runs on Linux and Windows.

Everything POSIX-only (process groups, signals, XDG paths) or Windows-only
(PATHEXT lookup, npm .cmd shims, PowerShell) lives here. The functions check
`sys.platform` at call time so tests can monkeypatch it.
"""

from __future__ import annotations

import asyncio
import base64
import os
import re
import shutil
import signal
import subprocess
import sys
from pathlib import Path, PureWindowsPath
from typing import Any


def is_windows() -> bool:
    return sys.platform == "win32"


# -- config / data directories ----------------------------------------------
def app_dirs(env: dict[str, str] | None = None, home: Path | None = None) -> tuple[Path, Path]:
    """(config_dir, data_dir) for shrk.

    Linux/macOS: $XDG_CONFIG_HOME/shrk and $XDG_DATA_HOME/shrk
    (defaults ~/.config/shrk and ~/.local/share/shrk).
    Windows: %APPDATA%\\shrk (roaming settings, keys) and
    %LOCALAPPDATA%\\shrk (history, caches).
    """
    env = os.environ if env is None else env
    home = Path.home() if home is None else home
    if is_windows():
        roaming = env.get("APPDATA") or str(home / "AppData" / "Roaming")
        local = env.get("LOCALAPPDATA") or str(home / "AppData" / "Local")
        return Path(roaming) / "shrk", Path(local) / "shrk"
    config = env.get("XDG_CONFIG_HOME") or str(home / ".config")
    data = env.get("XDG_DATA_HOME") or str(home / ".local" / "share")
    return Path(config) / "shrk", Path(data) / "shrk"


# -- finding CLIs -----------------------------------------------------------
WINDOWS_EXTS = (".com", ".exe", ".bat", ".cmd")


def pathext() -> list[str]:
    raw = os.environ.get("PATHEXT") or ";".join(WINDOWS_EXTS)
    exts = [e.lower() for e in raw.split(";") if e.strip()]
    # never pick PowerShell / JS / extension-less shims that CreateProcess can't run
    return [e for e in exts if e in WINDOWS_EXTS] or list(WINDOWS_EXTS)


def windows_user_dirs(env: dict[str, str] | None = None, home: Path | None = None) -> list[Path]:
    """Where Windows installers put user-level CLIs, in case PATH is stale."""
    env = os.environ if env is None else env
    home = Path(env.get("USERPROFILE") or (Path.home() if home is None else home))
    appdata = Path(env.get("APPDATA") or home / "AppData" / "Roaming")
    local = Path(env.get("LOCALAPPDATA") or home / "AppData" / "Local")
    program_files = Path(env.get("ProgramFiles") or r"C:\Program Files")
    dirs = [
        home / ".local" / "bin",  # Claude Code native installer (claude.exe)
        appdata / "npm",  # npm install -g (codex.cmd, gemini.cmd)
        local / "pnpm",
        home / ".bun" / "bin",
        local / "Volta" / "bin",
        home / "scoop" / "shims",
        local / "Programs" / "Ollama",
        program_files / "nodejs",
    ]
    if env.get("NVM_SYMLINK"):
        dirs.append(Path(env["NVM_SYMLINK"]))
    return dirs


def windows_find(name: str, dirs: list[Path], exts: list[str] | None = None) -> str | None:
    """Find `name` in `dirs`, trying PATHEXT extensions (codex -> codex.cmd).
    Unlike some shutil.which versions this never returns the extension-less
    sh script npm writes next to the .cmd shim."""
    exts = pathext() if exts is None else exts
    has_ext = Path(name).suffix.lower() in exts
    for d in dirs:
        for candidate in ([name] if has_ext else [name + e for e in exts]):
            p = Path(d) / candidate
            if p.is_file():
                return str(p)
    return None


def find_binary(name: str, unix_dirs: list[Path]) -> str | None:
    """Locate a CLI by name (or check a given path)."""
    if os.sep in name or (os.altsep and os.altsep in name) or "/" in name:
        p = Path(name).expanduser()
        if is_windows():
            if p.is_file():
                return str(p)
            return windows_find(p.name, [p.parent])
        return str(p) if p.is_file() and os.access(p, os.X_OK) else None
    if is_windows():
        path_dirs = [Path(d) for d in os.environ.get("PATH", "").split(os.pathsep) if d.strip()]
        return windows_find(name, path_dirs + windows_user_dirs())
    found = shutil.which(name)
    if found:
        return found
    for d in unix_dirs:
        p = d / name
        if p.exists() and os.access(p, os.X_OK):
            return str(p)
    return None


# -- npm .cmd shims -----------------------------------------------------------
# cmd-shim (npm, pnpm) ends its .cmd files with a line like
#   ... "%_prog%"  "%dp0%\node_modules\@openai\codex\bin\codex.js" %*
_SHIM_TARGET = re.compile(r'"%~?dp0%?\\?([^"%]+)"\s+%\*')


def is_batch(path: str) -> bool:
    return Path(path).suffix.lower() in (".cmd", ".bat")


def parse_cmd_shim(shim: Path) -> tuple[Path, bool] | None:
    """(target, run_with_node) for an npm/pnpm .cmd shim, or None."""
    try:
        text = shim.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    for line in reversed(text.splitlines()):
        m = _SHIM_TARGET.search(line)
        if m:
            target = shim.parent.joinpath(*PureWindowsPath(m.group(1)).parts)
            with_node = "%_prog%" in line or re.search(r'(?i)"?node(\.exe)?"?\s+"%~?dp0', line) is not None
            return target, with_node
    return None


def _node_for(shim: Path) -> str | None:
    local = shim.parent / "node.exe"
    if local.is_file():
        return str(local)
    return find_binary("node", [])


# Characters cmd.exe interprets even inside quotes, so arbitrary text can't be
# passed safely through a .cmd file (see CVE-2024-24576, "BatBadBut").
_CMD_UNSAFE = re.compile(r'["%!^&|<>\r\n]')


def resolve_command(argv: list[str]) -> list[str]:
    """On Windows, turn `x.cmd args` (an npm shim) into `node x.js args`.

    CreateProcess can only run a .cmd through cmd.exe, which re-parses the
    arguments: prompts containing & | % " or newlines would break or run as
    commands. Running node on the shim's target script avoids cmd.exe. If a
    batch file can't be resolved, only plain arguments are allowed through."""
    if not is_windows() or not argv or not is_batch(argv[0]):
        return argv
    shim = Path(argv[0])
    parsed = parse_cmd_shim(shim)
    if parsed:
        target, with_node = parsed
        if target.is_file():
            if not with_node or target.suffix.lower() == ".exe":
                return [str(target), *argv[1:]]
            node = _node_for(shim)
            if node:
                return [node, str(target), *argv[1:]]
    bad = [a for a in argv[1:] if _CMD_UNSAFE.search(a)]
    if bad:
        raise OSError(
            f"can't pass this text safely through {shim.name} (a batch file). "
            "Install the CLI with npm so shrk can run it with node directly."
        )
    return argv


# -- spawning and stopping process trees -----------------------------------
def new_group_kwargs() -> dict[str, Any]:
    """subprocess kwargs that put the child in its own process group, so it
    can be stopped as a tree and doesn't get the terminal's Ctrl+C."""
    if is_windows():
        return {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200)}
    return {"start_new_session": True}


async def terminate_tree(proc: asyncio.subprocess.Process, grace: float = 2.0) -> None:
    """Stop a child started with new_group_kwargs() and everything it spawned
    (Codex and Gemini run as node -> native child; a shell may have
    background jobs). SIGTERM first, SIGKILL whatever is left after `grace`."""
    if is_windows():
        if proc.returncode is not None:
            return
        try:
            killer = await asyncio.create_subprocess_exec(
                "taskkill", "/PID", str(proc.pid), "/T", "/F",
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            await asyncio.wait_for(killer.wait(), 5)
        except (OSError, asyncio.TimeoutError):
            pass
        if proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
        return
    # the process group outlives its leader, so signal it even when the
    # leader has already exited (e.g. `sleep 100 &` from a shell)
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except ProcessLookupError:
        return  # nothing left in the group
    except PermissionError:
        if proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
        return
    if proc.returncode is None:
        try:
            await asyncio.wait_for(proc.wait(), grace)
        except asyncio.TimeoutError:
            pass
    try:
        os.killpg(proc.pid, signal.SIGKILL)  # anything that ignored SIGTERM
    except (ProcessLookupError, PermissionError):
        pass


# -- the agent's shell tool -----------------------------------------------
def windows_shell() -> str | None:
    """PowerShell 7 (pwsh) if installed, else Windows PowerShell."""
    return find_binary("pwsh", []) or find_binary("powershell", [])


def shell_name() -> str:
    if not is_windows():
        return "sh"
    return "PowerShell" if windows_shell() else "cmd.exe"


def powershell_argv(exe: str, command: str) -> list[str]:
    """-EncodedCommand (base64 UTF-16LE) sidesteps every command-line quoting
    problem between Python, CreateProcess and PowerShell."""
    encoded = base64.b64encode(command.encode("utf-16-le")).decode("ascii")
    return [exe, "-NoLogo", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded]


def decode_output(data: bytes) -> str:
    """Child output as text. Windows consoles default to the OEM code page
    for piped output, so fall back to it when the bytes aren't UTF-8."""
    if is_windows():
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError:
            try:
                return data.decode("oem", errors="replace")
            except LookupError:
                pass
    return data.decode(errors="replace")


def prepare_console() -> None:
    """Windows only: let `--doctor` print colours (VT mode) and never crash
    printing ● when output is redirected to a cp1252 file/pipe."""
    if not is_windows():
        return
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")  # type: ignore[union-attr]
        except (AttributeError, ValueError):
            pass
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        handle = kernel32.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
        mode = ctypes.c_uint32()
        if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            kernel32.SetConsoleMode(handle, mode.value | 0x0004)  # ENABLE_VIRTUAL_TERMINAL_PROCESSING
    except Exception:
        pass
