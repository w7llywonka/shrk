"""GitHub helpers for /repo, built on the official `gh` CLI and `git`.

Signing in, listing repos and cloning all go through `gh`, so shrk never
handles a GitHub token itself.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

from .providers.cli_engine import find_binary, run_capture

REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
# also accepts browser URLs like …/owner/name/tree/main, …#readme, …?tab=x
URL_RE = re.compile(r"github\.com[:/]+([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?(?:[/?#].*)?$")

GH_INSTALL_HINT = (
    "GitHub CLI isn't installed. Linux: sudo apt install gh  ·  Windows: winget install GitHub.cli  ·  "
    "other: https://cli.github.com"
)


def parse_repo(text: str) -> str | None:
    """'owner/name', 'https://github.com/owner/name(.git)' or 'git@github.com:owner/name.git'
    -> 'owner/name'."""
    text = text.strip()
    if REPO_RE.match(text):
        return text.removesuffix(".git")
    m = URL_RE.search(text)
    if m:
        return f"{m.group(1)}/{m.group(2)}"
    return None


def gh_binary() -> str | None:
    return find_binary("gh")


def git_binary() -> str | None:
    return find_binary("git")


async def auth_status() -> tuple[bool, str]:
    """(signed in?, account name or reason)."""
    gh = gh_binary()
    if not gh:
        return False, "gh not installed"
    code, out, err = await run_capture([gh, "api", "user", "--jq", ".login"], timeout=20)
    if code == 0 and out.strip():
        return True, out.strip()
    return False, "not signed in"


async def list_repos(limit: int = 200) -> list[dict]:
    gh = gh_binary()
    if not gh:
        return []
    code, out, _ = await run_capture(
        [gh, "repo", "list", "--limit", str(limit), "--json", "nameWithOwner,description,isPrivate,updatedAt"],
        timeout=30,
    )
    if code != 0:
        return []
    try:
        repos = json.loads(out)
    except json.JSONDecodeError:
        return []
    return sorted(repos, key=lambda r: r.get("updatedAt", ""), reverse=True)


async def origin_of(path: str) -> str | None:
    """owner/name of a checkout's origin remote, if it's on GitHub."""
    git = git_binary()
    if not git or not Path(path, ".git").exists():
        return None
    code, out, _ = await run_capture([git, "-C", path, "remote", "get-url", "origin"], timeout=10)
    return parse_repo(out.strip()) if code == 0 else None


def default_repos_dir() -> Path:
    return Path.home() / "shrk-repos"


async def ensure_checkout(repo: str, cwd: str, repos_dir: str = "") -> tuple[str | None, str]:
    """Find or create a local checkout of `repo`. Returns (path, what happened)."""
    # already working inside it?
    if (await origin_of(cwd) or "").lower() == repo.lower():
        return cwd, f"using the checkout you're in ({cwd})"
    base = Path(os.path.expanduser(repos_dir)) if repos_dir else default_repos_dir()
    target = base / repo.split("/")[0] / repo.split("/")[1]
    if target.exists():
        if (await origin_of(str(target)) or "").lower() == repo.lower():
            git = git_binary()
            if git:
                await run_capture([git, "-C", str(target), "pull", "--ff-only"], timeout=120)
            return str(target), f"using {target} (pulled latest)"
        return None, f"{target} exists but isn't a checkout of {repo}"
    gh = gh_binary()
    if not gh:
        return None, GH_INSTALL_HINT
    if not git_binary():
        return None, "git isn't installed. Linux: sudo apt install git  ·  Windows: winget install Git.Git"
    target.parent.mkdir(parents=True, exist_ok=True)
    code, out, err = await run_capture([gh, "repo", "clone", repo, str(target)], timeout=600)
    if code != 0:
        lines = (err or out).strip().splitlines()
        return None, lines[-1] if lines else f"gh repo clone failed ({code})"
    return str(target), f"cloned into {target}"
