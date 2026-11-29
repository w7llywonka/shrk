"""API-key and local providers, with a shared agent tool loop.

* AnthropicAPI   – Messages API (console.anthropic.com key)
* OpenAICompat   – any OpenAI-compatible /chat/completions endpoint; used for
                   OpenAI, Gemini (Google's OpenAI-compatible endpoint),
                   OpenRouter, Ollama, LM Studio, llama.cpp, vLLM, …
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any, AsyncIterator

import httpx

from ..clipboard import image_block_data
from ..tools import BY_NAME, needs_permission, tools_for
from .base import (
    KIND_API,
    KIND_LOCAL,
    Done,
    Error,
    Event,
    ModelInfo,
    Notice,
    Provider,
    Status,
    TextDelta,
    Thinking,
    ToolCall,
    ToolResult,
    TurnContext,
    Usage,
)
from .summaries import summarize_args

DEFAULT_SYSTEM = (
    "You are a capable assistant running inside shrk, a terminal app. "
    "The user's working directory is {cwd}. You can use the provided tools to read, "
    "search and edit files, run shell commands, and search or fetch the web when it helps. "
    "Answer in GitHub-flavoured Markdown. Be concise."
)


class ApiError(Exception):
    def __init__(self, status: int, body: str) -> None:
        self.status = status
        self.body = body
        super().__init__(f"HTTP {status}: {_error_text(body)}")


def _error_text(body: str) -> str:
    try:
        data = json.loads(body)
        if isinstance(data, list):  # Gemini wraps errors in a list
            return _error_text(json.dumps(data[0])) if data else body[:300]
        err = data.get("error", data) if isinstance(data, dict) else data
        if isinstance(err, dict):
            return str(err.get("message") or err)
        return str(err)
    except Exception:
        return body[:300]


async def _lines(resp: httpx.Response) -> AsyncIterator[str]:
    """Split on \n only. httpx's aiter_lines() uses str.splitlines(), which also
    breaks on U+2028/U+2029/U+0085 — characters JSON may carry unescaped —
    and would cut a data: line in two."""
    buf = ""
    async for chunk in resp.aiter_text():
        buf += chunk
        *lines, buf = buf.split("\n")
        for line in lines:
            yield line.removesuffix("\r")
    if buf:
        yield buf.removesuffix("\r")


async def sse_lines(resp: httpx.Response) -> AsyncIterator[dict[str, Any]]:
    async for line in _lines(resp):
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if not data or data == "[DONE]":
            continue
        try:
            yield json.loads(data)
        except json.JSONDecodeError:
            continue


@dataclass
class PendingCall:
    id: str
    name: str
    args_json: str = ""

    def args(self) -> dict[str, Any]:
        try:
            return json.loads(self.args_json or "{}")
        except json.JSONDecodeError:
            return {"_invalid_json": self.args_json}


@dataclass
class RoundResult:
    text: str = ""
    calls: list[PendingCall] = field(default_factory=list)
    raw_assistant: Any = None  # provider-native assistant message


class ApiProvider(Provider):
    kind = KIND_API
    timeout = httpx.Timeout(connect=15, read=300, write=60, pool=15)
    _model_cache: tuple[float, list[ModelInfo]] | None = None

    supports_tools = True
    tools: list = []

    # -- subclass hooks ------------------------------------------------------
    def initial_messages(self, ctx: TurnContext, system: str) -> list[Any]:
        raise NotImplementedError

    async def run_round(
        self, client: httpx.AsyncClient, state: list[Any], model: str, system: str, use_tools: bool, result: RoundResult
    ) -> AsyncIterator[Event]:
        raise NotImplementedError
        yield  # pragma: no cover

    def add_tool_results(self, state: list[Any], result: RoundResult, outputs: list[tuple[PendingCall, str, bool]]) -> None:
        raise NotImplementedError

    # -- shared loop ---------------------------------------------------------
    def system_prompt(self, ctx: TurnContext) -> str:
        base = DEFAULT_SYSTEM.format(cwd=ctx.cwd)
        return base + ("\n\n" + ctx.system_prompt if ctx.system_prompt else "")

    async def stream(self, prompt: str, model: str, ctx: TurnContext) -> AsyncIterator[Event]:
        system = self.system_prompt(ctx)
        self.tools = tools_for(ctx.config)
        state = self.initial_messages(ctx, system)
        mode = ctx.config.get("agent.permission_mode", "ask")
        use_tools = self.supports_tools
        max_rounds = int(ctx.config.get("general.max_tool_rounds", 25))
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            rounds = 0
            while True:
                rounds += 1
                result = RoundResult()
                try:
                    async for ev in self.run_round(client, state, model, system, use_tools, result):
                        yield ev
                except ApiError as exc:
                    if use_tools and exc.status in (400, 404, 422) and "tool" in exc.body.lower():
                        use_tools = False
                        yield Notice("This model doesn't support tools; continuing as plain chat.", "warning")
                        continue
                    yield Error(str(exc))
                    break
                except httpx.HTTPError as exc:
                    yield Error(f"{self.name}: {exc.__class__.__name__}: {exc}")
                    break
                if not result.calls:
                    break
                if rounds >= max_rounds:
                    yield Notice(f"Stopped after {max_rounds} tool rounds (see /settings → General).", "warning")
                    break
                outputs: list[tuple[PendingCall, str, bool]] = []
                for call in result.calls:
                    args = call.args()
                    summary = summarize_args(call.name, args)
                    yield ToolCall(call.id, call.name, summary, args)
                    output, ok = await self._execute(call, args, summary, mode, ctx)
                    yield ToolResult(call.id, output, ok)
                    outputs.append((call, output, ok))
                self.add_tool_results(state, result, outputs)
        yield Done()

    async def _execute(self, call: PendingCall, args: dict[str, Any], summary: str, mode: str, ctx: TurnContext) -> tuple[str, bool]:
        tool = BY_NAME.get(call.name)
        if tool is None:
            return f"Unknown tool {call.name}", False
        if "_invalid_json" in args:
            return "Arguments were not valid JSON", False
        decision = needs_permission(mode, tool.risk)
        if decision == "ask":
            decision = "allow" if await ctx.ask_permission(call.name, summary, args) else "deny"
        if decision == "deny":
            return "The user denied this tool call. Ask them or try a different approach.", False
        try:
            return await tool.run(args, ctx.cwd), True
        except Exception as exc:  # tool errors go back to the model
            return f"Error: {exc}", False

    # -- model listing -------------------------------------------------------
    async def fetch_models(self) -> list[ModelInfo]:  # pragma: no cover - overridden
        return []

    async def list_models(self) -> list[ModelInfo]:
        if self._model_cache and time.time() - self._model_cache[0] < 600:
            return self._model_cache[1]
        try:
            models = await self.fetch_models()
        except (httpx.HTTPError, ApiError, ValueError, KeyError):
            models = []
        self._model_cache = (time.time(), models)
        return models


# ====================================================================== Anthropic


class AnthropicAPI(ApiProvider):
    key = "anthropic"
    name = "Anthropic API"
    color = "#D97757"
    icon = "✻"

    @property
    def base_url(self) -> str:
        return self.config.get("api.anthropic.base_url", "https://api.anthropic.com").rstrip("/")

    @property
    def enabled(self) -> bool:
        return bool(self.config.get("api.anthropic.enabled", True))

    def headers(self) -> dict[str, str]:
        return {
            "x-api-key": self.keys.get("anthropic") or "",
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }

    async def status(self) -> Status:
        if not self.keys.get("anthropic"):
            return Status(False, "no API key", "/key anthropic")
        return Status(True, f"key from {self.keys.source('anthropic')}")

    async def fetch_models(self) -> list[ModelInfo]:
        if not self.keys.get("anthropic"):
            return []
        async with httpx.AsyncClient(timeout=10) as c:
            r = await c.get(f"{self.base_url}/v1/models?limit=100", headers=self.headers())
            r.raise_for_status()
            return [ModelInfo(self.key, m["id"], m.get("display_name", m["id"])) for m in r.json().get("data", [])]

    def initial_messages(self, ctx: TurnContext, system: str) -> list[Any]:
        msgs: list[dict[str, Any]] = []
        for m in ctx.session.messages:
            role = "user" if m.role == "user" else "assistant"
            if not m.content:
                continue
            blocks = []
            for path in m.images if role == "user" else []:
                if data := image_block_data(path):
                    blocks.append({"type": "image", "source": {"type": "base64", "media_type": data[0], "data": data[1]}})
            if blocks:
                blocks.append({"type": "text", "text": m.content})
                msgs.append({"role": role, "content": blocks})
            elif msgs and msgs[-1]["role"] == role and isinstance(msgs[-1]["content"], str):
                msgs[-1]["content"] += "\n\n" + m.content
            else:
                msgs.append({"role": role, "content": m.content})
        return msgs

    async def run_round(self, client, state, model, system, use_tools, result) -> AsyncIterator[Event]:
        body: dict[str, Any] = {
            "model": model,
            "max_tokens": int(self.config.get("api.anthropic.max_tokens", 8192)),
            "system": system,
            "messages": state,
            "stream": True,
        }
        if use_tools:
            body["tools"] = [t.anthropic_schema() for t in self.tools]
        blocks: dict[int, dict[str, Any]] = {}
        usage = Usage()
        async with client.stream("POST", f"{self.base_url}/v1/messages", headers=self.headers(), json=body) as r:
            if r.status_code >= 400:
                raise ApiError(r.status_code, (await r.aread()).decode(errors="replace"))
            async for ev in sse_lines(r):
                t = ev.get("type")
                if t == "message_start":
                    u = ev.get("message", {}).get("usage", {})
                    usage.input_tokens = int(u.get("input_tokens", 0)) + int(u.get("cache_read_input_tokens", 0) or 0)
                elif t == "content_block_start":
                    blocks[ev["index"]] = dict(ev["content_block"])
                    if blocks[ev["index"]].get("type") == "tool_use":
                        blocks[ev["index"]]["_json"] = ""
                elif t == "content_block_delta":
                    d = ev.get("delta", {})
                    b = blocks.setdefault(ev["index"], {"type": "text", "text": ""})
                    if d.get("type") == "text_delta":
                        b["text"] = b.get("text", "") + d["text"]
                        yield TextDelta(d["text"])
                    elif d.get("type") == "thinking_delta":
                        b["thinking"] = b.get("thinking", "") + d["thinking"]
                        yield Thinking(d["thinking"])
                    elif d.get("type") == "signature_delta":
                        b["signature"] = b.get("signature", "") + d.get("signature", "")
                    elif d.get("type") == "input_json_delta":
                        b["_json"] = b.get("_json", "") + d.get("partial_json", "")
                elif t == "message_delta":
                    usage.output_tokens = int(ev.get("usage", {}).get("output_tokens", 0))
                elif t == "error":
                    raise ApiError(500, json.dumps(ev))
        content = []
        for i in sorted(blocks):
            b = blocks[i]
            if b.get("type") == "tool_use":
                call = PendingCall(b["id"], b["name"], b.pop("_json", "") or "{}")
                b["input"] = call.args()
                result.calls.append(call)
            if b.get("type") == "text":
                result.text += b.get("text", "")
            content.append(b)
        result.raw_assistant = {"role": "assistant", "content": content or [{"type": "text", "text": ""}]}
        yield usage

    def add_tool_results(self, state, result, outputs) -> None:
        state.append(result.raw_assistant)
        state.append(
            {
                "role": "user",
                "content": [
                    {"type": "tool_result", "tool_use_id": c.id, "content": out, "is_error": not ok}
                    for c, out, ok in outputs
                ],
            }
        )


# ================================================================ OpenAI-compatible


class OpenAICompat(ApiProvider):
    """Generic OpenAI-compatible chat completions provider."""

    key_name = ""  # SecretStore key (empty: no key needed)
    model_filter: tuple[str, ...] = ()
    include_usage = True

    def __init__(self, config, keys, *, key: str, name: str, base_url_path: str = "", base_url: str = "",
                 key_name: str = "", color: str = "#888888", icon: str = "●", kind: str = KIND_API,
                 model_filter: tuple[str, ...] = (), supports_tools: bool = True, include_usage: bool = True,
                 extra_headers: dict[str, str] | None = None, api_key: str = "") -> None:
        super().__init__(config, keys)
        self.key = key
        self.name = name
        self._base_url_path = base_url_path
        self._base_url = base_url
        self.key_name = key_name
        self.color = color
        self.icon = icon
        self.kind = kind
        self.model_filter = model_filter
        self.supports_tools = supports_tools
        self.include_usage = include_usage
        self.extra_headers = extra_headers or {}
        self._api_key = api_key
        self._model_cache = None
        self.vision: dict[str, bool] = {}  # model id -> reads images, when the catalogue says

    @property
    def base_url(self) -> str:
        if self._base_url_path:
            return str(self.config.get(self._base_url_path, self._base_url)).rstrip("/")
        return self._base_url.rstrip("/")

    @property
    def enabled(self) -> bool:
        if self._base_url_path.startswith("api."):
            section = self._base_url_path.rsplit(".", 1)[0]
            return bool(self.config.get(f"{section}.enabled", True))
        return True

    def api_key(self) -> str:
        if self.key_name:
            return self.keys.get(self.key_name) or ""
        return self._api_key

    def headers(self) -> dict[str, str]:
        h = {"content-type": "application/json", **self.extra_headers}
        if self.api_key():
            h["authorization"] = f"Bearer {self.api_key()}"
        return h

    async def status(self) -> Status:
        if self.kind == KIND_LOCAL:
            try:
                async with httpx.AsyncClient(timeout=2) as c:
                    r = await c.get(f"{self.base_url}/models", headers=self.headers())
                    r.raise_for_status()
                    n = len(r.json().get("data", []))
                return Status(n > 0, f"running · {n} model{'s' if n != 1 else ''}", "" if n else "/import")
            except (httpx.HTTPError, ValueError):
                return Status(False, f"not reachable at {self.base_url}", "start the server or /settings → Local")
        if self.key_name and not self.api_key():
            return Status(False, "no API key", f"/key {self.key_name}")
        return Status(True, f"key from {self.keys.source(self.key_name)}" if self.key_name else "ready")

    async def fetch_models(self) -> list[ModelInfo]:
        if self.key_name and not self.api_key():
            return []  # not set up: list nothing
        async with httpx.AsyncClient(timeout=10 if self.kind != KIND_LOCAL else 3) as c:
            r = await c.get(f"{self.base_url}/models", headers=self.headers())
            r.raise_for_status()
            data = r.json().get("data", [])
        out = []
        for m in data:
            mid = str(m.get("id", ""))
            if mid.startswith("models/"):
                mid = mid[len("models/"):]
            if self.model_filter and not mid.startswith(self.model_filter):
                continue
            if any(x in mid for x in ("embedding", "tts", "whisper", "dall-e", "image", "moderation", "audio", "realtime", "transcribe", "aqa")):
                continue
            note = ""
            pricing = m.get("pricing")
            if isinstance(pricing, dict):
                try:
                    p_in = float(pricing.get("prompt", 0)) * 1e6
                    p_out = float(pricing.get("completion", 0)) * 1e6
                    note = "free" if p_in == 0 and p_out == 0 else f"${p_in:.2f}/${p_out:.2f} per M"
                except (TypeError, ValueError):
                    pass
            modalities = (m.get("architecture") or {}).get("input_modalities")
            if isinstance(modalities, list):
                self.vision[mid] = "image" in modalities
            out.append(ModelInfo(self.key, mid, m.get("name") or mid, note))
        favorites = self.config.get(f"api.{self.key}.favorites", []) or []
        out.sort(key=lambda mi: (mi.id not in favorites, mi.id))
        return out

    def initial_messages(self, ctx: TurnContext, system: str) -> list[Any]:
        msgs: list[dict[str, Any]] = [{"role": "system", "content": system}]
        for m in ctx.session.messages:
            if not m.content:
                continue
            parts = []
            for path in m.images if m.role == "user" else []:
                if data := image_block_data(path):
                    parts.append({"type": "image_url", "image_url": {"url": f"data:{data[0]};base64,{data[1]}"}})
            if parts:
                msgs.append({"role": "user", "content": [*parts, {"type": "text", "text": m.content}]})
            else:
                msgs.append({"role": "user" if m.role == "user" else "assistant", "content": m.content})
        return msgs

    async def run_round(self, client, state, model, system, use_tools, result) -> AsyncIterator[Event]:
        body: dict[str, Any] = {"model": model, "messages": state, "stream": True}
        if self.include_usage:
            body["stream_options"] = {"include_usage": True}
        if use_tools:
            body["tools"] = [t.openai_schema() for t in self.tools]
        calls: dict[int, PendingCall] = {}
        usage = Usage(billed=self.kind != KIND_LOCAL)
        async with client.stream("POST", f"{self.base_url}/chat/completions", headers=self.headers(), json=body) as r:
            if r.status_code >= 400:
                raise ApiError(r.status_code, (await r.aread()).decode(errors="replace"))
            async for ev in sse_lines(r):
                if "error" in ev:
                    raise ApiError(500, json.dumps(ev))
                u = ev.get("usage")
                if u:
                    usage.input_tokens = int(u.get("prompt_tokens", 0) or 0)
                    usage.output_tokens = int(u.get("completion_tokens", 0) or 0)
                    if u.get("cost") is not None:
                        usage.cost_usd = float(u["cost"])
                for choice in ev.get("choices") or []:
                    delta = choice.get("delta") or {}
                    reasoning = delta.get("reasoning") or delta.get("reasoning_content")
                    if reasoning:
                        yield Thinking(reasoning)
                    if delta.get("content"):
                        result.text += delta["content"]
                        yield TextDelta(delta["content"])
                    for tc in delta.get("tool_calls") or []:
                        idx = tc.get("index", len(calls))
                        fn = tc.get("function") or {}
                        if idx not in calls:
                            calls[idx] = PendingCall(tc.get("id") or f"call_{idx}", fn.get("name", ""))
                        pc = calls[idx]
                        if tc.get("id"):
                            pc.id = tc["id"]
                        if fn.get("name"):
                            pc.name = fn["name"]
                        if fn.get("arguments"):
                            pc.args_json += fn["arguments"]
        result.calls = [calls[i] for i in sorted(calls)]
        msg: dict[str, Any] = {"role": "assistant", "content": result.text or None}
        if result.calls:
            msg["tool_calls"] = [
                {"id": c.id, "type": "function", "function": {"name": c.name, "arguments": c.args_json or "{}"}}
                for c in result.calls
            ]
        result.raw_assistant = msg
        yield usage

    def add_tool_results(self, state, result, outputs) -> None:
        state.append(result.raw_assistant)
        for call, out, _ok in outputs:
            state.append({"role": "tool", "tool_call_id": call.id, "content": out})
