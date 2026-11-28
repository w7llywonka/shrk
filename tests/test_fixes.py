"""Regression tests for bugs found in review."""

import asyncio
import io
import os
from pathlib import Path

from shrk.providers.base import Done, TextDelta
from test_app import FakeProvider, make_app


async def test_new_chat_twice_does_not_crash(tmp_path):
    # remove_children() wasn't awaited, so re-mounting #banner raised DuplicateIds
    app = make_app(tmp_path)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        await pilot.press("ctrl+n")
        await pilot.pause()
        app.query_one("#prompt").value = "/new"
        await pilot.press("enter")
        await pilot.pause(0.3)
        assert len(app.query("#banner")) == 1
        assert len(app.query("#provider-summary")) == 1


class SlowProvider(FakeProvider):
    key = "slow"

    async def stream(self, prompt, model, ctx):
        yield TextDelta("partial from the old chat")
        await asyncio.sleep(30)
        yield Done()


async def test_reply_stays_in_its_own_chat(tmp_path):
    app = make_app(tmp_path)
    app.registry.providers["slow"] = SlowProvider(app.config, app.keys)
    app.model_ref = "slow:echo"
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        old = app.session
        await pilot.press(*"hi", "enter")
        await pilot.pause(0.3)
        assert app.busy
        await pilot.press("ctrl+n")
        await pilot.pause(0.5)
        assert app.session is not old
        assert app.session.messages == []  # the cancelled reply didn't leak in
        assert [m.role for m in old.messages] == ["user", "assistant"]


def test_tool_titles_with_brackets_render():
    from textual.content import Content

    from shrk.ui.widgets import NoticeLine, ToolRow

    for summary in ['grep -rn "[/\\]" src', "sed 's/[/]//'", "arr[i] *.[ch] [red]"]:
        row = ToolRow("bash", summary, "#fff")
        assert summary in Content.from_markup(row.title).plain
        row.finish("ok", True)
        assert summary in Content.from_markup(row.title).plain
    from rich.text import Text

    assert isinstance(NoticeLine("error near [/x]").content, Text)  # a str was parsed as markup (MarkupError)


async def test_edit_file_keeps_crlf(tmp_path):
    from shrk.tools import edit_file

    f = tmp_path / "a.bat"
    f.write_bytes(b"@echo off\r\necho one\r\necho two\r\n")
    await edit_file({"path": "a.bat", "old_string": "echo one\necho two", "new_string": "echo 1\necho 2"}, str(tmp_path))
    assert f.read_bytes() == b"@echo off\r\necho 1\r\necho 2\r\n"


def test_relative_paths_use_shrk_cwd(tmp_path):
    app = make_app(tmp_path)
    (tmp_path / "sub").mkdir()
    app.cwd = str(tmp_path)
    assert app._abs("sub") == (tmp_path / "sub").resolve()
    assert app._abs("/etc") == Path("/etc").resolve()


def test_nvm_versions_sort_numerically(tmp_path, monkeypatch):
    from shrk.providers import cli_engine

    assert sorted([Path("v9.0.0"), Path("v22.1.0"), Path("v18.20.4")], key=cli_engine._node_version, reverse=True)[0].name == "v22.1.0"
    monkeypatch.setenv("PATH", "/usr/bin")
    cli_engine._ensure_on_path(tmp_path)
    assert os.environ["PATH"].split(os.pathsep) == ["/usr/bin", str(tmp_path)]
    cli_engine._ensure_on_path(tmp_path)  # idempotent
    assert os.environ["PATH"].count(str(tmp_path)) == 1


def test_chatgpt_falls_back_to_codex_binary(tmp_path, monkeypatch):
    from shrk.config import Config
    from shrk.keystore import SecretStore
    from shrk.providers import cli_engine
    from shrk.providers.codex_sub import ChatGPTSubscription

    cfg = Config(path=tmp_path / "c.toml")
    cfg.set("subscriptions.chatgpt.binary", "")
    seen = []
    monkeypatch.setattr(cli_engine, "find_binary", lambda n: seen.append(n))
    ChatGPTSubscription(cfg, SecretStore()).binary
    assert seen == ["codex"]


async def test_model_picker_opens_without_full_screen_spinner(tmp_path):
    # ModelPicker.loading (a set) shadowed Textual's Widget.loading: the first
    # ctrl+k showed "● ● ● ● ●" over the whole screen and stayed stuck
    from textual.widgets import LoadingIndicator

    from shrk.ui.model_picker import ModelPicker

    app = make_app(tmp_path)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.press("ctrl+k")
        await pilot.pause(0.5)
        assert isinstance(app.screen, ModelPicker)
        assert app.screen.loading is False
        assert not app.screen.query(LoadingIndicator)
        assert app.screen.query_one("#picker-search").region.height > 0


async def test_history_enter_opens_newest_chat(tmp_path):
    from shrk.session import Message, Session

    s = Session(cwd=str(tmp_path))
    s.add(Message("user", "saved question"))
    s.add(Message("assistant", "saved answer", "fake", "echo"))
    s.save()
    app = make_app(tmp_path)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.press("ctrl+r")
        await pilot.pause(0.3)
        await pilot.press("enter")
        await pilot.pause(0.5)
        assert [m.content for m in app.session.messages] == ["saved question", "saved answer"]


async def test_help_shows_command_arguments(tmp_path):
    from rich.console import Console

    app = make_app(tmp_path)
    async with app.run_test(size=(120, 40)) as pilot:
        app.cmd_help()
        await pilot.pause(0.3)
        console = Console(record=True, width=120, file=io.StringIO())
        console.print(app.screen.body)
        out = console.export_text()
        assert "/model [provider:model]" in out and "/repo [owner/name | url | off]" in out


