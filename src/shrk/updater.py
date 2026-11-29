"""/update and `shrk --update`: check GitHub for a newer release and install it.

How the update runs depends on how shrk was installed:
  - standalone exe on Windows -> the PowerShell installer from shrk.online
  - standalone binary on Linux -> the shell installer, binary mode
  - pipx from GitHub          -> pipx install --force git+…@<tag>
  - from a local folder (dev) -> instructions only (git pull + ./install.sh)
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from . import __version__
from .config import DATA_DIR

REPO = "w7llywonka/shrk"
# Use www directly: the bare domain answers with a 308 redirect, which
# Windows PowerShell 5.1 (.NET Framework) does not follow.
SITE = "https://www.shrk.online"
API_LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
CHECK_FILE = DATA_DIR / "update_check.json"
CHECK_EVERY = 24 * 3600


@dataclass
class Release:
    version: str  # "0.2.0"
    tag: str  # "v0.2.0"
    url: str
    notes: str


@dataclass
class Plan:
    how: str  # human description of the install type
    command: list[str] | None  # what to run, or None when it has to be done by hand
    manual: str = ""  # instructions when command is None


def parse_version(text: str) -> tuple[int, ...]:
    """'v1.2.3' -> (1, 2, 3, 1); '1.2.3-rc1' -> (1, 2, 3, 0) so a final beats its rc."""
    m = re.match(r"^(\d+(?:\.\d+)*)(.*)$", text.strip().lstrip("vV"))
    if not m:
        return (0,)
    nums = [int(x) for x in m.group(1).split(".")]
    nums += [0] * (3 - len(nums))
    prerelease = bool(m.group(2)) and not m.group(2).startswith("+")
    return (*nums, 0 if prerelease else 1)


def is_newer(latest: str, current: str = __version__) -> bool:
    return parse_version(latest) > parse_version(current)


async def latest_release(timeout: float = 10) -> Release:
    import httpx

    headers = {"Accept": "application/vnd.github+json", "User-Agent": f"shrk/{__version__}"}
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
        r = await client.get(API_LATEST, headers=headers)
        if r.status_code == 404:
            raise RuntimeError("no releases published yet")
        if r.status_code == 403 and "rate limit" in r.text.lower():
            raise RuntimeError("GitHub rate limit hit; try again in a few minutes")
        r.raise_for_status()
        data = r.json()
    tag = data.get("tag_name") or ""
    return Release(version=tag.lstrip("vV"), tag=tag, url=data.get("html_url") or f"https://github.com/{REPO}/releases", notes=data.get("body") or "")


# -- background check (at most once a day) ---------------------------------
def _read_check() -> dict:
    try:
        return json.loads(CHECK_FILE.read_text())
    except (OSError, ValueError):
        return {}


def remember_check(version: str) -> None:
    try:
        CHECK_FILE.parent.mkdir(parents=True, exist_ok=True)
        CHECK_FILE.write_text(json.dumps({"checked": time.time(), "latest": version}))
    except OSError:
        pass


async def newer_version_if_due() -> str | None:
    """For the startup check: the newer version number, or None. Never raises."""
    cached = _read_check()
    latest = cached.get("latest", "")
    if time.time() - float(cached.get("checked", 0)) > CHECK_EVERY:
        try:
            latest = (await latest_release(timeout=6)).version
        except Exception:
            return None
        remember_check(latest)
    return latest if latest and is_newer(latest) else None


# -- how to install -----------------------------------------------------------
def _direct_url() -> dict:
    try:
        from importlib.metadata import distribution

        return json.loads(distribution("shrk-cli").read_text("direct_url.json") or "{}")
    except Exception:
        return {}


def _local_source(url: str) -> str:
    from urllib.parse import unquote, urlparse

    path = unquote(urlparse(url).path)
    if os.name == "nt" and re.match(r"^/[A-Za-z]:", path):
        path = path[1:]
    return path


def plan_update(release: Release, find=None) -> Plan:
    if find is None:
        from .providers.cli_engine import find_binary as find

    if getattr(sys, "frozen", False):
        if os.name == "nt":
            ps = find("powershell") or find("pwsh") or "powershell"
            return Plan(
                "standalone shrk.exe",
                [ps, "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
                 f"$env:SHRK_VERSION='{release.tag}'; irm {SITE}/install.ps1 | iex"],
            )
        if find("curl"):
            return Plan(
                "standalone binary",
                ["bash", "-c", f"curl -fsSL {SITE}/install.sh | SHRK_INSTALL_METHOD=binary SHRK_VERSION={release.tag} bash"],
            )
        return Plan("standalone binary", None, f"Download {release.url} and replace {sys.executable}")

    direct = _direct_url()
    url = direct.get("url", "")
    in_pipx = "pipx" in Path(sys.prefix).as_posix().split("/") or "pipx" in sys.prefix.lower()
    spec = f"git+https://github.com/{REPO}@{release.tag}"
    editable = (direct.get("dir_info") or {}).get("editable", False)
    if in_pipx and not editable and find("pipx"):
        return Plan("pipx", [find("pipx"), "install", "--force", spec])
    if url.startswith("file:"):
        src = _local_source(url)
        if os.name == "nt":
            steps = f"cd \"{src}\"; git pull; pipx install --force ."
        else:
            steps = f"cd {src} && git pull && ./install.sh"
        return Plan(f"installed from the folder {src}", None, f"Update the source and reinstall:\n  {steps}")
    return Plan("pip", None, f"Run:\n  {sys.executable} -m pip install --upgrade \"{spec}\"")


def short_notes(notes: str, lines: int = 8) -> str:
    out = []
    for line in notes.splitlines():
        line = line.strip()
        if not line or line.lower().startswith("**full changelog"):
            continue
        line = re.sub(r" by @[\w-]+ in https://\S+", "", line)  # drop GitHub's attribution suffix
        out.append(line.lstrip("#").strip() if line.startswith("#") else line)
        if len(out) >= lines:
            out.append("…")
            break
    return "\n".join(out)
