"""Agent tools for API-key and local models.

Subscription engines bring their own tools (Claude Code, Codex, Gemini CLI);
models called over an API get this small, predictable set instead. Each tool
is classified so the permission mode can decide whether to ask first.
"""

from __future__ import annotations

import asyncio
import fnmatch
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable

from .. import oscompat

MAX_OUTPUT = 30_000

READ, WRITE, EXEC = "read", "write", "exec"


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict[str, Any]
    risk: str
    run: Callable[[dict[str, Any], str], Awaitable[str]]

    def openai_schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {"name": self.name, "description": self.description, "parameters": self.parameters},
        }

    def anthropic_schema(self) -> dict[str, Any]:
        return {"name": self.name, "description": self.description, "input_schema": self.parameters}


def _resolve(cwd: str, path: str) -> Path:
    p = Path(os.path.expanduser(path))
    return p if p.is_absolute() else Path(cwd) / p


def _clip(text: str) -> str:
    if len(text) > MAX_OUTPUT:
        return text[:MAX_OUTPUT] + f"\n… [truncated {len(text) - MAX_OUTPUT} chars]"
    return text


async def read_file(args: dict[str, Any], cwd: str) -> str:
    path = _resolve(cwd, args["path"])
    text = path.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()
    start = max(int(args.get("offset", 1) or 1), 1)
    limit = int(args.get("limit", 2000) or 2000)
    chunk = lines[start - 1 : start - 1 + limit]
    numbered = "\n".join(f"{i:>6}\t{l}" for i, l in enumerate(chunk, start))
    more = f"\n… {len(lines) - (start - 1 + limit)} more lines" if len(lines) > start - 1 + limit else ""
    return _clip(numbered + more)


async def write_file(args: dict[str, Any], cwd: str) -> str:
    path = _resolve(cwd, args["path"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(args.get("content", ""), encoding="utf-8", newline="")
    return f"Wrote {len(args.get('content', ''))} chars to {path}"


async def edit_file(args: dict[str, Any], cwd: str) -> str:
    path = _resolve(cwd, args["path"])
    with open(path, encoding="utf-8", newline="") as f:  # keep CRLF files CRLF
        text = f.read()
    old, new = args["old_string"], args.get("new_string", "")
    if "\r\n" in text and "\r" not in old:
        # read_file showed the model \n line endings; match the file's own
        old = old.replace("\n", "\r\n")
        if "\r" not in new:
            new = new.replace("\n", "\r\n")
    count = text.count(old)
    if count == 0:
        raise ValueError("old_string not found in file")
    if count > 1 and not args.get("replace_all"):
        raise ValueError(f"old_string appears {count} times; make it unique or set replace_all")
    path.write_text(text.replace(old, new) if args.get("replace_all") else text.replace(old, new, 1), encoding="utf-8", newline="")
    return f"Edited {path} ({count if args.get('replace_all') else 1} replacement)"


SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build", ".mypy_cache"}


async def list_dir(args: dict[str, Any], cwd: str) -> str:
    root = _resolve(cwd, args.get("path") or ".")
    pattern = args.get("glob") or "*"
    out: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS and not d.startswith("."))
        rel = Path(dirpath).relative_to(root)
        for f in sorted(filenames):
            if fnmatch.fnmatch(f, pattern):
                out.append(str(rel / f) if str(rel) != "." else f)
        if len(out) > 500 or not args.get("recursive", True):
            break
    return _clip("\n".join(out[:500]) or "(no files)")


async def search(args: dict[str, Any], cwd: str) -> str:
    root = _resolve(cwd, args.get("path") or ".")
    regex = re.compile(args["pattern"], 0 if args.get("case_sensitive") else re.IGNORECASE)
    glob = args.get("glob") or "*"
    hits: list[str] = []
    files = [root] if root.is_file() else None
    if files is None:
        files = []
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
            files += [Path(dirpath) / f for f in filenames if fnmatch.fnmatch(f, glob)]
    for f in files:
        try:
            with open(f, encoding="utf-8", errors="replace") as fh:
                for n, line in enumerate(fh, 1):
                    if regex.search(line):
                        hits.append(f"{f.relative_to(root) if f != root else f.name}:{n}: {line.rstrip()[:300]}")
                        if len(hits) >= 300:
                            break
        except (OSError, UnicodeDecodeError):
            continue
        if len(hits) >= 300:
            break
    return _clip("\n".join(hits) or "no matches")


async def bash(args: dict[str, Any], cwd: str) -> str:
    timeout = min(int(args.get("timeout", 120) or 120), 600)
    io = dict(cwd=cwd, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
              stderr=asyncio.subprocess.STDOUT, **oscompat.new_group_kwargs())
    ps = oscompat.windows_shell() if oscompat.is_windows() else None
    if ps:
        proc = await asyncio.create_subprocess_exec(*oscompat.powershell_argv(ps, args["command"]), **io)
    else:  # /bin/sh on Linux, cmd.exe on Windows without PowerShell
        proc = await asyncio.create_subprocess_shell(args["command"], **io)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout)
    except asyncio.TimeoutError:
        await oscompat.terminate_tree(proc)
        return f"[timed out after {timeout}s]"
    except asyncio.CancelledError:
        await oscompat.terminate_tree(proc)
        raise
    return _clip(oscompat.decode_output(out) + f"\n[exit code {proc.returncode}]")


