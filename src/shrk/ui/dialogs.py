"""Small modal dialogs: permission prompt, history, text input, info, confirm."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from rich.syntax import Syntax
from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Input, OptionList, Static
from textual.widgets.option_list import Option

from ..session import Session

ARM_DELAY = 0.5  # seconds a yes/no dialog ignores keys after opening


class _Armed:
    """Ignore keys for a moment after the dialog opens, so letters (or Enter)
    the user was already typing into the prompt can't answer it."""

    def on_mount(self) -> None:
        self._armed_at = time.monotonic() + ARM_DELAY

    def armed(self) -> bool:
        return time.monotonic() >= getattr(self, "_armed_at", 0)


class PermissionDialog(_Armed, ModalScreen[str]):
    """Returns 'allow', 'always' or 'deny'."""

    BINDINGS = [
        Binding("y", "choose('allow')", "Allow"),
        Binding("a", "choose('always')", "Always"),
        Binding("n,escape", "choose('deny')", "Deny"),
    ]

    def __init__(self, tool: str, summary: str, args: dict[str, Any]) -> None:
        super().__init__(classes="modal")
        self.tool = tool
        self.summary = summary
        self.args = args

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog", id="permission"):
            title = Text()
            title.append("⛨ Permission needed  ", style="bold yellow")
            title.append(self.tool, style="bold")
            yield Static(title, classes="dialog-title")
            if self.tool == "bash":
                body: Any = Syntax(self.args.get("command", ""), "bash", word_wrap=True, background_color="default")
            elif self.tool == "edit_file":
                body = Text()
                body.append(f"{self.args.get('path', '')}\n", style="bold")
                for line in str(self.args.get("old_string", "")).splitlines()[:15]:
                    body.append(f"- {line}\n", style="red")
                for line in str(self.args.get("new_string", "")).splitlines()[:15]:
                    body.append(f"+ {line}\n", style="green")
            elif self.tool == "write_file":
                content = str(self.args.get("content", ""))
                body = Text(f"{self.args.get('path', '')}  ({len(content)} chars)\n", style="bold")
                body.append("\n".join(content.splitlines()[:20]), style="dim")
            else:
                body = Syntax(json.dumps(self.args, indent=2)[:3000], "json", background_color="default")
            with VerticalScroll(classes="permission-body"):
                yield Static(body)
            with Horizontal(classes="dialog-buttons"):
                yield Button("Allow  [y]", id="allow", variant="success")
                yield Button(f"Always allow {self.tool}  [a]", id="always", variant="primary")
                yield Button("Deny  [n]", id="deny", variant="error")

    @on(Button.Pressed)
    def _pressed(self, event: Button.Pressed) -> None:
        if self.armed():
            self.dismiss(event.button.id or "deny")

    def action_choose(self, choice: str) -> None:
        if self.armed() or choice == "deny":
            self.dismiss(choice)


class TextPrompt(ModalScreen[str | None]):
    BINDINGS = [Binding("escape", "dismiss(None)", "Cancel")]

    def __init__(self, title: str, placeholder: str = "", password: bool = False, help_text: str = "", value: str = "") -> None:
        super().__init__(classes="modal")
        self.title_text = title
        self.placeholder = placeholder
        self.password = password
        self.help_text = help_text
        self.value = value

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog small"):
            yield Static(Text(self.title_text, style="bold"), classes="dialog-title")
            if self.help_text:
                yield Static(Text(self.help_text, style="dim"), classes="dialog-help")
            yield Input(value=self.value, placeholder=self.placeholder, password=self.password, id="prompt-input")
            yield Static(Text("enter to save · esc to cancel", style="dim"), classes="dialog-hint")

    @on(Input.Submitted)
    def _submit(self, event: Input.Submitted) -> None:
        self.dismiss(event.value)


class HistoryPicker(ModalScreen[Path | None]):
    BINDINGS = [Binding("escape", "dismiss(None)", "Close")]

    def __init__(self, files: list[Path]) -> None:
        super().__init__(classes="modal")
        self.files = files

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog", id="history"):
            yield Static(Text("Resume a conversation", style="bold"), classes="dialog-title")
            ol = OptionList(id="history-list")
            yield ol
            yield Static(Text("enter to open · esc to close", style="dim"), classes="dialog-hint")

    def on_mount(self) -> None:
        ol = self.query_one(OptionList)
        if not self.files:
            ol.add_option(Option(Text("No saved conversations yet.", style="dim"), disabled=True))
            return
        for i, path in enumerate(self.files):
            try:
                s = Session.load(path)
            except Exception:
                continue
            t = Text()
            t.append(time.strftime("%b %d %H:%M", time.localtime(path.stat().st_mtime)), style="dim")
            t.append(f"  {s.title}", style="bold")
            models = sorted({f"{m.provider}" for m in s.messages if m.role == "assistant" and m.provider})
            t.append(f"  {len(s.messages)} msgs", style="dim")
            if models:
                t.append(f"  {', '.join(models)}", style="dim italic")
            ol.add_option(Option(t, id=str(i)))
        if ol.option_count:
            ol.highlighted = 0  # so Enter opens the newest chat straight away
        ol.focus()

    @on(OptionList.OptionSelected)
    def _selected(self, event: OptionList.OptionSelected) -> None:
        if event.option.id is not None:
            self.dismiss(self.files[int(event.option.id)])


