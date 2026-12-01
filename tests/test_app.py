"""Drive the real Textual app headless with a fake provider."""

from typing import AsyncIterator

from shrk.config import Config
from shrk.providers.base import (
    KIND_API, Done, ModelInfo, Provider, Status, TextDelta, ToolCall, ToolResult, Usage,
)


class FakeProvider(Provider):
    key = "fake"
    name = "Fake"
    kind = KIND_API
    color = "#ff00ff"

    async def status(self):
        return Status(True, "ready")

    async def list_models(self):
        return [ModelInfo("fake", "echo", "Echo"), ModelInfo("fake", "other", "Other")]

    async def stream(self, prompt, model, ctx) -> AsyncIterator:
        yield TextDelta("You said: ")
        yield ToolCall("t1", "bash", "echo hi")
        yield ToolResult("t1", "hi", True)
        yield TextDelta(f"**{prompt}** ({len(ctx.session.messages)} msgs)")
        yield Usage(12, 34)
        yield Done()


def make_app(tmp_path):
    from shrk.app import build_app

    cfg = Config(path=tmp_path / "config.toml")
    cfg.set("general.save_history", False)
    cfg.set("general.check_updates", False)  # no network in tests
    for k in ("claude", "chatgpt", "gemini"):
        cfg.set(f"subscriptions.{k}.binary", "/nonexistent/" + k)  # keep tests offline
    cfg.set("local.endpoints", [])
    for k in ("anthropic", "openai", "gemini", "openrouter"):
        cfg.set(f"api.{k}.enabled", False)  # no network in tests
    app = build_app(cfg, str(tmp_path), "fake:echo")
    app.registry.providers["fake"] = FakeProvider(cfg, app.keys)
    return app


async def test_send_message_and_switch_model(tmp_path):
    app = make_app(tmp_path)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        await pilot.press(*"hello", "enter")
        await app.workers.wait_for_complete()
        await pilot.pause()
        msgs = app.session.messages
        assert [m.role for m in msgs] == ["user", "assistant"]
        assert msgs[1].content == "You said: **hello** (1 msgs)"
        assert msgs[1].tools == [{"name": "bash", "summary": "echo hi"}]

        # /model with an argument switches directly
        app.query_one("#prompt").value = "/model fake:other"
        await pilot.press("enter")
        await pilot.pause()
        assert app.model_ref == "fake:other"


async def test_model_picker_and_settings(tmp_path):
    from shrk.ui.model_picker import ModelPicker
    from shrk.ui.settings import SettingsScreen

    app = make_app(tmp_path)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.press("ctrl+k")
        await pilot.pause(0.5)
        assert isinstance(app.screen, ModelPicker)
        await pilot.press(*"other")
        await pilot.pause(0.3)
        await pilot.press("enter")
        await pilot.pause()
        assert app.model_ref == "fake:other"

        await pilot.press("ctrl+s")
        await pilot.pause(0.5)
        assert isinstance(app.screen, SettingsScreen)
        screen = app.screen
        # flip "Save conversations" through its widget
        from textual.widgets import Switch
        wid = next(k for k, f in screen.fields.items() if f.path == "general.save_history")
        screen.query_one(f"#{wid}", Switch).value = True
        await pilot.pause()
        assert app.config.get("general.save_history") is True
        assert (tmp_path / "config.toml").exists()
        # change theme via the select
        from textual.widgets import Select
        tid = next(k for k, f in screen.fields.items() if f.path == "appearance.theme")
        screen.query_one(f"#{tid}", Select).value = "shrk-light"
        await pilot.pause()
        assert app.theme == "shrk-light"
        await pilot.press("escape")
        await pilot.pause()
        assert not isinstance(app.screen, SettingsScreen)


async def test_slash_popup_and_help(tmp_path):
    from shrk.ui.dialogs import InfoDialog

    app = make_app(tmp_path)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.press("/", "h", "e")
        await pilot.pause()
        assert app.query_one("#popup").display
        await pilot.press("enter")
        await pilot.pause()
        assert isinstance(app.screen, InfoDialog)


async def test_usage_and_tuning_commands(tmp_path, monkeypatch):
    from types import SimpleNamespace

    app = make_app(tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        notes = []
        monkeypatch.setattr(app, "note", lambda text, *args: notes.append(str(text)))
        app.run_command("/model", "chatgpt:default")
        app.run_command("/effort", "medium")
        app.run_command("/speed", "fast")
        app.run_command("/speed", "unknown")
        provider = app.registry.get("chatgpt")
        argv = provider.build_argv("default", SimpleNamespace(cwd=str(tmp_path)), "thread")
        assert 'service_tier="priority"' in argv
        assert "model_reasoning_effort=medium" in argv
        app.run_command("/usage", "")
        await app.workers.wait_for_complete()
        assert any("Codex CLI unavailable" in line for line in notes)


async def test_settings_update_button_checks_on_demand(tmp_path, monkeypatch):
    from textual.widgets import Button
    from shrk import updater
    from shrk.ui.dialogs import ConfirmDialog

    app = make_app(tmp_path)

    async def latest():
        return updater.Release("0.2.0", "v0.2.0", "https://example.org/release", "")

    monkeypatch.setattr(updater, "latest_release", latest)
    monkeypatch.setattr(updater, "plan_update", lambda release: updater.Plan("pipx", ["pipx"]))
    async with app.run_test() as pilot:
        app.run_command("/settings", "general")
        await pilot.pause()
        app.screen.query_one("#check-update", Button).press()
        await pilot.pause()
        assert isinstance(app.screen, ConfirmDialog)


async def test_goal_command(tmp_path, monkeypatch):
    from shrk.commands import goal_prompt, parse

    assert parse("/goal fix the build") == ("/goal", "fix the build")
    app = make_app(tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        notes, turns = [], []
        monkeypatch.setattr(app, "note", lambda text, *args: notes.append(str(text)))
        monkeypatch.setattr(app, "run_turn", lambda text, shown=None: turns.append((text, shown)))
        app.run_command("/goal", "")
        assert notes and not turns  # no goal given -> usage hint, nothing sent
        app.run_command("/goal", "make the tests pass")
        assert turns == [(goal_prompt("make the tests pass"), "/goal make the tests pass")]
        assert turns[0][0].startswith("Goal: make the tests pass")
