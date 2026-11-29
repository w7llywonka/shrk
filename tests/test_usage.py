import httpx

from shrk.usage import openrouter_balance


async def test_openrouter_key_and_account_balances(monkeypatch):
    def respond(request):
        assert request.headers["authorization"] == "Bearer test"
        data = {"total_credits": 15, "total_usage": 4.5} if request.url.path.endswith("/credits") else {"limit_remaining": 0}
        return httpx.Response(200, json={"data": data})

    client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: client(transport=httpx.MockTransport(respond), **kw))
    result = await openrouter_balance("https://openrouter.ai/api/v1", "test")
    assert "$10.50 account balance" in result
    assert "$0.00 left on key limit" in result


async def test_codex_reads_account_quota_without_a_model_turn(tmp_path, monkeypatch):
    import sys

    from shrk import usage

    server = tmp_path / "server.py"
    server.write_text(
        "import json, sys\n"
        "def read(): return json.loads(sys.stdin.readline())\n"
        "assert read()['method'] == 'initialize'\n"
        "print(json.dumps({'id': 1, 'result': {}}), flush=True)\n"
        "assert read()['method'] == 'initialized'\n"
        "assert read()['method'] == 'account/rateLimits/read'\n"
        "quota = {'primary': {'windowDurationMins': 300, 'usedPercent': 0}}\n"
        "print(json.dumps({'id': 2, 'result': {'rateLimits': quota}}), flush=True)\n"
    )
    monkeypatch.setattr(usage.oscompat, "resolve_command", lambda argv: [sys.executable, str(server)])
    assert await usage.codex_usage("codex") == "Codex 5h · 0% used"


async def test_claude_reads_quota_with_the_claude_code_sign_in(tmp_path, monkeypatch):
    import json
    import time

    from shrk import usage
    from shrk.providers.claude_sub import window_label

    creds = tmp_path / ".credentials.json"
    creds.write_text(json.dumps({"claudeAiOauth": {"accessToken": "tok", "expiresAt": (time.time() + 600) * 1000}}))
    assert await usage.claude_token(env={"CLAUDE_CONFIG_DIR": str(tmp_path)}) == "tok"

    creds.write_text(json.dumps({"claudeAiOauth": {"accessToken": "tok", "expiresAt": 1000}}))
    assert await usage.claude_token(env={"CLAUDE_CONFIG_DIR": str(tmp_path)}) is None

    def respond(request):
        assert request.headers["authorization"] == "Bearer tok"
        assert request.headers["anthropic-beta"] == "oauth-2025-04-20"
        return httpx.Response(200, json={
            "five_hour": {"utilization": 3.0, "resets_at": "2026-11-29T12:00:00+00:00"},
            "seven_day": {"utilization": 7.0, "resets_at": "2026-12-02T23:00:00+00:00"},
            "seven_day_opus": None,
            "extra_usage": {"is_enabled": False, "utilization": None},
        })

    client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: client(transport=httpx.MockTransport(respond), **kw))
    monkeypatch.setattr(usage, "_claude_cache", {"at": 0.0, "readings": None})
    assert await usage.claude_windows("tok") == [("five_hour", 3.0), ("seven_day", 7.0)]
    calls = []
    monkeypatch.setattr(usage, "_fetch_claude_windows", lambda t: calls.append(t))
    assert await usage.claude_windows("tok") == [("five_hour", 3.0), ("seven_day", 7.0)]
    assert calls == []  # served from the cache, not re-polled
    assert [window_label(n) for n in ("five_hour", "seven_day", "seven_day_opus", "seven_day_sonnet")] == [
        "5h", "7d", "7d opus", "7d sonnet"]
