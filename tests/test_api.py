import json

import httpx

from shrk.config import Config
from shrk.keystore import SecretStore
from shrk.providers import api as api_mod
from shrk.providers.api import AnthropicAPI, OpenAICompat
from shrk.providers.base import KIND_LOCAL, TextDelta, ToolCall, ToolResult, TurnContext, Usage
from shrk.session import Message, Session


def sse(*objs):
    return "".join(f"data: {json.dumps(o)}\n\n" for o in objs) + "data: [DONE]\n\n"


def patch_client(monkeypatch, handler):
    real = httpx.AsyncClient

    def factory(*a, **kw):
        kw["transport"] = httpx.MockTransport(handler)
        return real(*a, **kw)

    monkeypatch.setattr(api_mod.httpx, "AsyncClient", factory)


def ctx_for(tmp_path, prompt, allow=True):
    s = Session()
    s.add(Message("user", prompt))
    cfg = Config()
    cfg.set("agent.permission_mode", "ask")

    async def ask(tool, summary, args):
        return allow

    return TurnContext(cwd=str(tmp_path), config=cfg, keys=SecretStore(tmp_path / "k.toml", use_keyring=False),
                       session=s, ask_permission=ask)


async def collect(provider, ctx, model="m"):
    return [e async for e in provider.stream(ctx.session.messages[-1].content, model, ctx)]


async def test_openai_compat_tool_loop(tmp_path, monkeypatch):
    requests = []

    def handler(request: httpx.Request):
        body = json.loads(request.content)
        requests.append(body)
        if len(requests) == 1:
            return httpx.Response(200, text=sse(
                {"choices": [{"delta": {"content": "Let me write it. "}}]},
                {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "c1", "function": {"name": "write_file", "arguments": '{"path": "x.txt",'}}]}}]},
                {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": ' "content": "hi"}'}}]}}]},
            ))
        assert body["messages"][-1]["role"] == "tool"
        return httpx.Response(200, text=sse(
            {"choices": [{"delta": {"content": "Done."}}]},
            {"choices": [], "usage": {"prompt_tokens": 10, "completion_tokens": 3}},
        ))

    patch_client(monkeypatch, handler)
    p = OpenAICompat(Config(), SecretStore(tmp_path / "k.toml", use_keyring=False), key="local-test", name="test",
                     base_url="http://localhost:9/v1", kind=KIND_LOCAL)
    ctx = ctx_for(tmp_path, "write hi to x.txt")
    events = await collect(p, ctx)
    assert (tmp_path / "x.txt").read_text() == "hi"
    assert "".join(e.text for e in events if isinstance(e, TextDelta)) == "Let me write it. Done."
    assert any(isinstance(e, ToolCall) and e.name == "write_file" for e in events)
    assert any(isinstance(e, ToolResult) and e.ok for e in events)
    assert any(isinstance(e, Usage) and e.output_tokens == 3 for e in events)
    assert requests[0]["tools"]


async def test_denied_tool_is_reported_to_model(tmp_path, monkeypatch):
    calls = []

    def handler(request):
        body = json.loads(request.content)
        calls.append(body)
        if len(calls) == 1:
            return httpx.Response(200, text=sse({"choices": [{"delta": {"tool_calls": [
                {"index": 0, "id": "c1", "function": {"name": "bash", "arguments": '{"command": "rm -rf /tmp/nothing"}'}}]}}]}))
        assert "denied" in body["messages"][-1]["content"]
        return httpx.Response(200, text=sse({"choices": [{"delta": {"content": "ok"}}]}))

    patch_client(monkeypatch, handler)
    p = OpenAICompat(Config(), SecretStore(tmp_path / "k.toml", use_keyring=False), key="local-t", name="t",
                     base_url="http://localhost:9/v1", kind=KIND_LOCAL)
    events = await collect(p, ctx_for(tmp_path, "delete stuff", allow=False))
    assert any(isinstance(e, ToolResult) and not e.ok for e in events)


async def test_tools_unsupported_falls_back(tmp_path, monkeypatch):
    seen = []

    def handler(request):
        body = json.loads(request.content)
        seen.append("tools" in body)
        if "tools" in body:
            return httpx.Response(400, json={"error": {"message": "model does not support tools"}})
        return httpx.Response(200, text=sse({"choices": [{"delta": {"content": "plain"}}]}))

    patch_client(monkeypatch, handler)
    p = OpenAICompat(Config(), SecretStore(tmp_path / "k.toml", use_keyring=False), key="local-t", name="t",
                     base_url="http://localhost:9/v1", kind=KIND_LOCAL)
    events = await collect(p, ctx_for(tmp_path, "hi"))
    assert seen == [True, False]
    assert "plain" in "".join(e.text for e in events if isinstance(e, TextDelta))


async def test_anthropic_stream(tmp_path, monkeypatch):
    def handler(request):
        assert request.headers["x-api-key"] == "sk-ant-test"
        return httpx.Response(200, text=sse(
            {"type": "message_start", "message": {"usage": {"input_tokens": 5}}},
            {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
            {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "Hi!"}},
            {"type": "content_block_stop", "index": 0},
            {"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": 2}},
            {"type": "message_stop"},
        ))

    patch_client(monkeypatch, handler)
    keys = SecretStore(tmp_path / "k.toml", use_keyring=False)
    keys.set("anthropic", "sk-ant-test")
    p = AnthropicAPI(Config(), keys)
    ctx = ctx_for(tmp_path, "hello")
    events = await collect(p, ctx, "claude-sonnet-5-5")
    assert "".join(e.text for e in events if isinstance(e, TextDelta)) == "Hi!"
    assert any(isinstance(e, Usage) and e.input_tokens == 5 and e.output_tokens == 2 for e in events)
