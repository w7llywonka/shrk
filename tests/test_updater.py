import sys

from shrk import updater
from shrk.updater import Release, is_newer, parse_version, plan_update, short_notes


def test_version_order():
    assert parse_version("v0.1.0") == (0, 1, 0, 1)
    assert is_newer("0.2.0", "0.1.0")
    assert is_newer("v0.1.1", "0.1.0")
    assert is_newer("0.10.0", "0.9.9")
    assert not is_newer("0.1.0", "0.1.0")
    assert not is_newer("0.1.0", "0.2.0")
    assert is_newer("0.2.0", "0.2.0-rc1")  # final beats its rc
    assert not is_newer("0.2.0-rc1", "0.2.0")
    assert not is_newer("garbage", "0.1.0")


REL = Release("0.2.0", "v0.2.0", "https://github.com/w7llywonka/shrk/releases/tag/v0.2.0", "")


def fake_find(name):
    return f"/usr/bin/{name}"


def test_plan_windows_exe_uses_www(monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(updater.os, "name", "nt")
    plan = plan_update(REL, find=fake_find)
    script = plan.command[-1]
    assert "https://www.shrk.online/install.ps1" in script  # bare domain 308s, PS 5.1 can't follow
    assert "SHRK_VERSION='v0.2.0'" in script


def test_plan_linux_binary(monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(updater.os, "name", "posix")
    plan = plan_update(REL, find=fake_find)
    assert plan.command[:2] == ["bash", "-c"]
    assert "SHRK_INSTALL_METHOD=binary" in plan.command[2] and "SHRK_VERSION=v0.2.0" in plan.command[2]


def test_plan_local_folder_is_manual(monkeypatch):
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    monkeypatch.setattr(updater, "_direct_url", lambda: {"url": "file:///home/me/shrk", "dir_info": {}})
    monkeypatch.setattr(sys, "prefix", "/tmp/dev")
    plan = plan_update(REL, find=fake_find)
    assert plan.command is None and "/home/me/shrk" in plan.manual


def test_plan_pipx_git(monkeypatch):
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    monkeypatch.setattr(sys, "prefix", "/home/me/.local/share/pipx/venvs/shrk-cli")
    monkeypatch.setattr(updater, "_direct_url", lambda: {"url": "https://github.com/w7llywonka/shrk", "vcs_info": {"vcs": "git"}})
    plan = plan_update(REL, find=fake_find)
    assert plan.command == ["/usr/bin/pipx", "install", "--force", "git+https://github.com/w7llywonka/shrk@v0.2.0"]


def test_short_notes():
    notes = "## What's Changed\n* Add /update by @w7llywonka in https://github.com/x/y/pull/1\n\n**Full Changelog**: https://x"
    assert short_notes(notes) == "What's Changed\n* Add /update"


def test_local_pipx_install_can_upgrade_without_changing_checkout(monkeypatch):
    monkeypatch.setattr(sys, "prefix", "/home/me/.local/share/pipx/venvs/shrk-cli")
    direct = {"url": "file:///home/me/shrk", "dir_info": {}}
    monkeypatch.setattr(updater, "_direct_url", lambda: direct)
    assert plan_update(REL, find=fake_find).command == [
        "/usr/bin/pipx", "install", "--force", "git+https://github.com/w7llywonka/shrk@v0.2.0"
    ]
    direct["dir_info"]["editable"] = True
    assert plan_update(REL, find=fake_find).command is None