def _obj(props: dict[str, Any], required: list[str]) -> dict[str, Any]:
    return {"type": "object", "properties": props, "required": required}


TOOLS: list[Tool] = [
    Tool(
        "read_file",
        "Read a text file. Returns numbered lines.",
        _obj(
            {
                "path": {"type": "string", "description": "File path (relative to the working dir)"},
                "offset": {"type": "integer", "description": "1-based line to start from"},
                "limit": {"type": "integer", "description": "Max lines"},
            },
            ["path"],
        ),
        READ,
        read_file,
    ),
    Tool(
        "list_files",
        "List files under a directory (recursive, skips .git/node_modules).",
        _obj(
            {
                "path": {"type": "string"},
                "glob": {"type": "string", "description": "Filename glob, e.g. *.py"},
                "recursive": {"type": "boolean"},
            },
            [],
        ),
        READ,
        list_dir,
    ),
    Tool(
        "search",
        "Search file contents with a regular expression.",
        _obj(
            {
                "pattern": {"type": "string"},
                "path": {"type": "string"},
                "glob": {"type": "string"},
                "case_sensitive": {"type": "boolean"},
            },
            ["pattern"],
        ),
        READ,
        search,
    ),
    Tool(
        "write_file",
        "Create or overwrite a file with the given content.",
        _obj({"path": {"type": "string"}, "content": {"type": "string"}}, ["path", "content"]),
        WRITE,
        write_file,
    ),
    Tool(
        "edit_file",
        "Replace an exact string in a file. old_string must be unique unless replace_all is true.",
        _obj(
            {
                "path": {"type": "string"},
                "old_string": {"type": "string"},
                "new_string": {"type": "string"},
                "replace_all": {"type": "boolean"},
            },
            ["path", "old_string", "new_string"],
        ),
        WRITE,
        edit_file,
    ),
    Tool(
        "bash",
        "Run a shell command in the working directory and return its output."
        + (f" The shell is {oscompat.shell_name()} on Windows." if oscompat.is_windows() else ""),
        _obj({"command": {"type": "string"}, "timeout": {"type": "integer", "description": "seconds"}}, ["command"]),
        EXEC,
        bash,
    ),
]

BY_NAME = {t.name: t for t in TOOLS}


def needs_permission(mode: str, risk: str) -> str:
    """Return 'allow', 'ask' or 'deny' for a tool risk under a permission mode."""
    if risk == READ:
        return "allow"
    if mode == "full-auto":
        return "allow"
    if mode == "read-only":
        return "deny"
    if mode == "auto-edit" and risk == WRITE:
        return "allow"
    return "ask"