class InfoDialog(ModalScreen[None]):
    BINDINGS = [Binding("escape,enter,q", "dismiss(None)", "Close")]

    def __init__(self, title: str, body: Any) -> None:
        super().__init__(classes="modal")
        self.title_text = title
        self.body = body

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog", id="info"):
            yield Static(Text(self.title_text, style="bold"), classes="dialog-title")
            with VerticalScroll():
                yield Static(self.body)
            yield Static(Text("esc to close", style="dim"), classes="dialog-hint")


class ConfirmDialog(_Armed, ModalScreen[bool]):
    """Yes/no question. Returns True for yes."""

    BINDINGS = [Binding("y", "answer(True)", "Yes"), Binding("n,escape", "answer(False)", "No")]

    def __init__(self, title: str, body: Any, yes: str = "Yes", no: str = "Not now") -> None:
        super().__init__(classes="modal")
        self.title_text = title
        self.body = body
        self.yes = yes
        self.no = no

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog", id="confirm"):
            yield Static(Text(self.title_text, style="bold"), classes="dialog-title")
            with VerticalScroll():
                yield Static(self.body)
            with Horizontal(classes="dialog-buttons"):
                yield Button(f"{self.yes}  [y]", id="yes", variant="success")
                yield Button(f"{self.no}  [n]", id="no")

    @on(Button.Pressed)
    def _pressed(self, event: Button.Pressed) -> None:
        if self.armed():
            self.dismiss(event.button.id == "yes")

    def action_answer(self, yes: bool) -> None:
        if self.armed() or not yes:
            self.dismiss(yes)


class RepoPicker(ModalScreen[str | None]):
    """Pick one of your GitHub repos (or type owner/name)."""

    BINDINGS = [
        Binding("escape", "dismiss(None)", "Close"),
        Binding("down", "move(1)", show=False),
        Binding("up", "move(-1)", show=False),
    ]

    def __init__(self, repos: list[dict], account: str, current: str = "") -> None:
        super().__init__(classes="modal")
        self.repos = repos
        self.account = account
        self.current = current

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog", id="repo-picker"):
            yield Static(Text(f"Connect a GitHub repo  ·  signed in as {self.account}", style="bold"), classes="dialog-title")
            yield Input(placeholder="Search your repos, or type owner/name", id="repo-search")
            yield OptionList(id="repo-list")
            yield Static(Text("enter connect · esc close · the chat will work inside this repo", style="dim"), classes="dialog-hint")

    def on_mount(self) -> None:
        self._fill("")

    def _fill(self, query: str) -> None:
        ol = self.query_one("#repo-list", OptionList)
        ol.clear_options()
        q = query.lower().strip()
        for r in self.repos:
            name = r.get("nameWithOwner", "")
            desc = r.get("description") or ""
            if q and q not in name.lower() and q not in desc.lower():
                continue
            t = Text()
            t.append("✓ " if name == self.current else "  ", style="bold green")
            t.append(name, style="bold")
            if r.get("isPrivate"):
                t.append("  private", style="dim italic")
            if desc:
                t.append(f"  {desc[:70]}", style="dim")
            ol.add_option(Option(t, id=name))
        if ol.option_count:
            ol.highlighted = 0
        elif not self.repos:
            ol.add_option(Option(Text("No repos found. Type owner/name to connect any repo.", style="dim"), disabled=True))

    @on(Input.Changed, "#repo-search")
    def _search(self, event: Input.Changed) -> None:
        self._fill(event.value)

    @on(Input.Submitted, "#repo-search")
    def _submit(self, event: Input.Submitted) -> None:
        ol = self.query_one("#repo-list", OptionList)
        typed = event.value.strip()
        opt = ol.highlighted_option
        exact = next((r["nameWithOwner"] for r in self.repos if r.get("nameWithOwner", "").lower() == typed.lower()), None)
        if exact:
            self.dismiss(exact)
        elif opt is not None and opt.id:  # partial text: take the highlighted match
            self.dismiss(opt.id)
        elif "/" in typed:  # nothing matches: connect any repo by owner/name or URL
            self.dismiss(typed)

    @on(OptionList.OptionSelected, "#repo-list")
    def _selected(self, event: OptionList.OptionSelected) -> None:
        if event.option.id:
            self.dismiss(event.option.id)

    def action_move(self, delta: int) -> None:
        ol = self.query_one("#repo-list", OptionList)
        ol.action_cursor_down() if delta > 0 else ol.action_cursor_up()
