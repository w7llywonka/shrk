"""The Textual application."""

from __future__ import annotations

import asyncio
import os
import shlex
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

import httpx
from rich import box
from rich.panel import Panel
from rich.table import Table
from rich.text import Text
from textual import on, work
from textual.app import App, ComposeResult, SuspendNotSupported, SystemCommand
from textual.binding import Binding
from textual.containers import Horizontal, VerticalScroll
from textual.widgets import Footer, Input, OptionList, Static

from . import __version__, clipboard, github, oscompat, updater
from . import usage as usage_log
from .usage import codex_usage, openrouter_balance
from .providers.claude_sub import window_label
from .providers.codex_sub import known_efforts
from .providers.vision import can_read_images
from .commands import BY_NAME, COMMANDS, goal_prompt, parse, popup_entries
from .config import Config
from .keystore import KEY_NAMES, SecretStore
from .providers.base import (
    KIND_SUBSCRIPTION,
    Done,
    Error,
    ModelResolved,
    NativeSession,
    Notice,
    TextDelta,
    Thinking,
    ToolCall,
    ToolResult,
    TurnContext,
    Usage,
)
from .providers.cli_engine import find_binary, run_capture
from .providers.registry import Registry, slug
from .session import Message, Session
from .ui.dialogs import ConfirmDialog, HistoryPicker, InfoDialog, PermissionDialog, RepoPicker, TextPrompt
from .ui.model_picker import ModelPicker
from .ui.panels import SidePanel, token_graph, usage_meters
from .ui.settings import SettingsScreen
from .ui.theme import BUILTIN_PREFERRED, CUSTOM_THEMES, OLD_THEME_NAMES
from .ui.widgets import AssistantMessage, Banner, CommandPopup, NoticeLine, StatusBar, UserMessage, Waves

KIND_SHORT = {"subscription": "subscription", "api": "api key", "local": "local"}


def fmt_tokens(n: int) -> str:
    return f"{n / 1000:.1f}k" if n >= 1000 else str(n)


class PromptInput(Input):
    """The message box. Up/down/tab drive the command popup or history."""

    BINDINGS = [
        Binding("up", "nav(-1)", show=False),
        Binding("down", "nav(1)", show=False),
        Binding("tab", "complete", show=False, priority=True),
    ]

    def __init__(self, **kw: Any) -> None:
        super().__init__(**kw)
        self.history: list[str] = []
        self.hist_pos = 0

    @property
    def popup(self) -> CommandPopup:
        return self.app.query_one("#popup", CommandPopup)

    def action_nav(self, delta: int) -> None:
        popup = self.popup
        if popup.display:
            if delta > 0:
                popup.action_cursor_down()
            else:
                popup.action_cursor_up()
            return
        if not self.history:
            return
        self.hist_pos = max(0, min(len(self.history), self.hist_pos + delta))
        self.value = self.history[self.hist_pos] if self.hist_pos < len(self.history) else ""
        self.cursor_position = len(self.value)

    def action_complete(self) -> None:
        popup = self.popup
        if popup.display and popup.highlighted_option is not None:
            self.value = f"{popup.highlighted_option.id} "
            self.cursor_position = len(self.value)
            popup.display = False
        else:
            self.screen.focus_next()

    def remember(self, text: str) -> None:
        if text and (not self.history or self.history[-1] != text):
            self.history.append(text)
        self.hist_pos = len(self.history)


