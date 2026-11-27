import asyncio
import os
from pathlib import Path

import pytest

from shrk.config import Config
from shrk.commands import parse
from shrk.keystore import SecretStore, mask
from shrk.providers.registry import Registry
from shrk.session import Message, Session, render_transcript
from shrk.tools import BY_NAME, needs_permission


def test_config_roundtrip(tmp_path):
    path = tmp_path / "config.toml"
    c = Config.load(path)
    assert c.get("appearance.theme") == "shrk"
    c.set("appearance.theme", "nord")
    c.set("subscriptions.claude.models", ["opus"])
    c.save()
    c2 = Config.load(path)
    assert c2.get("appearance.theme") == "nord"
    assert c2.get("subscriptions.claude.models") == ["opus"]
    assert c2.get("subscriptions.chatgpt.binary") == "codex"  # defaults merged in


def test_config_bad_toml_is_backed_up(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text("this is = = not toml")
    c = Config.load(path)
    assert c.get("general.save_history") is True
    assert (tmp_path / "config.toml.broken").exists()


def test_replace_from_toml_validates():
    c = Config()
    with pytest.raises(Exception):
        c.replace_from_toml("[[[")
    c.replace_from_toml('[general]\ndefault_model = "chatgpt:default"\n')
    assert c.get("general.default_model") == "chatgpt:default"
    assert c.get("appearance.theme") == "shrk"


def test_parse_commands():
    assert parse("/model claude:opus") == ("/model", "claude:opus")
    assert parse("/quit") == ("/exit", "")
    assert parse("hello") is None
    assert parse("//not a command") is None


def test_session_native_tracking(tmp_path):
    s = Session()
    s.add(Message("user", "hi"))
    s.add(Message("assistant", "hello", "claude", "opus"))
    s.mark_seen("claude", "abc")
    s.add(Message("user", "q2"))
    s.add(Message("assistant", "a2", "chatgpt", "default"))
    s.add(Message("user", "back to claude"))
    native, unseen = s.unseen_by("claude", upto=len(s.messages) - 1)
    assert native == "abc"
    assert [m.content for m in unseen] == ["q2", "a2"]
    native, unseen = s.unseen_by("gemini", upto=len(s.messages) - 1)
    assert native is None and len(unseen) == 4
    assert "Assistant (chatgpt/default): a2" in render_transcript(unseen)
    path = s.save(tmp_path)
    s2 = Session.load(path)
    assert s2.native["claude"]["id"] == "abc" and len(s2.messages) == 5


def test_permissions_matrix():
    assert needs_permission("ask", "read") == "allow"
    assert needs_permission("ask", "write") == "ask"
    assert needs_permission("auto-edit", "write") == "allow"
    assert needs_permission("auto-edit", "exec") == "ask"
    assert needs_permission("read-only", "exec") == "deny"
    assert needs_permission("full-auto", "exec") == "allow"


def test_file_tools(tmp_path):
    run = lambda name, args: asyncio.run(BY_NAME[name].run(args, str(tmp_path)))
    run("write_file", {"path": "a/b.txt", "content": "one\ntwo\n"})
    assert "two" in run("read_file", {"path": "a/b.txt"})
    run("edit_file", {"path": "a/b.txt", "old_string": "two", "new_string": "three"})
    assert (tmp_path / "a/b.txt").read_text() == "one\nthree\n"
    assert str(Path("a/b.txt")) in run("list_files", {})  # native separators
    assert "b.txt:2" in run("search", {"pattern": "thr"})
    assert "[exit code 0]" in run("bash", {"command": "echo hi"})


def test_keystore_file_backend(tmp_path):
    ks = SecretStore(tmp_path / "secrets.toml", use_keyring=False)
    assert ks.get("openrouter") is None
    ks.set("openrouter", "sk-or-1234567890abcdef")
    assert ks.get("openrouter") == "sk-or-1234567890abcdef"
    assert ks.source("openrouter") == "file"
    if os.name != "nt":  # Windows has no POSIX modes
        assert oct((tmp_path / "secrets.toml").stat().st_mode & 0o777) == "0o600"
    assert mask("sk-or-1234567890abcdef").startswith("sk-o") and "••" in mask("sk-or-1234567890abcdef")
    ks.delete("openrouter")
    assert ks.get("openrouter") is None


def test_registry_resolve():
    reg = Registry(Config(), SecretStore(use_keyring=False))
    p, m = reg.resolve("claude:opus")
    assert p.key == "claude" and m == "opus"
    p, m = reg.resolve("local-ollama:llama3.2:latest")
    assert p.key == "local-ollama" and m == "llama3.2:latest"
    p, m = reg.resolve("sonnet")
    assert p.key == "claude"
    assert reg.resolve("nope:x") is None
    kinds = [p.kind for p in reg.ordered()]
    assert kinds == sorted(kinds, key=["subscription", "api", "local"].index)


def test_save_only_writes_changes(tmp_path):
    path = tmp_path / "config.toml"
    c = Config.load(path)
    c.set("appearance.compact", True)
    c.save()
    text = path.read_text()
    assert "compact = true" in text
    assert "logo" not in text and "default_model" not in text  # untouched defaults stay out
