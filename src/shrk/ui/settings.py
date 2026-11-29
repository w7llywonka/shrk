"""/settings: every option, editable and saved as you go."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from rich.text import Text
from textual import on, work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widget import Widget
from textual.widgets import Button, Input, Label, Select, Static, Switch, TabbedContent, TabPane, TextArea

from .. import __version__
from ..config import CONFIG_FILE, DATA_DIR, DEFAULTS
from ..keystore import KEY_NAMES, mask
from .theme import BUILTIN_PREFERRED, CUSTOM_THEMES


def _home_short(path) -> str:
    from pathlib import Path

    home = str(Path.home())
    p = str(path)
    return "~" + p[len(home):] if p.startswith(home) else p

if TYPE_CHECKING:
    from ..app import ShrkApp


@dataclass
class Field:
    path: str
    label: str
    kind: str = "str"  # str | int | bool | choice | list | text
    choices: list[tuple[str, str]] | None = None  # (label, value)
    help: str = ""
    rebuild: bool = False  # providers need rebuilding after change


PERMISSION_CHOICES = [
    ("Ask before edits and commands", "ask"),
    ("Auto-approve edits, ask for commands", "auto-edit"),
    ("Full auto (no prompts)", "full-auto"),
    ("Read-only (never edit or run)", "read-only"),
]

CLAUDE_MODES = [
    ("acceptEdits — edit files, no shell prompts", "acceptEdits"),
    ("auto — Claude decides with safety checks", "auto"),
    ("manual — deny anything that needs approval", "manual"),
    ("dontAsk — only pre-allowed tools", "dontAsk"),
    ("plan — read-only planning", "plan"),
    ("bypassPermissions — everything allowed", "bypassPermissions"),
]
CODEX_SANDBOX = [
    ("workspace-write — edit the project folder", "workspace-write"),
    ("read-only", "read-only"),
    ("danger-full-access — no sandbox", "danger-full-access"),
]
def codex_effort_choices(current: str = "") -> list[tuple[str, str]]:
    """What this ChatGPT account's models accept ("minimal" isn't valid everywhere)."""
    from ..providers.codex_sub import known_efforts

    values = ["default", *known_efforts()]
    if current and current not in values:  # keep a value set by hand selectable
        values.append(current)
    return [(x, x) for x in values]
GEMINI_APPROVAL = [
    ("auto_edit — edits allowed, shell blocked", "auto_edit"),
    ("default — anything needing approval is blocked", "default"),
    ("yolo — everything allowed", "yolo"),
]


class SettingsScreen(ModalScreen[None]):
    BINDINGS = [Binding("escape", "close", "Close")]

    def __init__(self, app_ref: "ShrkApp", tab: str = "general") -> None:
        super().__init__(classes="modal")
        self.app_ref = app_ref
        self.cfg = app_ref.config
        self.fields: dict[str, Field] = {}
        self.start_tab = tab
        self._n = 0
        self._dirty_rebuild = False

    # ------------------------------------------------------------ helpers
    def _wid(self, f: Field) -> str:
        self._n += 1
        wid = f"cfg-{self._n}"
        self.fields[wid] = f
        return wid

    def row(self, f: Field) -> Widget:
        value = self.cfg.get(f.path)
        wid = self._wid(f)
        if f.kind == "bool":
            control: Widget = Switch(value=bool(value), id=wid)
        elif f.kind == "choice":
            options = list(f.choices or [])
            if value not in [v for _, v in options]:
                options.append((str(value), value))
            control = Select(options, value=value, allow_blank=False, id=wid)
        elif f.kind == "list":
            control = Input(", ".join(map(str, value or [])), id=wid)
        elif f.kind == "text":
            control = TextArea(str(value or ""), id=wid, classes="setting-text")
        else:
            control = Input(str(value if value is not None else ""), id=wid, type="integer" if f.kind == "int" else "text")
        parts: list[Widget] = [Label(f.label, classes="setting-label")]
        if f.help:
            parts.append(Static(Text(f.help, style="dim"), classes="setting-help"))
        return Horizontal(Vertical(*parts, classes="setting-left"), control, classes="setting-row")

    def section(self, title: str) -> Static:
        return Static(Text(title, style="bold"), classes="settings-section")

    # ------------------------------------------------------------ layout
    def compose(self) -> ComposeResult:
        themes = [(t.name, t.name) for t in CUSTOM_THEMES] + [
            (n, n) for n in BUILTIN_PREFERRED if n in self.app_ref.available_themes
        ]
        with Vertical(classes="dialog", id="settings"):
            yield Static(Text("Settings", style="bold"), classes="dialog-title")
            with TabbedContent(initial=self.start_tab):
                with TabPane("General", id="general"):
                    with VerticalScroll():
                        yield self.row(Field("general.default_model", "Default model", help="provider:model, e.g. claude:opus, chatgpt:default, openrouter:meta-llama/llama-3.3-70b-instruct"))
                        yield self.row(Field("general.carry_context_on_switch", "Carry conversation when switching models", "bool", help="Send earlier turns to the new model so it can pick up where the last left off"))
                        yield self.row(Field("general.save_history", "Save conversations", "bool", help=f"Stored in {_home_short(DATA_DIR / 'sessions')}"))
                        yield self.row(Field("general.max_tool_rounds", "Max tool rounds per reply", "int", help="API/local models only"))
                        yield self.row(Field("general.system_prompt", "Custom instructions", "text", help="Added to every model's system prompt"))
                        yield self.row(Field("general.check_updates", "Check for updates", "bool", help="Look for a new shrk release once a day at startup (/update installs it)"))
                        yield self.row(Field("general.web_search", "Web search", "bool", help="Let models search and read web pages (Claude, ChatGPT and API/local models)"))
                        yield Button(f"Check for updates now (v{__version__})", id="check-update")
                        yield self.row(Field("github.repos_dir", "Folder for /repo clones", help="Repos you connect with /repo are cloned here unless you're already inside them"))
                with TabPane("Appearance", id="appearance"):
                    with VerticalScroll():
                        yield self.row(Field("appearance.theme", "Theme", "choice", themes))
                        yield self.row(Field("appearance.compact", "Compact layout", "bool"))
                        yield self.row(Field("appearance.show_thinking", "Show model thinking", "bool"))
                        yield self.row(Field("appearance.show_tool_output", "Show tool calls", "bool"))
                        yield self.row(Field("appearance.show_timestamps", "Show timestamps", "bool"))
                        yield self.row(Field("appearance.banner", "Show banner on new chat", "bool"))
                        yield self.row(Field("appearance.animations", "Animations", "bool", help="Waves, bobbing shark and bubbles. Applies on next start"))
                        yield self.row(Field("appearance.sidebars", "Usage sidebars", "bool", help="Token graph on the left, usage meters on the right (needs a terminal at least 120 columns wide)"))
                        yield self.row(Field("appearance.logo", "Banner logo", "choice", [("Pixel shark", "shark"), ("Pixel kitten", "kitten"), ("None (wordmark only)", "none")], help="Shown on the next new chat (ctrl+n)"))
                with TabPane("Subscriptions", id="subscriptions"):
                    with VerticalScroll():
                        yield Static(Text(
                            "Subscriptions run through each provider's official CLI, so your Claude, ChatGPT and Google plans "
                            "are used directly with no API billing.", style="dim"), classes="settings-note")
                        for key, title, extra in (
                            ("claude", "✻ Claude  (Pro / Max)", [Field("subscriptions.claude.permission_mode", "Permission mode", "choice", CLAUDE_MODES)]),
                            ("chatgpt", "◎ ChatGPT  (Plus / Pro / Team)", [
                                Field("subscriptions.chatgpt.sandbox", "Sandbox", "choice", CODEX_SANDBOX),
                                Field("subscriptions.chatgpt.reasoning_effort", "Reasoning effort", "choice",
                                      codex_effort_choices(str(self.cfg.get("subscriptions.chatgpt.reasoning_effort", "") or ""))),
                            ]),
                            ("gemini", "✦ Gemini  (Google account / AI Pro)", [Field("subscriptions.gemini.approval_mode", "Approval mode", "choice", GEMINI_APPROVAL)]),
                        ):
                            yield self.section(title)
                            yield Static("checking…", id=f"sub-status-{key}", classes="sub-status")
                            with Horizontal(classes="button-row"):
                                yield Button("Sign in", id=f"login-{key}", variant="primary")
                                yield Button("Sign out", id=f"logout-{key}")
                            yield self.row(Field(f"subscriptions.{key}.enabled", "Enabled", "bool", rebuild=True))
                            for f in extra:
                                yield self.row(f)
                            yield self.row(Field(f"subscriptions.{key}.models", "Models", "list", help="Comma-separated; 'default' lets the CLI choose"))
                            yield self.row(Field(f"subscriptions.{key}.binary", "CLI path", help="Name on PATH or full path", rebuild=True))
                            yield self.row(Field(f"subscriptions.{key}.extra_args", "Extra CLI arguments"))
                with TabPane("API keys", id="keys"):
                    with VerticalScroll():
                        yield Static(Text(f"Keys are stored in: {self.app_ref.keys.backend}. Environment variables override them.", style="dim"), classes="settings-note")
                        for name, section in (("anthropic", "anthropic"), ("openai", "openai"), ("gemini", "gemini"), ("openrouter", "openrouter")):
                            yield self.section(KEY_NAMES[name])
                            yield Static(self._key_text(name), id=f"key-status-{name}", classes="sub-status")
                            with Horizontal(classes="key-row"):
                                yield Input(placeholder="paste a new key", password=True, id=f"key-input-{name}")
                                yield Button("Save", id=f"key-save-{name}", variant="primary")
                                yield Button("Remove", id=f"key-del-{name}", variant="error")
                            yield self.row(Field(f"api.{section}.enabled", "Enabled", "bool", rebuild=True))
                            yield self.row(Field(f"api.{section}.base_url", "Base URL", rebuild=True))
                        yield self.row(Field("api.openrouter.favorites", "OpenRouter favourites", "list", help="Model ids pinned to the top of /model"))
                        yield self.row(Field("api.anthropic.max_tokens", "Anthropic max output tokens", "int"))
                with TabPane("Local", id="local"):
                    with VerticalScroll(id="local-scroll"):
                        yield Static(Text("Any OpenAI-compatible server works: Ollama, LM Studio, llama.cpp, vLLM, Jan, LocalAI…", style="dim"), classes="settings-note")
                        yield self.section("Endpoints")
                        yield Vertical(id="endpoint-list")
                        yield self.section("Add endpoint")
                        with Horizontal(classes="key-row"):
                            yield Input(placeholder="name (e.g. llamacpp)", id="ep-name")
                            yield Input(placeholder="http://localhost:8080/v1", id="ep-url")
                            yield Button("Add", id="ep-add", variant="primary")
                        yield self.section("Import a GGUF model into Ollama")
                        with Horizontal(classes="key-row"):
                            yield Input(placeholder="/path/to/model.gguf", id="gguf-path")
                            yield Input(placeholder="model name", id="gguf-name")
                            yield Button("Import", id="gguf-import", variant="primary")
                        yield Static("", id="gguf-status", classes="sub-status")
                with TabPane("Agent", id="agent"):
                    with VerticalScroll():
                        yield self.row(Field("agent.permission_mode", "Tool permissions (API & local models)", "choice", PERMISSION_CHOICES,
                                             help="Subscription engines use their own setting under Subscriptions"))
                with TabPane("Shortcuts", id="keybindings"):
                    with VerticalScroll():
                        yield Static(Text("Textual key names, e.g. ctrl+k, f2, alt+m. Applied on next start.", style="dim"), classes="settings-note")
                        for k in DEFAULTS["keybindings"]:
                            yield self.row(Field(f"keybindings.{k}", k.replace("_", " ").capitalize()))
                with TabPane("Advanced", id="advanced"):
                    with Vertical():
                        yield Static(Text(f"Raw config: {CONFIG_FILE}", style="dim"), classes="settings-note")
                        yield TextArea(self.cfg.to_toml(), language=None, id="raw-toml", classes="raw-toml")
                        with Horizontal(classes="button-row"):
                            yield Button("Save TOML", id="raw-save", variant="primary")
                            yield Button("Reload", id="raw-reload")
                            yield Button("Reset to defaults", id="raw-reset", variant="error")
                        yield Static("", id="raw-status", classes="sub-status")
            yield Static(Text("changes save automatically · tab/shift+tab move · esc close", style="dim"), classes="dialog-hint")

    def on_mount(self) -> None:
        self.render_endpoints()
        self.refresh_sub_status()

    # ------------------------------------------------------------ status
    def _key_text(self, name: str) -> Text:
        val = self.app_ref.keys.get(name)
        src = self.app_ref.keys.source(name)
        if not val:
            return Text("○ not set", style="yellow")
        return Text(f"● {mask(val)}  ({src})", style="green")

    @work(exclusive=True, group="sub-status")
    async def refresh_sub_status(self) -> None:
        for key in ("claude", "chatgpt", "gemini"):
            st = await self.app_ref.registry.status(key, refresh=True)
            t = Text()
            t.append("● " if st.ready else "○ ", style="green" if st.ready else "yellow")
            t.append(st.detail)
            if st.fix and not st.ready:
                t.append(f"   → {st.fix}", style="dim")
            try:
                self.query_one(f"#sub-status-{key}", Static).update(t)
            except Exception:
                return

    def render_endpoints(self) -> None:
        box = self.query_one("#endpoint-list", Vertical)
        box.remove_children()
        eps = self.cfg.get("local.endpoints", []) or []
        if not eps:
            box.mount(Static(Text("No endpoints.", style="dim")))
        for i, ep in enumerate(eps):
            t = Text()
            t.append(f"⌂ {ep.get('name')}", style="bold")
            t.append(f"  {ep.get('url')}", style="dim")
            box.mount(
                Horizontal(
                    Static(t, classes="ep-label"),
                    Button("tools on" if ep.get("tools", True) else "tools off", id=f"ep-tools-{i}"),
                    Button("Remove", id=f"ep-del-{i}", variant="error"),
                    classes="ep-row",
                )
            )

    # ------------------------------------------------------------ changes
    def _apply(self, f: Field, value: Any) -> None:
        self.cfg.set(f.path, value)
        self.cfg.save()
        if f.rebuild or f.path.startswith(("subscriptions.", "api.", "local.")):
            self._dirty_rebuild = True
        self.app_ref.apply_config(rebuild=False)

    @on(Switch.Changed)
    def _switch(self, event: Switch.Changed) -> None:
        f = self.fields.get(event.switch.id or "")
        if f:
            self._apply(f, event.value)

    @on(Select.Changed)
    def _select(self, event: Select.Changed) -> None:
        f = self.fields.get(event.select.id or "")
        if f and event.value is not Select.BLANK:
            self._apply(f, event.value)

    @on(Input.Changed)
    def _input(self, event: Input.Changed) -> None:
        f = self.fields.get(event.input.id or "")
        if not f:
            return
        if f.kind == "int":
            try:
                self._apply(f, int(event.value))
            except ValueError:
                pass
        elif f.kind == "list":
            self._apply(f, [x.strip() for x in event.value.split(",") if x.strip()])
        else:
            self._apply(f, event.value)

    @on(TextArea.Changed)
    def _textarea(self, event: TextArea.Changed) -> None:
        f = self.fields.get(event.text_area.id or "")
        if f:
            self._apply(f, event.text_area.text)

    @on(Button.Pressed)
    async def _button(self, event: Button.Pressed) -> None:
        bid = event.button.id or ""
        keys = self.app_ref.keys
        if bid == "check-update":
            self.action_close()
            self.app_ref.cmd_update()
        elif bid.startswith("login-"):
            await self.app_ref.run_login(bid.removeprefix("login-"))
            self.refresh_sub_status()
        elif bid.startswith("logout-"):
            await self.app_ref.run_logout(bid.removeprefix("logout-"))
            self.refresh_sub_status()
        elif bid.startswith("key-save-"):
            name = bid.removeprefix("key-save-")
            inp = self.query_one(f"#key-input-{name}", Input)
            if inp.value.strip():
                keys.set(name, inp.value)
                inp.value = ""
                self._dirty_rebuild = True
                self.notify(f"Saved {name} key")
            self.query_one(f"#key-status-{name}", Static).update(self._key_text(name))
        elif bid.startswith("key-del-"):
            name = bid.removeprefix("key-del-")
            keys.delete(name)
            self._dirty_rebuild = True
            self.query_one(f"#key-status-{name}", Static).update(self._key_text(name))
        elif bid == "ep-add":
            name = self.query_one("#ep-name", Input).value.strip()
            url = self.query_one("#ep-url", Input).value.strip()
            if not name or not url.startswith(("http://", "https://")):
                self.notify("Give the endpoint a name and an http(s) URL", severity="warning")
                return
            eps = list(self.cfg.get("local.endpoints", []) or [])
            eps.append({"name": name, "url": url.rstrip("/"), "tools": True})
            self.cfg.set("local.endpoints", eps)
            self.cfg.save()
            self._dirty_rebuild = True
            self.query_one("#ep-name", Input).value = ""
            self.query_one("#ep-url", Input).value = ""
            self.render_endpoints()
        elif bid.startswith("ep-del-") or bid.startswith("ep-tools-"):
            i = int(bid.rsplit("-", 1)[1])
            eps = list(self.cfg.get("local.endpoints", []) or [])
            if i < len(eps):
                if bid.startswith("ep-del-"):
                    eps.pop(i)
                else:
                    eps[i] = {**eps[i], "tools": not eps[i].get("tools", True)}
                self.cfg.set("local.endpoints", eps)
                self.cfg.save()
                self._dirty_rebuild = True
                self.render_endpoints()
        elif bid == "gguf-import":
            path = self.query_one("#gguf-path", Input).value.strip()
            name = self.query_one("#gguf-name", Input).value.strip()
            status = self.query_one("#gguf-status", Static)
            status.update(Text("importing… (this can take a minute)", style="dim italic"))
            ok, msg = await self.app_ref.import_gguf(path, name)
            status.update(Text(("● " if ok else "✗ ") + msg, style="green" if ok else "red"))
        elif bid == "raw-save":
            ta = self.query_one("#raw-toml", TextArea)
            st = self.query_one("#raw-status", Static)
            try:
                self.cfg.replace_from_toml(ta.text)
            except Exception as exc:
                st.update(Text(f"✗ {exc}", style="red"))
                return
            self.cfg.save()
            self._dirty_rebuild = True
            self.app_ref.apply_config(rebuild=True)
            st.update(Text("● saved — reopen /settings to see changes in the other tabs", style="green"))
        elif bid == "raw-reload":
            self.query_one("#raw-toml", TextArea).text = self.cfg.to_toml()
        elif bid == "raw-reset":
            self.cfg.replace_from_toml("")
            self.cfg.save()
            self._dirty_rebuild = True
            self.app_ref.apply_config(rebuild=True)
            self.query_one("#raw-toml", TextArea).text = self.cfg.to_toml()
            self.query_one("#raw-status", Static).update(Text("● reset to defaults", style="green"))

    def action_close(self) -> None:
        self.app_ref.apply_config(rebuild=self._dirty_rebuild)
        self.dismiss(None)
