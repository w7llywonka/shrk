"""ChatGPT subscription (Plus / Pro / Team) through the official Codex CLI.

Runs `codex exec --json`, which signs in with "Sign in with ChatGPT".
Continuity uses `codex exec resume <thread_id>`; if that fails we fall back
to a fresh run with the transcript included.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, AsyncIterator

from ..config import DATA_DIR

from ..session import render_transcript
from .base import (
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
from .summaries import summarize_args


EFFORTS_FILE = DATA_DIR / "codex_efforts.json"
FALLBACK_EFFORTS = ["low", "medium", "high", "xhigh"]


def known_efforts() -> list[str]:
    """Reasoning efforts this account's models accept (from `codex debug models`)."""
    try:
        efforts = json.loads(EFFORTS_FILE.read_text(encoding="utf-8"))
        if isinstance(efforts, list) and all(isinstance(e, str) for e in efforts) and efforts:
            return efforts
    except (OSError, ValueError):
        pass
    return FALLBACK_EFFORTS


class ChatGPTSubscription(CliProvider):
    key = "chatgpt"
    name = "ChatGPT"
    section = "chatgpt"
    default_binary = "codex"
    color = "#10A37F"
    icon = "◎"
    install_hint = "npm install -g @openai/codex   (needs Node 18+)"
    login_argv = ["login"]

    def logout_command(self) -> list[str] | None:
        b = self.binary
        return [b, "logout"] if b else None

    async def status(self) -> Status:
        binary = self.binary
        if not binary:
            return Status(False, "Codex CLI not installed", self.install_hint)
        code, out, err = await run_capture([binary, "login", "status"], timeout=15)
        text = (out + err).strip()
        if code == 0:
            first = text.splitlines()[0] if text else "signed in"
            return Status(True, first[:60])
        return Status(False, "not signed in", "/login chatgpt")

    _catalog: tuple[float, list[ModelInfo]] | None = None
    OLD_GUESSES = {"gpt-5-codex", "gpt-5"}  # early defaults that ChatGPT plans don't offer

    async def fetch_catalog(self) -> list[ModelInfo]:
        """The models this ChatGPT account can use, from `codex debug models`.
        Cached in memory and on disk so /model opens instantly."""
        now = time.time()
        if self._catalog and now - self._catalog[0] < 3600:
            return self._catalog[1]
        cache = DATA_DIR / "codex_models.json"
        models: list[ModelInfo] = []
        binary = self.binary
        if binary:
            code, out, _ = await run_capture([binary, "debug", "models"], timeout=20)
            if code == 0:
                models = self._parse_catalog(out)
                if models:
                    try:
                        cache.parent.mkdir(parents=True, exist_ok=True)
                        cache.write_text(json.dumps([[m.id, m.label, m.note] for m in models]), encoding="utf-8")
                    except OSError:
                        pass
        if not models and cache.exists():
            try:
                models = [ModelInfo(self.key, i, l, n) for i, l, n in json.loads(cache.read_text(encoding="utf-8"))]
            except (OSError, ValueError):
                models = []
        self._catalog = (now, models)
        return models

    def _parse_catalog(self, raw: str) -> list[ModelInfo]:
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return []
        items = data.get("models", []) if isinstance(data, dict) else data
        listed = [m for m in items if isinstance(m, dict) and m.get("slug") and m.get("visibility", "list") == "list"]
        listed.sort(key=lambda m: m.get("priority", 999))
        efforts: list[str] = []
        for m in listed:
            for level in m.get("supported_reasoning_levels") or []:
                e = level.get("effort") if isinstance(level, dict) else level
                if isinstance(e, str) and e not in efforts:
                    efforts.append(e)
        if efforts:  # for the "Reasoning effort" choice in /settings
            try:
                EFFORTS_FILE.parent.mkdir(parents=True, exist_ok=True)
                EFFORTS_FILE.write_text(json.dumps(efforts), encoding="utf-8")
            except OSError:
                pass
        return [
            ModelInfo(self.key, m["slug"], m.get("display_name") or m["slug"], (m.get("description") or "")[:60])
            for m in listed
        ]

    def configured_default(self, catalog: list[ModelInfo]) -> str:
        """The model `codex` uses when none is given: `model` in
        ~/.codex/config.toml, else the top entry of the account's catalog."""
        try:
            import tomllib

            cfg = tomllib.loads((Path.home() / ".codex" / "config.toml").read_text(encoding="utf-8"))
            if isinstance(cfg.get("model"), str) and cfg["model"]:
                return cfg["model"]
        except (OSError, ValueError):
            pass
        return catalog[0].id if catalog else ""

    async def list_models(self) -> list[ModelInfo]:
        catalog = await self.fetch_catalog()
        default = self.configured_default(catalog)
        out = [ModelInfo(self.key, "default", f"Default → {default}" if default else "Default (Codex picks)", "Codex default")]
        out += catalog
        known = {m.id for m in out}
        self._default_model = default
        for m in self.cfg("models", []) or []:
            if m in known or (catalog and m in self.OLD_GUESSES):
                continue
            out.append(ModelInfo(self.key, m, m, "custom"))
        return out

    def build_argv(self, model: str, ctx: TurnContext, resume: str | None) -> list[str]:
        argv = [self.binary or "codex", "exec", "--json", "--skip-git-repo-check"]
        argv += ["--sandbox", self.cfg("sandbox", "workspace-write")]
        argv += ["-C", ctx.cwd]
        if model and model != "default":
            argv += ["-m", model]
        effort = self.cfg("reasoning_effort", "default")
        if effort and effort != "default":
            argv += ["-c", f"model_reasoning_effort={effort}"]
        speed = self.cfg("speed", "default")
        tiers = {"standard": "default", "fast": "priority", "ultrafast": "ultrafast"}
        if speed in tiers:
            argv += ["-c", f'service_tier="{tiers[speed]}"']
        if self.config.get("general.web_search", True):
            argv += ["-c", 'web_search="live"']
        for path in latest_images(ctx):
            argv.append(f"--image={path}")  # attached form: -i would swallow the "-" prompt marker
        argv += self.extra_args()
        if resume:
            argv += ["resume", resume]
        argv.append("-")  # read prompt from stdin
        return argv

    async def stream(self, prompt: str, model: str, ctx: TurnContext) -> AsyncIterator[Event]:
        native_id, unseen = ctx.session.unseen_by(self.key, upto=len(ctx.session.messages) - 1)
        full = prompt
        if ctx.system_prompt and not native_id:
            full = f"<instructions>\n{ctx.system_prompt}\n</instructions>\n\n{full}"
        if ctx.config.get("general.carry_context_on_switch", True) and unseen:
            full = render_transcript(unseen, "Earlier conversation with other models") + "\n\n" + full

        for attempt in (0, 1):
            proc = JsonLineProcess(self.build_argv(model, ctx, native_id), cwd=ctx.cwd, stdin_text=full)
            parser = CodexParser()
            produced = False
            async for obj in proc:
                for event in parser.feed(obj):
                    produced = produced or isinstance(event, (TextDelta, ToolCall))
                    yield event
            if parser.finished or produced:
                break
            if attempt == 0 and native_id:
                # resume failed: start over with everything as transcript
                yield Notice("Couldn't resume the Codex thread, starting a fresh one.", "warning")
                ctx.session.native.pop(self.key, None)
                native_id = None
                history = ctx.session.messages[:-1]
                full = render_transcript(history, "Earlier conversation") + "\n\n" + prompt
                continue
            err = proc.stderr.strip().splitlines()
            yield Error(parser.error or (err[-1] if err else f"codex exited with code {proc.returncode}"))
            break
        yield Done()


