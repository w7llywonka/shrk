"""Read an image off the system clipboard (alt+v) and keep attachments on disk."""

from __future__ import annotations

import asyncio
import os
import shutil
import sys
import time
from pathlib import Path

from .config import DATA_DIR

IMAGES_DIR = DATA_DIR / "images"
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp"}
MEDIA_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp"}
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def new_image_path(directory: Path | None = None, suffix: str = ".png") -> Path:
    directory = directory or IMAGES_DIR
    directory.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    path = directory / f"clip-{stamp}{suffix}"
    n = 1
    while path.exists():
        n += 1
        path = directory / f"clip-{stamp}-{n}{suffix}"
    return path


async def _run(argv: list[str], timeout: float = 8) -> tuple[int, bytes]:
    try:
        proc = await asyncio.create_subprocess_exec(
            *argv, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL
        )
        out, _ = await asyncio.wait_for(proc.communicate(), timeout)
        return proc.returncode or 0, out
    except (OSError, asyncio.TimeoutError):
        return 1, b""


async def _linux() -> tuple[bytes | None, str]:
    wayland = bool(os.environ.get("WAYLAND_DISPLAY")) and shutil.which("wl-paste")
    if wayland:
        _, types = await _run(["wl-paste", "--list-types"])
        for mime in ("image/png", "image/jpeg", "image/webp", "image/gif"):
            if mime.encode() in types.split():
                code, data = await _run(["wl-paste", "--type", mime])
                if code == 0 and data:
                    return data, ""
        return None, "No image on the clipboard."
    if shutil.which("xclip") and os.environ.get("DISPLAY"):
        _, targets = await _run(["xclip", "-selection", "clipboard", "-t", "TARGETS", "-o"])
        for mime in ("image/png", "image/jpeg", "image/webp", "image/gif"):
            if mime.encode() in targets.split():
                code, data = await _run(["xclip", "-selection", "clipboard", "-t", mime, "-o"])
                if code == 0 and data:
                    return data, ""
        return None, "No image on the clipboard."
    return None, "Install wl-clipboard (Wayland) or xclip (X11) to paste images."


async def _macos() -> tuple[bytes | None, str]:
    if shutil.which("pngpaste"):
        code, data = await _run(["pngpaste", "-"])
        return (data, "") if code == 0 and data.startswith(PNG_MAGIC) else (None, "No image on the clipboard.")
    tmp = new_image_path(suffix=".png")
    script = (
        f'set f to open for access POSIX file "{tmp}" with write permission\n'
        "try\nset eof f to 0\nwrite (the clipboard as «class PNGf») to f\nend try\nclose access f"
    )
    await _run(["osascript", "-e", script])
    try:
        data = tmp.read_bytes()
    except OSError:
        data = b""
    tmp.unlink(missing_ok=True)
    return (data, "") if data.startswith(PNG_MAGIC) else (None, "No image on the clipboard.")


async def _windows() -> tuple[bytes | None, str]:
    tmp = new_image_path(suffix=".png")
    ps = (
        "Add-Type -AssemblyName System.Windows.Forms; Add-Type -AssemblyName System.Drawing; "
        "$i=[System.Windows.Forms.Clipboard]::GetImage(); "
        f"if($i){{$i.Save('{tmp}',[System.Drawing.Imaging.ImageFormat]::Png)}}"
    )
    shell = shutil.which("powershell") or shutil.which("pwsh") or "powershell"
    await _run([shell, "-NoProfile", "-STA", "-Command", ps], timeout=15)
    try:
        data = tmp.read_bytes()
    except OSError:
        data = b""
    tmp.unlink(missing_ok=True)
    return (data, "") if data.startswith(PNG_MAGIC) else (None, "No image on the clipboard.")


def _suffix_for(data: bytes) -> str:
    if data.startswith(PNG_MAGIC):
        return ".png"
    if data.startswith(b"\xff\xd8"):
        return ".jpg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    if data[:3] == b"GIF":
        return ".gif"
    return ""


async def read_clipboard_image(directory: Path | None = None) -> tuple[Path | None, str]:
    """Save the clipboard image to disk. Returns (path, "") or (None, reason)."""
    if sys.platform.startswith("win"):
        data, why = await _windows()
    elif sys.platform == "darwin":
        data, why = await _macos()
    else:
        data, why = await _linux()
    if not data:
        return None, why or "No image on the clipboard."
    suffix = _suffix_for(data)
    if not suffix:
        return None, "The clipboard holds something that isn't a PNG, JPEG, GIF or WebP image."
    path = new_image_path(directory, suffix)
    path.write_bytes(data)
    return path, ""


def attach_file(raw: str, cwd: str, directory: Path | None = None) -> tuple[Path | None, str]:
    """Copy an image file the user named into the attachments folder."""
    src = Path(os.path.expanduser(raw.strip().strip("'\"")))
    if not src.is_absolute():
        src = Path(cwd) / src
    if src.suffix.lower() not in IMAGE_SUFFIXES:
        return None, f"{src.name} isn't a PNG, JPEG, GIF or WebP image."
    try:
        data = src.read_bytes()
    except OSError as exc:
        return None, f"Can't read {src}: {exc.strerror or exc}"
    dest = new_image_path(directory, _suffix_for(data) or src.suffix.lower())
    dest.write_bytes(data)
    return dest, ""


def image_block_data(path: str) -> tuple[str, str] | None:
    """(media type, base64) for an attachment, or None if it's gone."""
    import base64

    p = Path(path)
    try:
        return MEDIA_TYPES.get(p.suffix.lower(), "image/png"), base64.b64encode(p.read_bytes()).decode()
    except OSError:
        return None
