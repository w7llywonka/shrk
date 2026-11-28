"""Regression tests for bugs found in review."""

import asyncio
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
