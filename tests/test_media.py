"""Web tools, image attachments and the usage graphics."""

import base64
import json
import time
from types import SimpleNamespace

import httpx

from shrk import clipboard, usage
from shrk.config import Config
from shrk.providers.api import AnthropicAPI, OpenAICompat
from shrk.providers.base import latest_images
from shrk.providers.vision import can_read_images
from shrk.session import Message, Session, render_transcript
from shrk.tools import tools_for, web
from shrk.ui.panels import token_graph, usage_meters

PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 16


# ---------------------------------------------------------------- web
def test_web_search_results_are_parsed():
    html = (
        '<div class="result"><a rel="nofollow" class="result__a" '
        'href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.org%2Fa&amp;rut=x">Example <b>A</b></a>'
        '<a class="result__snippet" href="x">About   A</a></div>'
        '<div class="result"><a class="result__a" href="https://example.org/b">B</a></div>'
    )
    results = web.parse_results(html)
    assert results[0] == {"title": "Example A", "url": "https://example.org/a", "snippet": "About A"}
    assert results[1]["url"] == "https://example.org/b"


def test_html_to_text_drops_scripts_and_keeps_title():
    title, text = web.html_to_text("<html><head><title>Hi</title></head><body><script>x()</script><p>One</p><p>Two</p></body></html>")
    assert title == "Hi"
    assert text == "One\n\nTwo"


def test_fetch_refuses_private_addresses():
    for url in ("http://127.0.0.1:8080/", "http://localhost/", "file:///etc/passwd"):
        try:
            web._check_public(url)
        except ValueError:
            continue
        raise AssertionError(f"{url} should be refused")