class CodexParser:
    """Handles both the current `codex exec --json` item events and the older
    `{"msg": {...}}` protocol."""

    def __init__(self) -> None:
        self.finished = False
        self.error = ""
        self.text_items: set[str] = set()
        self.started: set[str] = set()

    def feed(self, obj: dict[str, Any]) -> list[Event]:
        if "msg" in obj and isinstance(obj["msg"], dict):
            return self._legacy(obj["msg"])
        t = obj.get("type", "")
        out: list[Event] = []
        if t == "thread.started" and obj.get("thread_id"):
            out.append(NativeSession(obj["thread_id"]))
        elif t in ("item.started", "item.updated", "item.completed"):
            out += self._item(t, obj.get("item") or {})
        elif t == "turn.completed":
            self.finished = True
            u = obj.get("usage") or {}
            out.append(
                Usage(
                    input_tokens=int(u.get("input_tokens", 0)),
                    output_tokens=int(u.get("output_tokens", 0)),
                    billed=False,
                )
            )
        elif t == "turn.failed":
            self.finished = True
            msg = (obj.get("error") or {}).get("message", "turn failed")
            out.append(Error(msg))
        elif t == "error":
            self.error = obj.get("message", "error")
            out.append(Notice(self.error, "error"))
        return out

    def _item(self, phase: str, item: dict[str, Any]) -> list[Event]:
        out: list[Event] = []
        iid = item.get("id", "")
        kind = item.get("type") or item.get("item_type", "")
        if kind in ("agent_message", "assistant_message"):
            if phase == "item.completed" and iid not in self.text_items:
                self.text_items.add(iid)
                prefix = "\n\n" if len(self.text_items) > 1 else ""
                out.append(TextDelta(prefix + (item.get("text") or "")))
        elif kind == "reasoning":
            if phase == "item.completed" and item.get("text"):
                out.append(Thinking(item["text"] + "\n"))
        elif kind == "command_execution":
            if iid not in self.started:
                self.started.add(iid)
                cmd = item.get("command", "")
                out.append(ToolCall(iid, "shell", summarize_args("shell", {"command": cmd}), {"command": cmd}))
            if phase == "item.completed":
                ok = item.get("exit_code", 0) == 0 and item.get("status") != "failed"
                out.append(ToolResult(iid, item.get("aggregated_output", ""), ok))
        elif kind == "file_change":
            changes = item.get("changes") or []
            desc = ", ".join(f"{c.get('kind', 'edit')} {c.get('path', '')}" for c in changes)
            if iid not in self.started:
                self.started.add(iid)
                out.append(ToolCall(iid, "edit", desc[:120]))
            if phase == "item.completed":
                out.append(ToolResult(iid, desc, item.get("status") != "failed"))
        elif kind in ("mcp_tool_call", "web_search", "todo_list"):
            if iid not in self.started:
                self.started.add(iid)
                name = item.get("tool") or kind.replace("_", " ")
                out.append(ToolCall(iid, name, summarize_args(name, item)))
            if phase == "item.completed":
                out.append(ToolResult(iid, "", item.get("status") != "failed"))
        elif kind == "error":
            out.append(Notice(item.get("message", "error"), "warning"))
        return out

    def _legacy(self, msg: dict[str, Any]) -> list[Event]:
        t = msg.get("type")
        if t == "agent_message":
            return [TextDelta(msg.get("message", ""))]
        if t == "agent_reasoning":
            return [Thinking(msg.get("text", ""))]
        if t == "exec_command_begin":
            cmd = msg.get("command")
            cmd = " ".join(cmd) if isinstance(cmd, list) else str(cmd)
            return [ToolCall(msg.get("call_id", ""), "shell", cmd[:120], {"command": cmd})]
        if t == "exec_command_end":
            return [ToolResult(msg.get("call_id", ""), msg.get("aggregated_output") or msg.get("stdout", ""), msg.get("exit_code", 0) == 0)]
        if t == "task_complete":
            self.finished = True
        if t == "error":
            self.error = msg.get("message", "error")
            return [Error(self.error)]
        return []