class ShrkApp(App):
    CSS_PATH = str(Path(__file__).parent / "ui" / "app.tcss")
    TITLE = "shrk"
    ENABLE_COMMAND_PALETTE = True

    def __init__(self, config: Config, cwd: str, model: str | None = None) -> None:
        super().__init__()
        self.config = config
        self.keys = SecretStore()
        self.registry = Registry(config, self.keys)
        self.cwd = cwd
        self.launch_cwd = cwd
        self.model_ref = model or config.get("general.default_model", "claude:sonnet")
        self.session = Session(cwd=cwd)
        self.busy = False
        self.always_allowed: set[str] = set()
        self.turn_usage = ""
        self.pending_images: list[str] = []
        self.remote_quota: dict[str, Any] = {}  # provider key -> windows / note fetched from the account
        for theme in CUSTOM_THEMES:
            self.register_theme(theme)

    def get_system_commands(self, screen):
        """ctrl+p palette: shrk's own commands first, then Textual's."""
        no_arg = {"/model", "/settings", "/new", "/history", "/repo", "/doctor", "/update", "/help", "/clear", "/theme"}
        for c in COMMANDS:
            if c.name in no_arg:
                yield SystemCommand(f"shrk: {c.name}", c.help, lambda n=c.name: self.run_command(n, ""))
        yield from super().get_system_commands(screen)

    # ------------------------------------------------------------ layout
    def compose(self) -> ComposeResult:
        yield StatusBar(id="topbar")
        with Horizontal(id="main"):
            yield SidePanel(id="left-panel")
            yield VerticalScroll(id="chat")
            yield SidePanel(id="right-panel")
        yield CommandPopup(id="popup")
        yield Static("", id="attachments")
        yield Waves(animate=bool(self.config.get("appearance.animations", True)), id="waves")
        yield PromptInput(placeholder="Message…   / for commands · ctrl+k model · ctrl+s settings", id="prompt")
        yield Footer()

    async def on_mount(self) -> None:
        self.query_one("#popup").display = False
        self.query_one("#attachments").display = False
        self.apply_config(rebuild=False)
        await self.new_chat()
        self.query_one("#prompt").focus()
        self.refresh_panels()
        self.fetch_quotas()
        if getattr(self.config, "load_error", ""):
            self.note(self.config.load_error, "warning")
        self.check_providers()
        if self.config.get("general.check_updates", True):
            self.check_for_update()

    # ------------------------------------------------------------ config
    def apply_config(self, rebuild: bool = False) -> None:
        theme = self.config.get("appearance.theme", "shrk")
        if theme in OLD_THEME_NAMES:  # settings from before the rename
            theme = OLD_THEME_NAMES[theme]
            self.config.set("appearance.theme", theme)
            self.config.save()
        if theme not in self.available_themes:
            theme = "shrk"
        if self.theme != theme:
            self.theme = theme
            for banner in self.query(Banner):
                banner.refresh()
        self.set_class(bool(self.config.get("appearance.compact")), "compact")
        self.set_class(not self.config.get("appearance.show_tool_output", True), "hide-tools")
        self.set_class(not self.config.get("appearance.sidebars", True), "no-sidebars")
        if rebuild:
            self.registry.rebuild()
            self.check_providers()
        self.update_status()

    def update_status(self) -> None:
        resolved = self.registry.resolve(self.model_ref)
        bar = self.query_one("#topbar", StatusBar)
        cwd = self.cwd.replace(str(Path.home()), "~", 1)
        if not resolved:
            bar.update_status(icon="?", color="red", provider="unknown", model=self.model_ref, kind="?", cwd=cwd)
            return
        p, model = resolved
        mode = ""
        if p.kind == KIND_SUBSCRIPTION:
            mode = {
                "claude": self.config.get("subscriptions.claude.permission_mode", ""),
                "chatgpt": self.config.get("subscriptions.chatgpt.sandbox", ""),
                "gemini": self.config.get("subscriptions.gemini.approval_mode", ""),
            }.get(p.key, "")
        else:
            mode = self.config.get("agent.permission_mode", "ask")
        bar.update_status(
            icon=p.icon, color=p.color, provider=p.name, model=self._model_label(p.key, model), kind=KIND_SHORT.get(p.kind, p.kind),
            cwd=cwd, usage=self.turn_usage, busy=self.busy, mode=mode, repo=self.session.repo,
        )
        placeholder = f"Message {p.name}…   / for commands · ctrl+k model · ctrl+s settings"
        self.query_one("#prompt", PromptInput).placeholder = placeholder

    def _system_prompt(self) -> str:
        parts = [self.config.get("general.system_prompt", "") or ""]
        if self.session.repo:
            parts.append(
                f"This chat is connected to the GitHub repository {self.session.repo}, "
                f"checked out at {self.cwd}. Treat it as the project you are working on."
            )
        return "\n\n".join(p for p in parts if p)

    def _model_label(self, provider: str, model: str) -> str:
        exact = self.registry.exact_model(provider, model)
        return exact if exact == model else f"{exact} ({model})"

    # ------------------------------------------------------------ chat helpers
    @property
    def chat(self) -> VerticalScroll:
        return self.query_one("#chat", VerticalScroll)

    def _at_bottom(self) -> bool:
        c = self.chat
        return c.scroll_y >= c.max_scroll_y - 3

    async def add_widget(self, widget) -> None:
        follow = self._at_bottom()
        await self.chat.mount(widget)
        if follow:
            self.chat.scroll_end(animate=False)

    def note(self, text: str | Text, level: str = "info") -> None:
        self.chat.mount(NoticeLine(text, level))
        self.chat.scroll_end(animate=False)

    async def new_chat(self) -> None:
        if getattr(self, "session", None) is not None and self.session.repo:
            self.cwd = self.launch_cwd  # a repo belongs to the chat it was connected in
        self.session = Session(cwd=self.cwd)
        self.always_allowed.clear()
        self.turn_usage = ""
        self.pending_images.clear()
        self.show_attachments()
        self.refresh_panels()
        await self.chat.remove_children()  # must finish before re-mounting #banner / #provider-summary
        if self.config.get("appearance.banner", True):
            self.chat.mount(Banner(f"v{__version__} · Claude · ChatGPT · Gemini · OpenRouter · local", mascot=self.config.get("appearance.logo", "shark"),
                                   animate=bool(self.config.get("appearance.animations", True)), id="banner"))
        self.chat.mount(Static("", id="provider-summary", classes="provider-summary"))
        self.call_after_refresh(self.render_provider_cards)  # a new chat shows the cards again
        self.chat.mount(NoticeLine(Text("Type a message, or / for commands. /model to switch · /settings to configure · /help", style="dim")))
        self.update_status()

    @work(exclusive=True, group="providers")
    async def check_providers(self) -> None:
        statuses = await self.registry.all_status(refresh=True)
        self._provider_statuses = statuses
        self.render_provider_cards()
        # warm the model lists so /model opens instantly
        await asyncio.gather(*(self.registry.models_for(k) for k, st in statuses.items() if st.ready or k == "openrouter"))

    def render_provider_cards(self) -> None:
        statuses = getattr(self, "_provider_statuses", None)
        if not statuses:
            return
        cards = []
        for key, st in statuses.items():
            p = self.registry.get(key)
            if p is None or (p.kind == "local" and not st.ready):
                continue
            body = Text()
            body.append(f"{p.icon} ", style=f"bold {p.color}")
            body.append(p.name, style="bold" if st.ready else "dim bold")
            body.append("\n")
            body.append("● " if st.ready else "○ ", style="green" if st.ready else "yellow")
            hint = st.fix if st.fix and len(st.fix) <= 28 else st.detail  # cards are 34 wide
            body.append(st.detail if st.ready else hint, style="" if st.ready else "dim")
            cards.append(Panel(body, box=box.ROUNDED, border_style=p.color if st.ready else "grey30",
                               padding=(0, 1), width=34, height=4))
        per_row = max(1, min(len(cards), (self.size.width - (0 if self.has_class('narrow') or self.has_class('no-sidebars') else 64) - 6) // 35, 4))
        grid = Table.grid(padding=(0, 1))
        for _ in range(per_row):
            grid.add_column()
        for i in range(0, len(cards), per_row):
            grid.add_row(*cards[i : i + per_row])
        try:
            self.query_one("#provider-summary", Static).update(grid)
        except Exception:
            pass

    def on_resize(self, event) -> None:
        size = event.size  # self.size can still be the previous size here, which made the panels lag a resize behind
        self.set_class(size.height >= 40, "tall")
        self.set_class(size.width < 150, "narrow")  # no room for the side panels (they take 64 columns, the banner needs ~90)
        self.render_provider_cards()

    # ------------------------------------------------------------ side panels
    def refresh_panels(self) -> None:
        providers = {p.key: p for p in self.registry.ordered()}
        colors = {k: p.color for k, p in providers.items()}
        names = {k: p.name for k, p in providers.items()}
        try:
            left = self.query_one("#left-panel", SidePanel)
            right = self.query_one("#right-panel", SidePanel)
        except Exception:
            return  # not mounted yet
        left.update(token_graph(usage_log.read_log(), colors, names))
        quotas = []
        claude = providers.get("claude")
        claude_windows = dict(getattr(claude, "windows", None) or {})
        if claude_windows:
            quotas.append(("Claude", claude.color, sorted(claude_windows.items()), ""))
        chatgpt = providers.get("chatgpt")
        if chatgpt and self.remote_quota.get("chatgpt"):
            quotas.append(("ChatGPT", chatgpt.color, self.remote_quota["chatgpt"], ""))
        for key in ("openrouter",):
            if providers.get(key) and self.remote_quota.get(key):
                quotas.append((providers[key].name, providers[key].color, [], self.remote_quota[key]))
        per_provider: dict[str, int] = {}
        for m in self.session.messages:
            if m.role == "assistant" and m.tokens:
                per_provider[m.provider] = per_provider.get(m.provider, 0) + m.tokens
        chat = [(names.get(k, k), colors.get(k, "#888888"), t) for k, t in per_provider.items()]
        right.update(usage_meters(quotas, chat))

    @work(exclusive=True, group="quotas")
    async def fetch_quotas(self) -> None:
        """Ask the accounts how much of their quota is used (quietly; failures just leave the panel as is)."""
        providers = {p.key: p for p in self.registry.ordered()}
        claude = providers.get("claude")
        if claude and claude.enabled and (token := await usage_log.claude_token()):
            try:
                readings = await asyncio.wait_for(usage_log.claude_windows(token), 10)
                claude.windows.update({window_label(name): pct / 100 for name, pct in readings})
            except (httpx.HTTPError, ValueError, asyncio.TimeoutError, AttributeError, TypeError):
                pass
        chatgpt = providers.get("chatgpt")
        if chatgpt and chatgpt.enabled and chatgpt.binary:
            try:
                readings = await asyncio.wait_for(usage_log.codex_windows(chatgpt.binary), 10)
                self.remote_quota["chatgpt"] = [(label if name == "Codex" else f"{name} {label}", pct / 100) for name, label, pct in readings or []]
            except (OSError, ValueError, asyncio.TimeoutError, AttributeError, TypeError):
                pass
        router = providers.get("openrouter")
        key = self.keys.get("openrouter") if router else None
        if router and key:
            try:
                self.remote_quota["openrouter"] = await openrouter_balance(router.base_url, key)
            except (OSError, ValueError, TypeError, KeyError):
                pass
        self.refresh_panels()

    # ------------------------------------------------------------ images
    def _vision_ok(self) -> tuple[bool, str]:
        resolved = self.registry.resolve(self.model_ref)
        if not resolved:
            return False, "Pick a model first."
        provider, model = resolved
        if can_read_images(provider.key, model, getattr(provider, "vision", None)):
            return True, ""
        return False, f"{provider.name} · {model} can't read images. Switch models with ctrl+k."

    def show_attachments(self) -> None:
        bar = self.query_one("#attachments", Static)
        bar.display = bool(self.pending_images)
        if self.pending_images:
            names = "  ".join(f"[{i}] {Path(p).name}" for i, p in enumerate(self.pending_images, 1))
            bar.update(Text(f" 📎 {names}   — sent with your next message · /image clear to remove", style="dim"))

    def add_image(self, path: Path) -> None:
        self.pending_images.append(str(path))
        self.show_attachments()

    async def action_paste_image(self) -> None:
        ok, why = self._vision_ok()
        if not ok:
            self.notify(why, severity="warning")
            return
        path, why = await clipboard.read_clipboard_image()
        if not path:
            self.notify(why, severity="warning")
            return
        self.add_image(path)
        self.notify(f"Attached image {len(self.pending_images)}. It goes with your next message.")

    def cmd_image(self, arg: str) -> None:
        arg = arg.strip()
        if arg == "clear":
            self.pending_images.clear()
            self.show_attachments()
            self.note("Removed pending images.")
        elif not arg:
            self.note("alt+v pastes an image from the clipboard. /image <file> attaches a file, /image clear removes them.")
        else:
            ok, why = self._vision_ok()
            if not ok:
                self.note(why, "warning")
                return
            path, why = clipboard.attach_file(arg, self.cwd)
            if not path:
                self.note(why, "warning")
                return
            self.add_image(path)
            self.note(f"Attached {Path(arg).name}. It goes with your next message.")

    # ------------------------------------------------------------ input
    @on(Input.Changed, "#prompt")
    def _prompt_changed(self, event: Input.Changed) -> None:
        popup = self.query_one("#popup", CommandPopup)
        value = event.value
        if value.startswith("/") and " " not in value:
            popup.show_matches(popup_entries(), value.lower())
        else:
            popup.display = False

    @on(OptionList.OptionSelected, "#popup")
    def _popup_selected(self, event: OptionList.OptionSelected) -> None:
        prompt = self.query_one("#prompt", PromptInput)
        prompt.value = ""
        event.control.display = False
        prompt.focus()
        self.run_command(str(event.option.id), "")

    @on(Input.Submitted, "#prompt")
    def _prompt_submitted(self, event: Input.Submitted) -> None:
        prompt = self.query_one("#prompt", PromptInput)
        popup = self.query_one("#popup", CommandPopup)
        text = event.value.strip()
        if popup.display and popup.highlighted_option is not None and " " not in text and text not in BY_NAME:
            text = str(popup.highlighted_option.id)
        popup.display = False
        if not text:
            return
        prompt.remember(text)
        prompt.value = ""
        cmd = parse(text)
        if cmd:
            self.run_command(*cmd)
            return
        if self.busy:
            self.notify("Still working — press esc to stop first", severity="warning")
            prompt.value = text
            return
        self.run_turn(text)

    # ------------------------------------------------------------ turns
    async def ask_permission(self, tool: str, summary: str, args: dict[str, Any]) -> bool:
        if tool in self.always_allowed:
            return True
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[str] = loop.create_future()
        self.push_screen(PermissionDialog(tool, summary, args), callback=lambda r: fut.done() or fut.set_result(r or "deny"))
        choice = await fut
        if choice == "always":
            self.always_allowed.add(tool)
        return choice in ("allow", "always")

    @work(exclusive=True, group="turn")
    async def run_turn(self, text: str, shown: str | None = None) -> None:
        resolved = self.registry.resolve(self.model_ref)
        if not resolved:
            self.note(f"Unknown model {self.model_ref!r}. Use /model to pick one.", "error")
            return
        provider, model = resolved
        session = self.session  # a new chat / loaded chat mid-turn must not receive this reply
        images, self.pending_images = self.pending_images, []
        self.show_attachments()
        if images and not self._vision_ok()[0]:
            self.note(f"{provider.name} · {model} can't read images, so they were not sent.", "warning")
            images = []
        session.add(Message("user", text, images=images))
        await self.add_widget(UserMessage(shown or text, images=[Path(i).name for i in images],
                                          show_ts=self.config.get("appearance.show_timestamps", False)))
        widget = AssistantMessage(provider.name, self.registry.exact_model(provider.key, model), provider.color, provider.icon,
                                  show_thinking=self.config.get("appearance.show_thinking", True))
        await self.add_widget(widget)

        ctx = TurnContext(
            cwd=self.cwd, config=self.config, keys=self.keys, session=self.session,
            ask_permission=self.ask_permission, system_prompt=self._system_prompt(),
        )
        self.busy = True
        self.update_status()
        started = time.monotonic()
        native_id: str | None = None
        exact_model = self.registry.exact_model(provider.key, model)
        tools: list[dict[str, Any]] = []
        usage = Usage()
        cancelled = False
        try:
            async for ev in provider.stream(text, model, ctx):
                follow = self._at_bottom()
                if isinstance(ev, TextDelta):
                    await widget.add_text(ev.text)
                elif isinstance(ev, Thinking):
                    await widget.add_thinking(ev.text)
                elif isinstance(ev, ToolCall):
                    tools.append({"name": ev.name, "summary": ev.summary})
                    await widget.add_tool(ev.id, ev.name, ev.summary)
                elif isinstance(ev, ToolResult):
                    widget.finish_tool(ev.id, ev.output, ev.ok)
                elif isinstance(ev, Notice):
                    await widget.add_notice(ev.text, ev.level)
                elif isinstance(ev, Error):
                    await widget.add_notice(ev.message, "error")
                elif isinstance(ev, Usage):
                    usage.input_tokens += ev.input_tokens
                    usage.output_tokens += ev.output_tokens
                    usage.billed = ev.billed
                    if ev.cost_usd is not None:
                        usage.cost_usd = (usage.cost_usd or 0) + ev.cost_usd
                elif isinstance(ev, NativeSession):
                    native_id = ev.id
                elif isinstance(ev, ModelResolved):
                    exact_model = ev.model
                    widget.set_model(ev.model)
                    self.registry.remember_resolved(provider.key, model, ev.model)
                    self.update_status()
                elif isinstance(ev, Done):
                    pass
                if follow:
                    self.chat.scroll_end(animate=False)
        except asyncio.CancelledError:
            cancelled = True
        except Exception as exc:  # keep the app alive on provider bugs
            await widget.add_notice(f"{type(exc).__name__}: {exc}", "error")
        finally:
            elapsed = time.monotonic() - started
            foot = Text()
            if usage.input_tokens or usage.output_tokens:
                foot.append(f"↑{fmt_tokens(usage.input_tokens)} ↓{fmt_tokens(usage.output_tokens)}  ", style="dim")
            if usage.billed and usage.cost_usd:
                foot.append(f"${usage.cost_usd:.4f}  ", style="dim")
            elif not usage.billed and provider.kind == KIND_SUBSCRIPTION:
                foot.append("subscription  ", style="dim")
            foot.append(f"{elapsed:.1f}s", style="dim")
            if cancelled:
                foot.append("  · stopped", style="bold yellow")
            await widget.finish(foot)
            session.add(Message("assistant", widget.text, provider.key, model, tools=tools, exact_model=exact_model,
                                tokens=(usage.input_tokens + usage.output_tokens) or None))
            if native_id:
                session.mark_seen(provider.key, native_id)
            usage_log.log_turn(provider.key, exact_model, usage.input_tokens, usage.output_tokens)
            if self.config.get("general.save_history", True):
                try:
                    session.save()
                except OSError:
                    pass
            self.turn_usage = foot.plain
            self.busy = False
            self.update_status()
            self.refresh_panels()
            if provider.key in ("claude", "chatgpt", "openrouter"):
                self.fetch_quotas()
            self.chat.scroll_end(animate=False)

    def action_cancel(self) -> None:
        if self.busy:
            self.workers.cancel_group(self, "turn")
        else:
            popup = self.query_one("#popup", CommandPopup)
            popup.display = False

    # ------------------------------------------------------------ commands
    def run_command(self, name: str, arg: str) -> None:
        handlers = {
            "/model": self.cmd_model,
            "/settings": self.cmd_settings,
            "/login": self.cmd_login,
            "/repo": self.cmd_repo,
            "/logout": self.cmd_logout,
            "/key": self.cmd_key,
            "/import": self.cmd_import,
            "/goal": self.cmd_goal,
            "/new": lambda a: self.action_new_chat(),
            "/history": lambda a: self.action_history(),
            "/clear": lambda a: self.chat.remove_children(),
            "/theme": self.cmd_theme,
            "/cd": self.cmd_cd,
            "/usage": lambda a: self.cmd_usage(),
            "/image": self.cmd_image,
            "/effort": lambda a: self.cmd_tuning("effort", a),
            "/speed": lambda a: self.cmd_tuning("speed", a),
            "/doctor": lambda a: self.cmd_doctor(),
            "/update": self.cmd_update,
            "/help": lambda a: self.cmd_help(),
            "/exit": lambda a: self.exit(),
        }
        handler = handlers.get(name)
        if handler is None:
            self.note(f"Unknown command {name}. Try /help.", "warning")
            return
        result = handler(arg)
        if asyncio.iscoroutine(result):
            asyncio.ensure_future(result)

    def cmd_goal(self, arg: str) -> None:
        goal = arg.strip()
        if not goal:
            self.note(Text("Usage: /goal <what you want achieved> — the model plans it and keeps working until it's done."))
            return
        if self.busy:
            self.notify("Still working — press esc to stop first", severity="warning")
            return
        self.run_turn(goal_prompt(goal), shown=f"/goal {goal}")

    def cmd_tuning(self, setting: str, arg: str) -> None:
        provider = "chatgpt" if setting == "speed" else self._current_sub()
        if provider not in ("chatgpt", "claude"):
            self.note("Select a ChatGPT or Claude subscription model to change reasoning effort.")
            return
        if setting == "speed":
            choices = ["default", "standard", "fast", "ultrafast"]
            field = "speed"
        else:
            levels = known_efforts() if provider == "chatgpt" else ["low", "medium", "high", "xhigh", "max"]
            choices = ["default", *levels]
            field = "reasoning_effort"
        path = f"subscriptions.{provider}.{field}"
        value = arg.strip().lower()
        if value not in choices:
            current = self.config.get(path, "default")
            self.note(Text(f"{provider} {setting} is {current}. Choose /{setting} " + "|".join(choices)))
            return
        self.config.set(path, value)
        self.config.save()
        self.note(f"{provider} {setting} set to {value} for future turns.")

    @work(exclusive=True, group="usage")
    async def cmd_usage(self) -> None:
        self.note("Checking usage…")
        async def reading(p):
            if p.key == "chatgpt":
                try:
                    return await asyncio.wait_for(codex_usage(p.binary), 10)
                except (OSError, ValueError, asyncio.TimeoutError, AttributeError, TypeError):
                    return "Quota unavailable · check /status in Codex"
            if p.key == "claude":
                fallback = getattr(p, "last_quota", "") or "Check /usage in Claude Code"
                token = await usage_log.claude_token()
                if not token:
                    return fallback
                try:
                    readings = await asyncio.wait_for(usage_log.claude_windows(token, fresh=True), 10)
                except (httpx.HTTPError, ValueError, asyncio.TimeoutError, TypeError):
                    return fallback
                return ", ".join(f"{window_label(name)} · {pct:g}% used" for name, pct in readings) or fallback
            if p.key == "gemini":
                return "Check /stats in Gemini CLI"
            key = self.keys.get("gemini" if p.key == "google" else p.key)
            if not key:
                return "No API key configured"
            if p.key == "openrouter":
                return await openrouter_balance(p.base_url, key)
            return "Balance unavailable · see provider billing dashboard"

        providers = [p for p in self.registry.ordered() if p.kind in ("subscription", "api")]
        results = await asyncio.gather(*(reading(p) for p in providers))
        report = Text("Usage", style="bold")
        for p, result in zip(providers, results):
            report.append(f"\n{p.name} · {result}", style="none")
            turns = [m for m in self.session.messages if m.provider == p.key and m.tokens is not None]
            if p.kind == KIND_SUBSCRIPTION and turns:
                report.append(f" · {sum(m.tokens for m in turns):,} recorded tokens in this chat", style="dim")
        self.note(report)

    def set_model(self, ref: str) -> None:
        resolved = self.registry.resolve(ref)
        if not resolved:
            self.note(f"No such model: {ref}", "error")
            return
        p, model = resolved
        ref = f"{p.key}:{model}"
        if ref == self.model_ref:
            return
        self.model_ref = ref
        t = Text()
        t.append("→ switched to ", style="dim")
        t.append(f"{p.icon} {p.name} · {self._model_label(p.key, model)}", style=f"bold {p.color}")
        if self.session.messages and self.config.get("general.carry_context_on_switch", True):
            t.append("  (conversation carries over)", style="dim")
        st = self.registry.cached_status(p.key)
        if st is not None and not st.ready:
            t.append(f"\n  ⚠ {p.name} isn't ready: {st.detail}" + (f" → {st.fix}" if st.fix else ""), style="yellow")
        self.note(t)
        self.update_status()

    def cmd_model(self, arg: str) -> None:
        if arg:
            self.set_model(arg)
            return
        self.action_model_picker()

    def action_model_picker(self) -> None:
        def done(ref: str | None) -> None:
            if ref:
                self.set_model(ref)

        self.push_screen(ModelPicker(self.registry, self.model_ref), done)

    def cmd_settings(self, arg: str = "") -> None:
        tabs = {"general", "appearance", "subscriptions", "keys", "local", "agent", "keybindings", "advanced"}
        tab = arg.lower() if arg.lower() in tabs else "general"
        self.push_screen(SettingsScreen(self, tab), lambda _: self.update_status())

    def action_settings(self) -> None:
        self.cmd_settings("")

    async def action_new_chat(self) -> None:
        if self.busy:
            self.workers.cancel_group(self, "turn")
        await self.new_chat()

    def action_history(self) -> None:
        def done(path: Path | None) -> None:
            if path:
                self.run_worker(self.load_session(path), group="load-session")

        self.push_screen(HistoryPicker(Session.list_saved()), done)

    async def load_session(self, path: Path) -> None:
        try:
            session = Session.load(path)
        except Exception as exc:
            self.note(f"Couldn't open {path.name}: {exc}", "error")
            return
        if self.busy:
            self.workers.cancel_group(self, "turn")
        self.session = session
        self.always_allowed.clear()  # "always allow" was for the previous chat
        self.turn_usage = ""
        self.pending_images.clear()
        self.show_attachments()
        self.refresh_panels()
        await self.chat.remove_children()
        self._render_session()
        if session.cwd and Path(session.cwd).is_dir():
            self.cwd = session.cwd
        last = next((m for m in reversed(session.messages) if m.role == "assistant" and m.provider), None)
        if last and self.registry.get(last.provider):
            self.model_ref = f"{last.provider}:{last.model}"
        self.update_status()

    @work(group="render")
    async def _render_session(self) -> None:
        for m in self.session.messages:
            if m.role == "user":
                await self.chat.mount(UserMessage(m.content, m.ts, self.config.get("appearance.show_timestamps", False),
                                                  images=[Path(i).name for i in m.images]))
            else:
                p = self.registry.get(m.provider)
                w = AssistantMessage(p.name if p else m.provider, m.exact_model or m.model, p.color if p else "#888", p.icon if p else "●")
                await self.chat.mount(w)
                for tool in m.tools:
                    await w.add_tool("", tool.get("name", ""), tool.get("summary", ""))
                    w.finish_tool("", "(from history)", True)
                await w.add_text(m.content or " ")
                await w.finish()
        self.note(Text(f"Resumed: {self.session.title}", style="dim"))

    def cmd_theme(self, arg: str) -> None:
        if not arg:
            self.cmd_settings("appearance")
            return
        if arg not in self.available_themes:
            names = [t.name for t in CUSTOM_THEMES] + [n for n in BUILTIN_PREFERRED if n in self.available_themes]
            self.note(f"Unknown theme. Try: {', '.join(names)}", "warning")
            return
        self.config.set("appearance.theme", arg)
        self.config.save()
        self.apply_config()

    def _abs(self, path: str) -> Path:
        """A user-typed path, relative to shrk's working directory (not the launch dir)."""
        p = Path(os.path.expanduser(path.strip().strip('"')))
        return (p if p.is_absolute() else Path(self.cwd) / p).resolve()

    def cmd_cd(self, arg: str) -> None:
        path = self._abs(arg or "~")
        if not path.is_dir():
            self.note(f"Not a directory: {path}", "error")
            return
        self.cwd = str(path)
        self.session.cwd = self.cwd
        self.session.native.clear()  # engines are tied to a directory
        self.note(f"Working directory: {self.cwd}")
        self.update_status()

    # -- login / keys / import ---------------------------------------------
    async def cmd_login(self, arg: str) -> None:
        key = (arg or "").lower().strip() or self._current_sub()
        if key in ("github", "gh", "git"):
            await self.github_login()
            return
        if key not in ("claude", "chatgpt", "gemini"):
            self.note("Usage: /login claude | chatgpt | gemini | github", "warning")
            return
        await self.run_login(key)

    def _current_sub(self) -> str:
        resolved = self.registry.resolve(self.model_ref)
        return resolved[0].key if resolved and resolved[0].kind == KIND_SUBSCRIPTION else ""

    async def run_login(self, key: str) -> None:
        p = self.registry.get(key)
        if p is None:
            self.notify(f"{key} is disabled in settings", severity="warning")
            return
        cmd = p.login_command()  # type: ignore[attr-defined]
        if not cmd:
            self.note(Text(f"{p.name} CLI isn't installed. Install it with:\n  {p.install_hint}", style="yellow"), "warning")  # type: ignore[attr-defined]
            return
        intro = {
            "claude": "Signing in to Claude. A browser window will open; choose your Claude.ai (Pro/Max) account.",
            "chatgpt": "Signing in to ChatGPT. Choose “Sign in with ChatGPT” to use your Plus/Pro plan.",
            "gemini": "The Gemini CLI will open. Pick “Login with Google”, finish in the browser, then type /quit to come back.",
        }[key]
        await self._run_interactive(p.name, cmd, intro)
        st = await self.registry.status(key, refresh=True)
        self.note(Text(f"{p.icon} {p.name}: {'●' if st.ready else '○'} {st.detail}", style="green" if st.ready else "yellow"))
        self.check_providers()

    async def _run_interactive(self, name: str, cmd: list[str], intro: str, heading: str = "") -> int | None:
        """Hand the terminal to an interactive command (sign-in, update), then come
        back. Returns its exit code (None if it couldn't be run here)."""
        try:
            cmd = oscompat.resolve_command(cmd)
        except OSError as exc:
            self.note(str(exc), "error")
            return None
        code: int | None = None
        try:
            with self.suspend():
                bold, plain = ("", "") if oscompat.is_windows() else ("\033[1m", "\033[0m")
                print(f"\n{bold}── shrk · {heading or name + ' sign-in'} ──{plain}\n{intro}\n")
                try:
                    code = subprocess.run(cmd, cwd=self.cwd).returncode
                except (OSError, KeyboardInterrupt) as exc:
                    print(f"\n{exc}")
                try:
                    input("\nPress Enter to return to shrk… ")
                except (EOFError, KeyboardInterrupt):
                    pass
        except SuspendNotSupported:
            return await self._login_elsewhere(name, cmd, intro)
        return code

    async def _login_elsewhere(self, name: str, cmd: list[str], intro: str) -> int | None:
        """Fallback when this terminal can't be handed over: on Windows run the
        sign-in in its own console window and wait; elsewhere say what to run."""
        if not oscompat.is_windows():
            self.note(f"Run this in another terminal, then come back:\n  {subprocess.list2cmdline(cmd)}", "warning")
            return None
        self.note(f"{intro}\nIt opened in a new window; finish there and close it.")
        try:
            proc = subprocess.Popen(cmd, cwd=self.cwd, creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0x10))
            return await asyncio.to_thread(proc.wait)
        except OSError as exc:
            self.note(str(exc), "error")
            return None

    # -- GitHub repos -------------------------------------------------------
    async def github_login(self) -> bool:
        gh = github.gh_binary()
        if not gh:
            self.note(github.GH_INSTALL_HINT, "warning")
            return False
        ok, who = await github.auth_status()
        if ok:
            self.note(f"GitHub: signed in as {who}")
            return True
        await self._run_interactive(
            "GitHub",
            [gh, "auth", "login", "--hostname", "github.com", "--git-protocol", "https", "--web"],
            "Signing in to GitHub. Copy the one-time code, finish in the browser, then come back.",
        )
        ok, who = await github.auth_status()
        self.note(f"GitHub: {'● signed in as ' + who if ok else '○ not signed in'}", "info" if ok else "warning")
        return ok

    async def cmd_repo(self, arg: str) -> None:
        arg = arg.strip()
        if arg.lower() in ("off", "none", "disconnect", "unlink"):
            self.unlink_repo()
            return
        if arg.lower() in ("login", "signin", "sign-in"):
            await self.github_login()
            return
        if arg:
            repo = github.parse_repo(arg)
            if not repo:
                self.note("Usage: /repo owner/name · /repo https://github.com/owner/name · /repo off", "warning")
                return
            await self.link_repo(repo)
            return
        # no argument: sign in if needed, then pick from your repos
        ok, who = await github.auth_status()
        if not ok:
            if not github.gh_binary():
                self.note(github.GH_INSTALL_HINT, "warning")
                return
            if not await self.github_login():
                return
            ok, who = await github.auth_status()
        self.note(Text("loading your GitHub repos…", style="dim italic"))
        repos = await github.list_repos()

        def done(choice: str | None) -> None:
            if choice:
                repo = github.parse_repo(choice)
                if repo:
                    self.run_worker(self.link_repo(repo), group="repo")
                else:
                    self.note(f"Not a GitHub repo: {choice}", "warning")

        self.push_screen(RepoPicker(repos, who, self.session.repo), done)

    async def link_repo(self, repo: str) -> None:
        self.note(Text(f"connecting {repo}…", style="dim italic"))
        path, what = await github.ensure_checkout(repo, self.cwd, self.config.get("github.repos_dir", "") or "")
        if not path:
            self.note(f"Couldn't connect {repo}: {what}", "error")
            return
        self.session.repo = repo
        self.cwd = path
        self.session.cwd = path
        self.session.native.clear()  # engines are tied to a directory
        t = Text()
        t.append("⎇ ", style="bold")
        t.append(repo, style="bold")
        t.append(f"  connected to this chat · {what}", style="dim")
        self.note(t)
        self.update_status()

    def unlink_repo(self) -> None:
        if not self.session.repo:
            self.note("This chat isn't connected to a repo.")
            return
        old = self.session.repo
        self.session.repo = ""
        self.cwd = self.launch_cwd
        self.session.cwd = self.cwd
        self.session.native.clear()
        self.note(f"Disconnected {old}. Working directory: {self.cwd}")
        self.update_status()

    async def cmd_logout(self, arg: str) -> None:
        await self.run_logout((arg or self._current_sub()).lower())

    async def run_logout(self, key: str) -> None:
        p = self.registry.get(key)
        if p is None or not hasattr(p, "logout_command"):
            self.note("Usage: /logout claude | chatgpt", "warning")
            return
        cmd = p.logout_command()  # type: ignore[attr-defined]
        if not cmd:
            if key == "gemini":
                self.note("To sign out of Gemini, delete ~/.gemini/oauth_creds.json (or run /auth inside the Gemini CLI).", "warning")
            return
        code, out, err = await run_capture(cmd, timeout=30)
        self.note((out or err).strip() or f"{p.name}: signed out", "info" if code == 0 else "error")
        await self.registry.status(key, refresh=True)
        self.check_providers()

    def cmd_key(self, arg: str) -> None:
        name = arg.lower().strip()
        aliases = {"claude": "anthropic", "google": "gemini", "gpt": "openai", "chatgpt": "openai"}
        name = aliases.get(name, name)
        if name not in KEY_NAMES:
            self.cmd_settings("keys")
            return

        def done(value: str | None) -> None:
            if value:
                self.keys.set(name, value)
                self.registry.rebuild()
                self.note(f"Saved {KEY_NAMES[name]} key ({self.keys.backend}).")
                self.check_providers()

        self.push_screen(TextPrompt(f"{KEY_NAMES[name]} API key", "paste key", password=True,
                                    help_text=f"Stored in {self.keys.backend}"), done)

    async def cmd_import(self, arg: str) -> None:
        try:
            parts = shlex.split(arg, posix=not oscompat.is_windows())
        except ValueError:
            parts = arg.split()
        parts = [x.strip('"') for x in parts]
        if not parts:
            self.cmd_settings("local")
            return
        target, name = parts[0], (parts[1] if len(parts) > 1 else "")
        if target.startswith(("http://", "https://")):
            name = name or slug(target.split("//", 1)[1].split("/")[0])
            eps = list(self.config.get("local.endpoints", []) or [])
            eps.append({"name": name, "url": target.rstrip("/"), "tools": True})
            self.config.set("local.endpoints", eps)
            self.config.save()
            self.registry.rebuild()
            self.note(f"Added endpoint {name} → {target}. Its models are in /model.")
            self.check_providers()
            return
        self.note(f"Importing {target} into Ollama…")
        ok, msg = await self.import_gguf(target, name)
        self.note(msg, "info" if ok else "error")

    async def import_gguf(self, path: str, name: str) -> tuple[bool, str]:
        src = self._abs(path)
        if not src.is_file():
            return False, f"File not found: {src}"
        ollama = find_binary("ollama")
        if not ollama:
            return False, "Ollama isn't installed: curl -fsSL https://ollama.com/install.sh | sh"
        name = slug(name or src.stem).replace("-", "_") if not name else name
        with tempfile.TemporaryDirectory() as tmp:
            modelfile = Path(tmp) / "Modelfile"
            modelfile.write_text(f'FROM "{src.as_posix()}"\n', encoding="utf-8")
            code, out, err = await run_capture([ollama, "create", name, "-f", str(modelfile)], timeout=1800)
        if code != 0:
            return False, (err or out).strip().splitlines()[-1] if (err or out).strip() else f"ollama create failed ({code})"
        self.registry.rebuild()
        for p in self.registry.providers.values():
            p._model_cache = None  # type: ignore[attr-defined]
        return True, f"Imported as ollama model “{name}”. Pick it with /model (ollama (local))."

    # -- updates -----------------------------------------------------------
    @work(group="update-check")
    async def check_for_update(self) -> None:
        """Quiet startup check (at most once a day)."""
        newer = await updater.newer_version_if_due()
        if newer:
            t = Text("⬆ ", style="bold green")
            t.append(f"shrk {newer} is out", style="bold")
            t.append(f" (you have {__version__}). Type /update to install it.", style="dim")
            self.note(t)

    @work(exclusive=True, group="update")
    async def cmd_update(self, arg: str = "") -> None:
        self.note(Text("Checking for updates…", style="dim"))
        try:
            release = await updater.latest_release()
        except Exception as exc:  # network, rate limit, no releases
            self.note(f"Couldn't check for updates: {exc}", "warning")
            return
        updater.remember_check(release.version)
        force = arg.strip().lower() in ("force", "reinstall", "--force")
        if not updater.is_newer(release.version) and not force:
            self.note(Text(f"● shrk {__version__} is the latest version.", style="green"))
            return
        plan = updater.plan_update(release)
        body = Text()
        if updater.is_newer(release.version):
            body.append(f"shrk {release.version} is out", style="bold")
            body.append(f" (you have {__version__})\n", style="dim")
        else:
            body.append(f"Reinstall shrk {release.version}\n", style="bold")
        notes = updater.short_notes(release.notes)
        if notes:
            body.append(f"\n{notes}\n", style="")
        body.append(f"\n{release.url}\n", style="dim")
        body.append(f"\nInstalled as: {plan.how}\n", style="dim")
        if plan.command is None:
            body.append(f"\n{plan.manual}\n", style="bold")
            self.push_screen(InfoDialog("Update available", body))
            return
        if not await self.push_screen_wait(ConfirmDialog("Update shrk?", body, yes="Update now")):
            return
        code = await self._run_interactive(
            "shrk", plan.command,
            f"Updating to shrk {release.version}. When it finishes, quit shrk (ctrl+q) and start it again.",
            heading=f"update to {release.version}",
        )
        if code == 0:
            self.note(Text(f"⬆ Updated to {release.version}. Restart shrk (ctrl+q, then run shrk) to use it.", style="bold green"))
        elif code is not None:
            self.note(f"The update didn't finish (exit code {code}). Scroll up in the terminal for the error, or run: shrk --update", "warning")

    # -- doctor / help ---------------------------------------------------
    @work(group="doctor")
    async def cmd_doctor(self) -> None:
        statuses = await self.registry.all_status(refresh=True)
        table = Table(box=None, padding=(0, 2), show_header=True, header_style="bold")
        table.add_column("")
        table.add_column("Provider")
        table.add_column("Type", style="dim")
        table.add_column("Status")
        table.add_column("Fix", style="dim")
        for key, st in statuses.items():
            p = self.registry.get(key)
            if p is None:
                continue
            table.add_row(
                Text(p.icon, style=f"bold {p.color}"), Text(p.name), Text(KIND_SHORT.get(p.kind, p.kind)),
                Text(("● " if st.ready else "○ ") + st.detail, style="green" if st.ready else "yellow"),
                Text(st.fix if not st.ready else ""),
            )
        extra = Text("\n")
        for tool, hint in (("node", "Node 20+ (for Codex and Gemini CLIs): https://nodejs.org or nvm"),
                           ("ollama", "Ollama (optional, local models)")):
            found = find_binary(tool)
            extra.append(("● " if found else "○ ") + f"{tool}: {found or 'not found — ' + hint}\n",
                         style="green" if found else "dim")
        extra.append(f"\nAPI keys: {self.keys.backend}\nConfig: {self.config.path}\n", style="dim")
        from rich.console import Group

        self.push_screen(InfoDialog("Doctor", Group(table, extra)))

    def cmd_help(self) -> None:
        table = Table(box=None, padding=(0, 2), show_header=False)
        table.add_column(style="bold")
        table.add_column(style="dim")
        for c in COMMANDS:
            table.add_row(Text(c.usage or c.name), Text(c.help))  # plain Text: "[tab]" isn't markup
        kb = self.config.get("keybindings", {})
        keys = Text("\nShortcuts\n", style="bold")
        keys.append(
            f"  {kb.get('model_picker') or 'ctrl+k'} model · {kb.get('settings') or 'ctrl+s'} settings · "
            f"{kb.get('new_chat') or 'ctrl+n'} new chat · {kb.get('history') or 'ctrl+r'} history · "
            f"{kb.get('cancel') or 'escape'} stop · ctrl+p command palette · ctrl+q quit\n",
            style="dim",
        )
        keys.append("\nModel refs look like ", style="dim")
        keys.append("claude:opus  chatgpt:default  gemini:gemini-2.5-pro  openrouter:<id>  local-ollama:<model>", style="bold")
        from rich.console import Group

        self.push_screen(InfoDialog("Help", Group(table, keys)))


def build_app(config: Config, cwd: str, model: str | None = None) -> ShrkApp:
    """Subclass with bindings taken from the config."""
    kb = config.get("keybindings", {}) or {}

    def key(name: str, default: str) -> str:
        value = str(kb.get(name) or "").strip()  # a cleared shortcut falls back instead of crashing
        return value or default

    bindings = [
        Binding(key("model_picker", "ctrl+k"), "model_picker", "Model", priority=True),
        Binding(key("settings", "ctrl+s"), "settings", "Settings", priority=True),
        Binding(key("new_chat", "ctrl+n"), "new_chat", "New", priority=True),
        Binding(key("history", "ctrl+r"), "history", "History", priority=True),
        Binding(key("paste_image", "alt+v"), "paste_image", "Paste image", priority=True),
        Binding(key("cancel", "escape"), "cancel", "Stop", show=False),
        Binding("ctrl+q", "quit", "Quit", priority=True),
    ]
    cls = type("ShrkApp", (ShrkApp,), {"BINDINGS": bindings, "__module__": __name__})
    return cls(config, cwd, model)
