"""Gemini subscription (Google account / Google AI Pro) through the official
Gemini CLI, run headless with `--output-format stream-json`.

The Gemini CLI has no stable "resume by id" for headless runs, so each turn
sends the conversation so far as a transcript.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, AsyncIterator

from ..session import render_transcript
from .base import (
    Done,
    Error,
    Event,
    ModelInfo,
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
from .. import oscompat
from .cli_engine import CliProvider, JsonLineProcess
from .summaries import summarize_args

ARGV_LIMIT = 100_000
WIN_ARGV_LIMIT = 12_000  # Windows command lines max out at 32767 UTF-16 chars


class GeminiSubscription(CliProvider):
    key = "gemini"
    name = "Gemini"
    section = "gemini"
    color = "#4C8DF6"
    icon = "✦"
    install_hint = "npm install -g @google/gemini-cli   (needs Node 20+)"
    login_argv: list[str] = []  # the interactive CLI asks how to sign in on first run

    async def status(self) -> Status:
        if not self.binary:
            return Status(False, "Gemini CLI not installed", self.install_hint)
        gdir = Path.home() / ".gemini"
        if (gdir / "oauth_creds.json").exists():
            return Status(True, "signed in with Google")
        if os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"):
            return Status(True, "using GEMINI_API_KEY")
        try:
            settings = json.loads((gdir / "settings.json").read_text(encoding="utf-8"))
            auth = settings.get("security", {}).get("auth", {}).get("selectedType") or settings.get("selectedAuthType")
            if auth:
                return Status(True, f"auth: {auth}")
        except (OSError, json.JSONDecodeError, AttributeError):
            pass
        return Status(False, "not signed in", "/login gemini")

    async def list_models(self) -> list[ModelInfo]:
        return [
            ModelInfo(self.key, m, "Default (Gemini CLI picks)" if m == "default" else m)
            for m in self.cfg("models", [])
        ]

    async def stream(self, prompt: str, model: str, ctx: TurnContext) -> AsyncIterator[Event]:
        history = ctx.session.messages[:-1]
        full = prompt
        if history:
            full = render_transcript(history, "Earlier conversation") + "\n\n" + prompt
        images = latest_images(ctx)
        if images:
            full += "\n\n" + " ".join(f"@{p}" for p in images)
        if ctx.system_prompt:
            full = f"<instructions>\n{ctx.system_prompt}\n</instructions>\n\n{full}"

        argv = [self.binary or "gemini", "--output-format", "stream-json"]
        argv += ["--approval-mode", self.cfg("approval_mode", "auto_edit")]
        if model and model != "default":
            argv += ["-m", model]
        if images:
            argv += ["--include-directories", str(Path(images[0]).parent)]
        argv += self.extra_args()
        stdin = None
        limit = ARGV_LIMIT
        if oscompat.is_windows():
            # an unresolved .cmd shim goes through cmd.exe: keep the prompt off the command line
            unresolved = oscompat.is_batch(oscompat.resolve_command([argv[0]])[0])
            limit = 0 if unresolved else WIN_ARGV_LIMIT
        if len(full.encode()) < limit:
            argv.append(f"--prompt={full}")  # "-p <text>" breaks when the text starts with "-"
        else:
            stdin = full
            argv.append("--prompt=Continue the conversation above: reply to the final User message.")

        proc = JsonLineProcess(argv, cwd=ctx.cwd, stdin_text=stdin)
        parser = GeminiParser()
        async for obj in proc:
            for event in parser.feed(obj):
                yield event
        if not parser.finished:
            err = [l for l in proc.stderr.strip().splitlines() if l.strip()]
            yield Error(parser.error or (err[-1] if err else f"gemini exited with code {proc.returncode}"))
        yield Done()


class GeminiParser:
    def __init__(self) -> None:
        self.finished = False
        self.error = ""
        self._after_tool = False  # text after a tool call starts a new paragraph
        self._had_text = False

    def feed(self, obj: dict[str, Any]) -> list[Event]:
        t = obj.get("type")
        out: list[Event] = []
        if t == "message" and obj.get("role") == "assistant":
            content = obj.get("content", "")
            if isinstance(content, str) and content:
                if self._after_tool and self._had_text:
                    content = "\n\n" + content.lstrip("\n")
                self._after_tool = False
                self._had_text = True
                out.append(TextDelta(content))
        elif t == "thought":
            out.append(Thinking(str(obj.get("content") or obj.get("subject") or "")))
        elif t == "tool_use":
            name = obj.get("tool_name", "tool")
            args = obj.get("parameters") or {}
            out.append(ToolCall(obj.get("tool_id", ""), name, summarize_args(name, args), args))
        elif t == "tool_result":
            output = obj.get("output")
            if output is None and obj.get("error"):
                output = (obj["error"] or {}).get("message", "") if isinstance(obj["error"], dict) else str(obj["error"])
            out.append(ToolResult(obj.get("tool_id", ""), str(output or ""), obj.get("status") != "error"))
            self._after_tool = True
        elif t == "error":
            msg = obj.get("message", "error")
            if obj.get("severity") == "warning":
                out.append(Notice(msg, "warning"))
            else:
                self.error = msg
                out.append(Notice(msg, "error"))
        elif t == "result":
            self.finished = True
            stats = obj.get("stats") or {}
            out.append(
                Usage(
                    input_tokens=int(stats.get("input_tokens", 0) or 0),
                    output_tokens=int(stats.get("output_tokens", 0) or 0),
                    billed=False,
                )
            )
            if obj.get("status") == "error":
                err = obj.get("error") or {}
                out.append(Error(err.get("message", "Gemini returned an error") if isinstance(err, dict) else str(err)))
        elif "_raw" in obj:
            pass  # startup banners etc.
        return out
