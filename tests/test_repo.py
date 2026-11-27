"""/repo: parsing repo names and connecting a repo to the chat."""

from shrk import github
from shrk.config import Config


def test_parse_repo_forms():
    assert github.parse_repo("w7llywonka/shrk") == "w7llywonka/shrk"
    assert github.parse_repo("https://github.com/w7llywonka/shrk") == "w7llywonka/shrk"
    assert github.parse_repo("https://github.com/w7llywonka/shrk.git") == "w7llywonka/shrk"
    assert github.parse_repo("git@github.com:w7llywonka/shrk.git") == "w7llywonka/shrk"
    assert github.parse_repo("not a repo") is None
    assert github.parse_repo("a/b/c") is None


async def test_repo_links_and_unlinks(tmp_path, monkeypatch):
    from shrk.app import build_app

    checkout = tmp_path / "checkout"
    checkout.mkdir()

    async def fake_checkout(repo, cwd, repos_dir=""):
        return str(checkout), "cloned (test)"

    monkeypatch.setattr(github, "ensure_checkout", fake_checkout)
    cfg = Config(path=tmp_path / "config.toml")
    cfg.set("general.save_history", False)
    for k in ("claude", "chatgpt", "gemini"):
        cfg.set(f"subscriptions.{k}.binary", "/nonexistent/" + k)
    cfg.set("local.endpoints", [])
    for k in ("anthropic", "openai", "gemini", "openrouter"):
        cfg.set(f"api.{k}.enabled", False)
    app = build_app(cfg, str(tmp_path), "claude:claude-sonnet-5-5")
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        app.query_one("#prompt").value = "/repo https://github.com/someone/project"
        await pilot.press("enter")
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert app.session.repo == "someone/project"
        assert app.cwd == str(checkout)
        assert "someone/project" in app._system_prompt()

        app.query_one("#prompt").value = "/repo off"
        await pilot.press("enter")
        await pilot.pause()
        assert app.session.repo == ""
        assert app.cwd == str(tmp_path)
