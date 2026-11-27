"""Small modal dialogs: permission prompt, history, text input, info."""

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


class PermissionDialog(ModalScreen[str]):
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
        self.dismiss(event.button.id or "deny")

    def action_choose(self, choice: str) -> None:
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