def test_single_newlines_become_hard_breaks():
    from shrk.ui.widgets import AssistantMessage

    w = AssistantMessage("x", "m", "#ffffff", "*")
    w._line, w._in_fence = "", False
    out = "".join(w._hard_breaks(c) for c in "1\n2\n\n```\na\nb\n```\nend\n")
    assert out == "1  \n2  \n\n```\na\nb\n```\nend  \n"


# --- review 2 ---------------------------------------------------------------

def test_blank_shortcut_does_not_stop_startup(tmp_path):
    from shrk.app import build_app
    from shrk.config import Config

    cfg = Config(path=tmp_path / "c.toml")
    cfg.set("keybindings.settings", "")
    app = build_app(cfg, str(tmp_path))  # used to raise InvalidBinding
    assert any(b.key == "ctrl+s" for b in type(app).BINDINGS)


def test_bom_config_and_secrets_load(tmp_path):
    from shrk.config import Config
    from shrk.keystore import SecretStore

    cfg_file = tmp_path / "config.toml"
    cfg_file.write_bytes(b"\xef\xbb\xbf[general]\nmax_tool_rounds = 40\n")
    assert Config.load(cfg_file).get("general.max_tool_rounds") == 40

    sec = tmp_path / "secrets.toml"
    sec.write_bytes(b'\xef\xbb\xbfopenai = "k1"\nanthropic = "k2"\n')
    store = SecretStore(path=sec, use_keyring=False)
    store.set("gemini", "k3")
    assert {store.get(n) for n in ("openai", "anthropic", "gemini")} == {"k1", "k2", "k3"}


def test_unreadable_secrets_are_backed_up_not_overwritten(tmp_path):
    from shrk.keystore import SecretStore

    sec = tmp_path / "secrets.toml"
    sec.write_text('openai = "k1"\nthis is not toml\n')
    SecretStore(path=sec, use_keyring=False).set("gemini", "k3")
    assert "k1" in (tmp_path / "secrets.toml.broken").read_text()


def test_broken_config_is_reported(tmp_path):
    from shrk.config import Config

    f = tmp_path / "config.toml"
    f.write_text("[general\n")
    cfg = Config.load(f)
    assert cfg.load_error and (tmp_path / "config.toml.broken").exists()


async def test_globs_with_slashes_and_braces(tmp_path):
    from shrk.tools import list_dir, search

    (tmp_path / "src" / "pkg").mkdir(parents=True)
    (tmp_path / "src" / "pkg" / "a.py").write_text("needle\n")
    (tmp_path / "src" / "b.ts").write_text("needle\n")
    (tmp_path / "c.toml").write_text("needle\n")
    out = await list_dir({"glob": "**/*.py"}, str(tmp_path))
    assert "src/pkg/a.py" in out
    assert "src/b.ts" in await list_dir({"glob": "src/*.ts"}, str(tmp_path))
    both = await list_dir({"glob": "*.{py,toml}"}, str(tmp_path))
    assert "c.toml" in both and "src/pkg/a.py" in both
    assert "a.py" in await search({"pattern": "needle", "glob": "**/*.py"}, str(tmp_path))
    flat = await list_dir({"recursive": False}, str(tmp_path))
    assert "src/" in flat and "c.toml" in flat


async def test_edit_file_rejects_empty_old_string(tmp_path):
    import pytest

    from shrk.tools import edit_file

    (tmp_path / "f.txt").write_text("hello\n")
    with pytest.raises(ValueError):
        await edit_file({"path": "f.txt", "old_string": "", "new_string": "X", "replace_all": True}, str(tmp_path))
    assert (tmp_path / "f.txt").read_text() == "hello\n"


async def test_bash_background_job_and_timeout(tmp_path):
    import sys
    import time

    import pytest

    from shrk.tools import bash

    if sys.platform == "win32":
        pytest.skip("POSIX shell test")
    t0 = time.monotonic()
    out = await bash({"command": "echo start; sleep 3 & echo bg-started", "timeout": 10}, str(tmp_path))
    assert "start" in out and "bg-started" in out and time.monotonic() - t0 < 5
    out = await bash({"command": "echo before; trap '' TERM; sleep 5; echo survived > s.txt", "timeout": 1}, str(tmp_path))
    assert "before" in out and "timed out" in out
    await asyncio.sleep(5)
    assert not (tmp_path / "s.txt").exists()  # SIGKILLed after the grace period


async def test_sse_keeps_unicode_line_separators():
    import httpx

    from shrk.providers.api import sse_lines

    body = 'data: {"t": "one two\u0085three"}\n\ndata: [DONE]\n\n'.encode()
    transport = httpx.MockTransport(lambda req: httpx.Response(200, content=body))
    async with httpx.AsyncClient(transport=transport) as client:
        async with client.stream("GET", "http://x") as resp:
            got = [obj async for obj in sse_lines(resp)]
    assert got == [{"t": "one two\u0085three"}]


def test_gemini_list_error_and_prompt_flag():
    from shrk.providers.api import _error_text

    assert _error_text('[{"error": {"message": "quota exceeded"}}]') == "quota exceeded"


def test_repo_browser_urls_and_path_messages():
    from shrk.commands import parse
    from shrk.github import parse_repo

    assert parse_repo("https://github.com/o/r/tree/main") == "o/r"
    assert parse_repo("https://github.com/o/r#readme") == "o/r"
    assert parse("/etc/fstab is broken, why?") is None
    assert parse("/model claude:opus") == ("/model", "claude:opus")
    assert parse("/bogus") == ("/bogus", "")
