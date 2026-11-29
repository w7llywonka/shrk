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
