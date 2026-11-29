"""Claude subscription (Pro / Max) through the official Claude Code CLI.

Runs `claude -p --output-format stream-json`, which signs in with your
claude.ai account. Conversation continuity uses `--resume <session_id>`.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, AsyncIterator

from ..config import DEFAULTS
from ..session import render_transcript
from .base import (
    ModelResolved,
    Done,
    Error,
    Event,
    ModelInfo,
    NativeSession,
    Notice,
    Status,
    TextDelta,
    Thinking,
    ToolCall,
    ToolResult,
    TurnContext,
    Usage,
    latest_images,
)
from .cli_engine import CliProvider, JsonLineProcess, run_capture
from .summaries import flatten_output, summarize_args

MODEL_NOTES = {
    "fable": "most capable",
    "opus": "deep reasoning",
    "sonnet": "fast + smart",
    "haiku": "fastest",
}

OLD_ALIAS_DEFAULT = ["fable", "opus", "sonnet", "haiku"]


def pretty_name(model_id: str) -> str:
    """claude-opus-5-5 -> Opus 5.5, claude-fable-5-2 -> Fable 5.2."""
    m = re.match(r"claude-([a-z]+)-(\d+)(?:-(\d{1,2}))?(?:-\d{8})?(\[1m\])?$", model_id)
    if not m:
        return model_id.capitalize() if model_id.isalpha() else model_id
    family, major, minor, big = m.groups()
    name = f"{family.capitalize()} {major}" + (f".{minor}" if minor else "")
    return name + (" (1M context)" if big else "")


def family_of(model_id: str) -> str:
    for fam in MODEL_NOTES:
        if fam in model_id:
            return fam
    return ""


def window_label(name: str) -> str:
    """'five_hour' -> '5h', 'seven_day_opus' -> '7d opus', 'seven_day_sonnet' -> '7d sonnet'."""
    short = {"five_hour": "5h", "seven_day": "7d", "hour": "1h", "day": "1d"}
    for base in sorted(short, key=len, reverse=True):
        if name == base:
            return short[base]
        if name.startswith(base + "_"):
            return f"{short[base]} {name[len(base) + 1:].replace('_', ' ')}"
    return name.replace("_", " ")


class ClaudeSubscription(CliProvider):
    key = "claude"

    def __init__(self, config, keys) -> None:
        super().__init__(config, keys)
        self.windows: dict[str, float] = {}  # quota label -> fraction used, from rate_limit_event
    name = "Claude"
    section = "claude"
    color = "#D97757"
    icon = "✻"
    install_hint = "curl -fsSL https://claude.ai/install.sh | bash"
    login_argv = ["auth", "login"]

    def logout_command(self) -> list[str] | None:
        b = self.binary
        return [b, "auth", "logout"] if b else None

    async def status(self) -> Status:
        binary = self.binary
        if not binary:
            return Status(False, "Claude Code not installed", self.install_hint)
        code, out, _ = await run_capture([binary, "auth", "status", "--json"], timeout=15)
        try:
            info = json.loads(out)
        except json.JSONDecodeError:
            return Status(code == 0, "installed (status unknown)")
        if not info.get("loggedIn"):
            return Status(False, "not signed in", "/login claude")
        plan = info.get("subscriptionType") or info.get("authMethod") or "signed in"
        return Status(True, f"signed in · {plan}")

    async def list_models(self) -> list[ModelInfo]:
        models = list(self.cfg("models", []) or [])
        if models == OLD_ALIAS_DEFAULT:  # settings saved before exact ids were the default
            models = list(DEFAULTS["subscriptions"]["claude"]["models"])
        out = []
        for m in models:
            fam = family_of(m)
            out.append(ModelInfo(self.key, m, pretty_name(m), MODEL_NOTES.get(fam, "")))
        return out

    def build_argv(self, model: str, resume: str | None, ctx: TurnContext) -> list[str]:
        argv = [
            self.binary or "claude",
            "-p",
            "--output-format",
            "stream-json",
            "--verbose",
            "--include-partial-messages",
            "--permission-mode",
            self.cfg("permission_mode", "acceptEdits"),
        ]
        if model and model != "default":
            argv += ["--model", model]
        effort = self.cfg("reasoning_effort", "default")
        if effort != "default":
            argv += ["--effort", effort]
        if self.config.get("general.web_search", True):
            argv += ["--allowedTools", "WebSearch,WebFetch"]
        if images := latest_images(ctx):
            argv += ["--add-dir", str(Path(images[0]).parent)]
        if resume:
            argv += ["--resume", resume]
        if ctx.system_prompt:
            argv += ["--append-system-prompt", ctx.system_prompt]
        return argv + self.extra_args()

    async def stream(self, prompt: str, model: str, ctx: TurnContext) -> AsyncIterator[Event]:
        native_id, unseen = ctx.session.unseen_by(self.key, upto=len(ctx.session.messages) - 1)
        if ctx.config.get("general.carry_context_on_switch", True) and unseen:
            prompt = render_transcript(unseen, "Earlier conversation with other models") + "\n\n" + prompt
        images = latest_images(ctx)
        if images:
            prompt += "\n\nThe user attached these images. Look at them with the Read tool:\n" + "\n".join(images)
        proc = JsonLineProcess(self.build_argv(model, native_id, ctx), cwd=ctx.cwd, stdin_text=prompt)
        parser = ClaudeStreamParser()
        async for obj in proc:
            if obj.get("type") == "rate_limit_event":
                info = obj.get("rate_limit_info") or {}
                used = info.get("utilization")
                value = f"{used:.0%} used" if isinstance(used, (float, int)) else info.get("status", "unknown")
                windows = info.get("unifiedWindows") or {}
                readings = [
                    f"{name} {window['utilization']:.0%} used"
                    for name, window in windows.items()
                    if isinstance(window, dict) and isinstance(window.get("utilization"), (int, float))
                ] if isinstance(windows, dict) else []
                summary = ", ".join(readings) or f"{info.get('rateLimitType', 'quota')} · {value}"
                self.last_quota = f"Last reported {summary}"
                if isinstance(windows, dict):
                    for name, window in windows.items():
                        if isinstance(window, dict) and isinstance(window.get("utilization"), (int, float)):
                            self.windows[window_label(name)] = float(window["utilization"])
                if isinstance(used, (float, int)):
                    self.windows[window_label(info.get("rateLimitType") or "quota")] = float(used)
            for event in parser.feed(obj):
                yield event
        if not parser.finished:
            err = proc.stderr.strip().splitlines()
            msg = err[-1] if err else f"claude exited with code {proc.returncode}"
            if native_id and "No conversation found" in proc.stderr:
                ctx.session.native.pop(self.key, None)
                msg += " (lost the old Claude session; send again to start fresh)"
            yield Error(msg)
        yield Done()


class ClaudeStreamParser:
    """Turns Claude Code stream-json objects into UI events."""

    def __init__(self) -> None:
        self.finished = False
        self.saw_delta = False

    def feed(self, obj: dict[str, Any]) -> list[Event]:
        t = obj.get("type")
        out: list[Event] = []
        if obj.get("parent_tool_use_id"):
            return out  # subagent chatter; the tool call itself is shown
        if t == "system" and obj.get("subtype") == "init":
            if obj.get("session_id"):
                out.append(NativeSession(obj["session_id"]))
            if obj.get("model"):
                out.append(ModelResolved(str(obj["model"])))
        elif t == "stream_event":
            ev = obj.get("event", {})
            if ev.get("type") == "content_block_delta":
                delta = ev.get("delta", {})
                if delta.get("type") == "text_delta":
                    self.saw_delta = True
                    out.append(TextDelta(delta.get("text", "")))
                elif delta.get("type") == "thinking_delta":
                    out.append(Thinking(delta.get("thinking", "")))
            elif ev.get("type") == "message_start":
                if self.saw_delta:
                    out.append(TextDelta("\n\n"))
        elif t == "assistant":
            for block in obj.get("message", {}).get("content", []) or []:
                if block.get("type") == "tool_use":
                    name = block.get("name", "tool")
                    args = block.get("input") or {}
                    out.append(ToolCall(block.get("id", ""), name, summarize_args(name, args), args))
                elif block.get("type") == "text" and not self.saw_delta:
                    # no partial messages were streamed (older CLI) -> use full text
                    out.append(TextDelta(block.get("text", "")))
        elif t == "user":
            content = obj.get("message", {}).get("content", [])
            if isinstance(content, list):
                for block in content:
                    if isinstance(block, dict) and block.get("type") == "tool_result":
                        out.append(
                            ToolResult(
                                block.get("tool_use_id", ""),
                                flatten_output(block.get("content")),
                                not block.get("is_error", False),
                            )
                        )
        elif t == "result":
            self.finished = True
            usage = obj.get("usage") or {}
            out.append(
                Usage(
                    input_tokens=int(usage.get("input_tokens", 0))
                    + int(usage.get("cache_read_input_tokens", 0))
                    + int(usage.get("cache_creation_input_tokens", 0)),
                    output_tokens=int(usage.get("output_tokens", 0)),
                    cost_usd=obj.get("total_cost_usd"),
                    billed=False,
                )
            )
            for denial in obj.get("permission_denials") or []:
                name = denial.get("tool_name", "tool")
                out.append(
                    Notice(
                        f"Claude was blocked from using {name}. Change the Claude permission mode in /settings → Subscriptions.",
                        "warning",
                    )
                )
            if obj.get("is_error"):
                out.append(Error(str(obj.get("result") or obj.get("subtype") or "Claude returned an error")))
        elif t == "rate_limit_event":
            info = obj.get("rate_limit_info") or {}
            if info.get("status") not in (None, "allowed"):
                out.append(Notice(f"Claude usage limit: {info.get('status')}", "warning"))
        return out
