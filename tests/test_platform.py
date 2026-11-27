"""Platform helpers (Linux + Windows paths), tested on either OS by
pretending to be the other where that's safe."""

import asyncio
import base64
import struct
import sys
from pathlib import Path

import pytest

from shrk import oscompat
from shrk.ui.logo import ico_bytes, png_bytes, write_icon

CODEX_SHIM = r"""@ECHO off
GOTO start
:find_dp0
SET dp0=%~dp0
EXIT /b
:start
SETLOCAL
CALL :find_dp0

IF EXIST "%dp0%\node.exe" (
  SET "_prog=%dp0%\node.exe"
) ELSE (
  SET "_prog=node"
  SET PATHEXT=%PATHEXT:;.JS;=;%
)

endLocal & goto #_undefined_# 2>NUL || title %COMSPEC% & "%_prog%"  "%dp0%\node_modules\@openai\codex\bin\codex.js" %*
"""

EXE_SHIM = r"""@ECHO off
"%~dp0\node_modules\tool\bin\tool.exe"   %*
"""


@pytest.fixture
def windows(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")


@pytest.fixture
def linux(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")


def test_app_dirs_linux(linux, tmp_path):
    cfg, data = oscompat.app_dirs({}, tmp_path)
    assert cfg == tmp_path / ".config" / "shrk"
    assert data == tmp_path / ".local" / "share" / "shrk"
    cfg, data = oscompat.app_dirs({"XDG_CONFIG_HOME": "/x/c", "XDG_DATA_HOME": "/x/d"}, tmp_path)
    assert (cfg, data) == (Path("/x/c/shrk"), Path("/x/d/shrk"))


def test_app_dirs_windows(windows, tmp_path):
    env = {"APPDATA": str(tmp_path / "Roaming"), "LOCALAPPDATA": str(tmp_path / "Local"), "XDG_CONFIG_HOME": "/ignored"}
    assert oscompat.app_dirs(env, tmp_path) == (tmp_path / "Roaming" / "shrk", tmp_path / "Local" / "shrk")
    cfg, data = oscompat.app_dirs({}, tmp_path)
    assert cfg == tmp_path / "AppData" / "Roaming" / "shrk" and data == tmp_path / "AppData" / "Local" / "shrk"


def test_windows_find_prefers_pathext_over_bare_shim(tmp_path, monkeypatch):
    npm = tmp_path / "npm"
    npm.mkdir()
    (npm / "codex").write_text("#!/bin/sh\n")  # npm's sh shim: not runnable on Windows
    (npm / "codex.ps1").write_text("")
    (npm / "codex.cmd").write_text(CODEX_SHIM)
    monkeypatch.setenv("PATHEXT", ".COM;.EXE;.BAT;.CMD;.VBS;.JS;.PS1")
    assert oscompat.windows_find("codex", [tmp_path / "missing", npm]) == str(npm / "codex.cmd")
    assert oscompat.windows_find("codex.cmd", [npm]) == str(npm / "codex.cmd")
    assert oscompat.windows_find("gemini", [npm]) is None
    assert ".ps1" not in oscompat.pathext() and ".js" not in oscompat.pathext()


def test_windows_user_dirs(tmp_path):
    env = {"USERPROFILE": str(tmp_path), "APPDATA": str(tmp_path / "R"), "LOCALAPPDATA": str(tmp_path / "L")}
    dirs = oscompat.windows_user_dirs(env)
    assert tmp_path / "R" / "npm" in dirs
    assert tmp_path / ".local" / "bin" in dirs  # claude.exe from the native installer
    assert tmp_path / "L" / "Programs" / "Ollama" in dirs


def test_find_binary_windows_uses_user_dirs(windows, tmp_path, monkeypatch):
    npm = tmp_path / "R" / "npm"
    npm.mkdir(parents=True)
    (npm / "gemini.cmd").write_text(CODEX_SHIM)
    local = tmp_path / ".local" / "bin"
    local.mkdir(parents=True)
    (local / "claude.exe").write_bytes(b"MZ")
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("APPDATA", str(tmp_path / "R"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "L"))
    monkeypatch.setenv("PATHEXT", ".EXE;.CMD")
    assert oscompat.find_binary("gemini", []) == str(npm / "gemini.cmd")
    assert oscompat.find_binary("claude", []) == str(local / "claude.exe")
    assert oscompat.find_binary(str(local / "claude"), []) == str(local / "claude.exe")
    assert oscompat.find_binary("codex", []) is None


def test_find_binary_linux_extra_dirs(linux, tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    tool = tmp_path / "bin" / "codex"
    tool.parent.mkdir()
    tool.write_text("#!/bin/sh\n")
    if sys.platform == "linux" and Path("/bin/sh").exists():
        tool.chmod(0o755)
        assert oscompat.find_binary("codex", [tool.parent]) == str(tool)
        assert oscompat.find_binary(str(tool), []) == str(tool)
    assert oscompat.find_binary("nope", [tool.parent]) is None


def test_parse_npm_shim(tmp_path):
    shim = tmp_path / "codex.cmd"
    shim.write_text(CODEX_SHIM)
    target, with_node = oscompat.parse_cmd_shim(shim)
    assert target == tmp_path / "node_modules" / "@openai" / "codex" / "bin" / "codex.js"
    assert with_node
    exe = tmp_path / "tool.cmd"
    exe.write_text(EXE_SHIM)
    target, with_node = oscompat.parse_cmd_shim(exe)
    assert target == tmp_path / "node_modules" / "tool" / "bin" / "tool.exe" and not with_node
    junk = tmp_path / "junk.bat"
    junk.write_text("@echo hi\n")
    assert oscompat.parse_cmd_shim(junk) is None


def test_resolve_command_windows(windows, tmp_path, monkeypatch):
    shim = tmp_path / "codex.cmd"
    shim.write_text(CODEX_SHIM)
    script = tmp_path / "node_modules" / "@openai" / "codex" / "bin" / "codex.js"
    script.parent.mkdir(parents=True)
    script.write_text("")
    node = tmp_path / "node.exe"  # node next to the shim wins
    node.write_bytes(b"MZ")
    prompt = 'fix "this" & that | 100%\nthanks'
    assert oscompat.resolve_command([str(shim), "exec", prompt]) == [str(node), str(script), "exec", prompt]
    # exe files and non-batch commands pass through untouched
    assert oscompat.resolve_command([str(tmp_path / "claude.exe"), "-p"]) == [str(tmp_path / "claude.exe"), "-p"]
    # an unknown batch file only gets plain arguments
    other = tmp_path / "other.bat"
    other.write_text("@echo off\n")
    assert oscompat.resolve_command([str(other), "login"]) == [str(other), "login"]
    with pytest.raises(OSError):
        oscompat.resolve_command([str(other), "a & calc"])


def test_resolve_command_is_noop_on_linux(linux):
    assert oscompat.resolve_command(["/x/codex.cmd", "a & b"]) == ["/x/codex.cmd", "a & b"]


def test_group_kwargs(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    assert oscompat.new_group_kwargs() == {"start_new_session": True}
    monkeypatch.setattr(sys, "platform", "win32")
    assert oscompat.new_group_kwargs() == {"creationflags": 0x200}  # CREATE_NEW_PROCESS_GROUP


def test_powershell_argv_roundtrip():
    cmd = 'Get-ChildItem "C:\\Program Files" | Select -First 2; echo "a & b" %PATH%'
    argv = oscompat.powershell_argv("pwsh.exe", cmd)
    assert argv[:-1] == ["pwsh.exe", "-NoLogo", "-NoProfile", "-NonInteractive", "-EncodedCommand"]
    assert base64.b64decode(argv[-1]).decode("utf-16-le") == cmd


def test_decode_output(windows):
    assert oscompat.decode_output("héllo ●".encode()) == "héllo ●"
    assert isinstance(oscompat.decode_output(b"caf\x82"), str)  # OEM bytes don't crash


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX process groups")
def test_terminate_tree_posix():
    async def go():
        proc = await asyncio.create_subprocess_exec(
            sys.executable, "-c", "import time; time.sleep(30)", **oscompat.new_group_kwargs()
        )
        await oscompat.terminate_tree(proc)
        return await asyncio.wait_for(proc.wait(), 5)

    assert asyncio.run(go()) != 0


def test_ico_writer(tmp_path):
    data = ico_bytes()
    reserved, kind, count = struct.unpack_from("<HHH", data)
    assert (reserved, kind) == (0, 1) and count == 7
    for i in range(count):
        w, h, _, _, planes, bpp, size, offset = struct.unpack_from("<BBBBHHII", data, 6 + 16 * i)
        png = data[offset : offset + size]
        assert png.startswith(b"\x89PNG\r\n\x1a\n")
        pw, ph = struct.unpack(">II", png[16:24])
        assert pw == ph == (w or 256) and planes == 1 and bpp == 32
    assert write_icon(tmp_path / "shrk.ico").read_bytes() == data
    assert write_icon(tmp_path / "shrk.png").read_bytes().startswith(b"\x89PNG")
    assert struct.unpack(">II", png_bytes(48)[16:24]) == (48, 48)