async def test_web_fetch_returns_page_text(monkeypatch):
    def handler(request):
        return httpx.Response(200, headers={"content-type": "text/html"}, text="<title>T</title><p>hello</p>")

    real = httpx.AsyncClient
    monkeypatch.setattr(web.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    monkeypatch.setattr(web, "_check_public", lambda url: None)
    out = await web.web_fetch({"url": "https://example.org/"}, ".")
    assert "# T" in out and "hello" in out


def test_web_search_can_be_switched_off(tmp_path):
    cfg = Config(path=tmp_path / "c.toml")
    assert {"web_search", "web_fetch"} <= {t.name for t in tools_for(cfg)}
    cfg.set("general.web_search", False)
    assert not {"web_search", "web_fetch"} & {t.name for t in tools_for(cfg)}


# ---------------------------------------------------------------- images
def test_vision_capability():
    assert can_read_images("claude", "sonnet")
    assert can_read_images("openai", "gpt-4o-mini")
    assert not can_read_images("openai", "gpt-3.5-turbo")
    assert can_read_images("local-ollama", "llava:13b")
    assert not can_read_images("local-ollama", "llama3:8b")
    assert can_read_images("openrouter", "some/model", {"some/model": True})
    assert not can_read_images("openrouter", "anthropic/claude-x", {"anthropic/claude-x": False})


def test_attach_file_copies_into_attachments(tmp_path):
    (tmp_path / "shot.png").write_bytes(PNG)
    path, why = clipboard.attach_file("shot.png", str(tmp_path), tmp_path / "store")
    assert why == "" and path.parent == tmp_path / "store" and path.read_bytes() == PNG
    assert clipboard.attach_file("notes.txt", str(tmp_path))[0] is None
    assert clipboard.attach_file("missing.png", str(tmp_path))[0] is None


def _ctx_with_image(tmp_path):
    img = tmp_path / "a.png"
    img.write_bytes(PNG)
    session = Session()
    session.add(Message("user", "what is this?", images=[str(img)]))
    ctx = SimpleNamespace(session=session, config=Config(path=tmp_path / "c.toml"), cwd=str(tmp_path), system_prompt="")
    return ctx, img


def test_anthropic_gets_image_blocks(tmp_path):
    ctx, _ = _ctx_with_image(tmp_path)
    msgs = AnthropicAPI(ctx.config, None).initial_messages(ctx, "")
    blocks = msgs[0]["content"]
    assert blocks[0]["type"] == "image" and blocks[0]["source"]["data"] == base64.b64encode(PNG).decode()
    assert blocks[-1] == {"type": "text", "text": "what is this?"}


def test_openai_compat_gets_image_url(tmp_path):
    ctx, _ = _ctx_with_image(tmp_path)
    provider = OpenAICompat(ctx.config, None, key="openai", name="OpenAI", base_url="http://x")
    msgs = provider.initial_messages(ctx, "sys")
    part = msgs[1]["content"][0]
    assert part["type"] == "image_url" and part["image_url"]["url"].startswith("data:image/png;base64,")


def test_missing_image_file_is_skipped(tmp_path):
    ctx, img = _ctx_with_image(tmp_path)
    img.unlink()
    msgs = AnthropicAPI(ctx.config, None).initial_messages(ctx, "")
    assert msgs == [{"role": "user", "content": "what is this?"}]


def test_images_survive_save_and_load_and_reach_other_models(tmp_path):
    ctx, img = _ctx_with_image(tmp_path)
    path = ctx.session.save(tmp_path)
    loaded = Session.load(path)
    assert loaded.messages[0].images == [str(img)]
    assert "[attached image: a.png]" in render_transcript(loaded.messages)
    assert latest_images(SimpleNamespace(session=loaded)) == [str(img)]
    assert latest_images(SimpleNamespace(cwd=".")) == []


def test_subscription_argv_carries_images_and_web_search(tmp_path):
    from shrk.keystore import SecretStore
    from shrk.providers.claude_sub import ClaudeSubscription
    from shrk.providers.codex_sub import ChatGPTSubscription

    ctx, img = _ctx_with_image(tmp_path)
    keys = SecretStore(tmp_path / "k.toml", use_keyring=False)
    claude = ClaudeSubscription(ctx.config, keys).build_argv("sonnet", None, ctx)
    assert "WebSearch,WebFetch" in claude and str(img.parent) in claude
    codex = ChatGPTSubscription(ctx.config, keys).build_argv("default", ctx, None)
    assert f"--image={img}" in codex and 'web_search="live"' in codex
    ctx.config.set("general.web_search", False)
    assert "WebSearch,WebFetch" not in ClaudeSubscription(ctx.config, keys).build_argv("sonnet", None, ctx)


# ---------------------------------------------------------------- usage graphics
def test_graph_rows_scale_to_peak():
    assert usage.graph_rows([0, 4, 8], 2) == ["  █", " ██"]
    assert usage.graph_rows([0, 0], 3) == ["  ", "  ", "  "]
    assert usage.graph_rows([1, 1000], 1)[0][0] != " "  # tiny non-zero values stay visible


def test_meter_fills_proportionally():
    assert usage.meter(0, 4) == "░░░░"
    assert usage.meter(1, 4) == "████"
    assert usage.meter(0.5, 4) == "██░░"
    assert usage.meter(7, 4) == "████" and usage.meter(-1, 4) == "░░░░"


def test_token_log_roundtrip_and_daily_totals(tmp_path):
    log = tmp_path / "usage.jsonl"
    now = time.time()
    usage.log_turn("claude", "sonnet", 100, 50, ts=now, path=log)
    usage.log_turn("chatgpt", "gpt", 10, 5, ts=now - 86400, path=log)
    usage.log_turn("claude", "sonnet", 0, 0, ts=now, path=log)  # nothing to record
    log.write_text(log.read_text() + "not json\n")
    rows = usage.read_log(log)
    assert len(rows) == 2
    days = usage.daily_totals(rows, 3, now)
    assert [d["total"] for d in days] == [0, 15, 150]
    assert days[-1]["by_provider"] == {"claude": 150}
    assert usage.read_log(tmp_path / "missing.jsonl") == []


def test_side_panels_render():
    now = time.time()
    rows = [{"ts": now, "provider": "claude", "in": 1200, "out": 300}, {"ts": now - 86400, "provider": "chatgpt", "in": 5, "out": 5}]
    left = token_graph(rows, {"claude": "#d97757"}, {"claude": "Claude", "chatgpt": "ChatGPT"}, now).plain
    assert "TOKENS" in left and "All time" in left and "1.5k" in left and "ChatGPT" in left
    assert "No usage recorded yet" in token_graph([], {}, {}).plain
    right = usage_meters([("Claude", "#d97757", [("5h", 0.62), ("7d", 0.1)], "")], [("Claude", "#d97757", 900)]).plain
    assert "62%" in right and "10%" in right and "THIS CHAT" in right and "900" in right
    assert "Sign in" in usage_meters([], []).plain
    for line in (left + "\n" + right).splitlines():
        assert len(line) <= 30
