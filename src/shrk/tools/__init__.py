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
from . import web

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
    # split on \n only: splitlines() also breaks on \f, U+2028 etc., so line
    # numbers wouldn't match search() or the editor
    lines = [line.removesuffix("\r") for line in text.split("\n")]
    if lines and lines[-1] == "":
        lines.pop()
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
    if not old:
        raise ValueError("old_string must not be empty (use write_file to create or replace a whole file)")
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


def _expand_braces(pattern: str) -> list[str]:
    """'*.{py,toml}' -> ['*.py', '*.toml'] (fnmatch has no braces)."""
    m = re.search(r"\{([^{}]*)\}", pattern)
    if not m:
        return [pattern]
    out: list[str] = []
    for alt in m.group(1).split(","):
        out += _expand_braces(pattern[: m.start()] + alt + pattern[m.end():])
    return out


def glob_match(rel: str, pattern: str) -> bool:
    """Match a /-separated relative path against a glob the way models write
    them: '*.py', '**/*.py', 'src/*.ts', '*.{py,toml}'."""
    rel = rel.replace("\\", "/")
    name = rel.rsplit("/", 1)[-1]
    for pat in _expand_braces(pattern.replace("\\", "/")):
        for p in {pat, pat.removeprefix("**/"), pat.removeprefix("./")}:
            if fnmatch.fnmatch(name, p) or fnmatch.fnmatch(rel, p):
                return True
    return False


SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build", ".mypy_cache"}


async def list_dir(args: dict[str, Any], cwd: str) -> str:
    root = _resolve(cwd, args.get("path") or ".")
    pattern = args.get("glob") or "*"
    out: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS and not d.startswith("."))
        rel = Path(dirpath).relative_to(root)
        prefix = "" if str(rel) == "." else rel.as_posix() + "/"
        recursive = args.get("recursive", True)
        if not recursive:  # show folders too, so the model can look inside them
            out += [f"{prefix}{d}/" for d in dirnames]
        for f in sorted(filenames):
            if glob_match(prefix + f, pattern):
                out.append(prefix + f)
        if len(out) > 500 or not recursive:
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
            base = Path(dirpath)
            files += [base / f for f in filenames if glob_match((base / f).relative_to(root).as_posix(), glob)]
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
    chunks: list[bytes] = []

    async def read_all() -> None:
        assert proc.stdout
        while chunk := await proc.stdout.read(65536):
            chunks.append(chunk)

    reader = asyncio.create_task(read_all())
    note = ""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    try:
        # proc.wait() only returns once every pipe is closed, and a job the
        # shell put in the background (`server &`) keeps stdout open, so watch
        # the shell's own exit code instead
        while not reader.done() and proc.returncode is None and loop.time() < deadline:
            await asyncio.wait({reader}, timeout=0.1)
        if proc.returncode is None and reader.done():
            try:
                await asyncio.wait_for(proc.wait(), max(0.1, deadline - loop.time()))
            except asyncio.TimeoutError:
                pass
        if proc.returncode is None:
            await oscompat.terminate_tree(proc)
            await asyncio.wait({reader}, timeout=1.0)
            note = f"\n[timed out after {timeout}s and was stopped]"
        elif not reader.done():
            await asyncio.wait({reader}, timeout=1.0)  # let the last output arrive
            if not reader.done():
                note = "\n[a background process is still running; its output isn't captured]"
    except asyncio.CancelledError:
        await oscompat.terminate_tree(proc)
        raise
    finally:
        reader.cancel()
    out = oscompat.decode_output(b"".join(chunks))
    code = "" if proc.returncode is None or "timed out" in note else f"\n[exit code {proc.returncode}]"
    return _clip(out + note + code)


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
    Tool(
        "web_search",
        "Search the web. Returns titles, URLs and snippets. Use web_fetch to read a result.",
        _obj({"query": {"type": "string"}, "count": {"type": "integer", "description": "results, 1-10 (default 6)"}}, ["query"]),
        READ,
        web.web_search,
    ),
    Tool(
        "web_fetch",
        "Fetch a web page or text file by URL and return its readable text.",
        _obj({"url": {"type": "string"}, "max_chars": {"type": "integer", "description": "default 20000"}}, ["url"]),
        READ,
        web.web_fetch,
    ),
]

WEB_TOOLS = {"web_search", "web_fetch"}
BY_NAME = {t.name: t for t in TOOLS}


def tools_for(config) -> list[Tool]:
    """Tools offered to API/local models; web access can be switched off."""
    if config.get("general.web_search", True):
        return list(TOOLS)
    return [t for t in TOOLS if t.name not in WEB_TOOLS]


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
