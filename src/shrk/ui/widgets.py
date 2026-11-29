"""Chat widgets: message bubbles, tool-call rows, status bar, command popup."""

from __future__ import annotations

import time
from typing import Any

from rich.text import Text
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.markup import escape
from textual.widgets import Collapsible, Markdown, OptionList, Static
from textual.widgets.option_list import Option

from .font import render_word
from .logo import render as logo_render
from .theme import BODY, CHEEK


def gradient(text: str, start: str, end: str) -> Text:
    """Left-to-right colour gradient for headings."""

    def rgb(h: str) -> tuple[int, int, int]:
        h = h.lstrip("#")
        return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)

    a, b = rgb(start), rgb(end)
    out = Text()
    n = max(len(text) - 1, 1)
    for i, ch in enumerate(text):
        t = i / n
        c = tuple(round(a[k] + (b[k] - a[k]) * t) for k in range(3))
        out.append(ch, style=f"bold #{c[0]:02x}{c[1]:02x}{c[2]:02x}")
    return out


def mix(a: str, b: str, t: float) -> str:
    ca = [int(a.lstrip("#")[i : i + 2], 16) for i in (0, 2, 4)]
    cb = [int(b.lstrip("#")[i : i + 2], 16) for i in (0, 2, 4)]
    c = [round(ca[k] + (cb[k] - ca[k]) * t) for k in range(3)]
    return f"#{c[0]:02x}{c[1]:02x}{c[2]:02x}"


BUBBLES = ("°", "o", "∘", "°")


def _banner_sizes(app) -> tuple[bool, int]:
    width, height = app.size
    return (width >= 140 and height >= 46), (2 if width >= 100 else 1)


class _BannerArt(Static):
    def __init__(self, mascot: str) -> None:
        super().__init__()
        self.mascot = mascot

    def render(self) -> Text:
        big, _ = _banner_sizes(self.app)
        lines = logo_render("pink", self.mascot, scale=2 if big else 1) if self.mascot != "none" else []
        return Text("\n").join(lines)


class _Bubbles(Static):
    """Only this narrow strip animates, so redraws stay tiny."""

    def __init__(self, animate: bool) -> None:
        super().__init__()
        self.animated = animate
        self.frame = 0

    def on_mount(self) -> None:
        if self.animated:
            self.set_interval(0.7, self._tick)

    def _tick(self) -> None:
        self.frame += 1
        self.refresh(layout=False)

    def render(self) -> Text:
        big, _ = _banner_sizes(self.app)
        rows = 20 if big else 10
        width = 5
        grid = [[" "] * width for _ in range(rows)]
        if self.animated:
            base = max(rows // 2, 4)
            for k in range(3):
                r = base - ((self.frame + k * 3) % (base + 1))
                if 0 <= r < rows:
                    grid[r][(k * 2 + self.frame // 3) % (width - 1)] = BUBBLES[(k + self.frame) % len(BUBBLES)]
        return Text("\n".join("".join(row) for row in grid), style=BODY)


class _BannerText(Static):
    def __init__(self, subtitle: str) -> None:
        super().__init__()
        self.subtitle = subtitle

    def render(self) -> Text:
        big, scale = _banner_sizes(self.app)
        dark = getattr(getattr(self.app, "current_theme", None), "dark", True)
        start, end = (CHEEK, BODY) if self.app.theme == "shrk-reef" else (BODY, CHEEK)
        word = render_word("shrk", start, end, "#1B3A55" if dark else "#C9DCEA", scale=scale)
        rows = 20 if big else 10
        pad = max((rows - (len(word) + 3)) // 2, 0)
        lines = [Text()] * pad + word + [
            Text(),
            Text(self.subtitle, style="dim"),
            Text("one little terminal for every model you pay for", style="dim italic"),
        ]
        return Text("\n").join(lines)


class Banner(Horizontal):
    """Pixel shark, a strip of rising bubbles, and the pixel-font wordmark.
    Scales up on big terminals."""

    def __init__(self, subtitle: str, mascot: str = "shark", animate: bool = True, **kw: Any) -> None:
        super().__init__(**kw)
        self.subtitle = subtitle
        self.mascot = mascot
        self.animated = animate

    def compose(self) -> ComposeResult:
        if self.mascot != "none":
            yield _BannerArt(self.mascot)
            yield _Bubbles(self.animated)
        yield _BannerText(self.subtitle)

    def on_mount(self) -> None:
        self.watch(self.app, "theme", self._theme_changed, init=False)

    def _theme_changed(self, _value: str) -> None:
        for child in self.children:
            child.refresh(layout=True)


class Waves(Static):
    """An animated wave along the bottom; it speeds up while a model works."""

    LEVELS = " ▁▂▃▄▅▆▇█"

    def __init__(self, animate: bool = True, **kw: Any) -> None:
        super().__init__(**kw)
        self.animated = animate
        self.phase = 0.0

    def on_mount(self) -> None:
        # a calm frame rate: every redraw resends the whole strip to the terminal
        if self.animated:
            self.set_interval(0.3, self._tick)

    def _tick(self) -> None:
        self.phase += 0.6 if getattr(self.app, "busy", False) else 0.18
        self.refresh(layout=False)

    def render(self) -> Text:
        import math

        width = max(self.size.width, 1)
        rows = max(self.size.height, 1)
        dark = getattr(getattr(self.app, "current_theme", None), "dark", True)
        deep, crest = ("#1E4766", BODY) if dark else ("#9CC3DD", "#2F6F9C")
        # build each row as runs of equal colour: one style code per run
        # instead of one per cell keeps every frame small
        rows_chars: list[list[str]] = [[] for _ in range(rows)]
        rows_cols: list[list[str]] = [[] for _ in range(rows)]
        for x in range(width):
            v = (math.sin(x / 7 + self.phase) + 0.5 * math.sin(x / 3.1 - self.phase * 1.6) + 1.5) / 3
            level = max(1, round(v * rows * 8))
            # 4 colour bands so neighbouring cells share a style
            color = mix(deep, crest, round(max(0.0, min(1.0, v)) * 3) / 3)
            for r in range(rows):
                fill = max(0, min(8, level - (rows - 1 - r) * 8))
                rows_chars[r].append(self.LEVELS[fill])
                rows_cols[r].append(color)
        lines = []
        for chars, cols in zip(rows_chars, rows_cols):
            line = Text()
            run_start = 0
            for i in range(1, len(chars) + 1):
                if i == len(chars) or cols[i] != cols[run_start]:
                    line.append("".join(chars[run_start:i]), style=cols[run_start])
                    run_start = i
            lines.append(line)
        return Text("\n").join(lines)


class UserMessage(Static):
    def __init__(self, text: str, ts: float | None = None, show_ts: bool = False, images: list[str] | None = None) -> None:
        super().__init__(classes="user-msg")
        self.text = text
        self.images = images or []
        self.ts = ts or time.time()
        self.show_ts = show_ts

    def render(self) -> Text:
        t = Text()
        t.append("❯ ", style=f"bold {BODY}")
        t.append(self.text)
        for i, name in enumerate(self.images, 1):
            t.append(f"\n  📎 image {i}: {name}", style="dim")
        if self.show_ts:
            t.append("  " + time.strftime("%H:%M", time.localtime(self.ts)), style="dim")
        return t


class NoticeLine(Static):
    def __init__(self, text: str | Text, level: str = "info") -> None:
        # plain strings are shown as-is: a stray "[/" in an error or path must not be parsed as markup
        super().__init__(Text(text) if isinstance(text, str) else text, classes=f"notice notice-{level}")


class ToolRow(Collapsible):
    """A collapsible tool call; output fills in when the result arrives."""

    def __init__(self, name: str, summary: str, color: str) -> None:
        title = escape(f"⚙ {name}" + (f"  {summary}" if summary else ""))  # titles are markup
        self.output = Static("…", classes="tool-output", markup=False)
        super().__init__(self.output, title=title, collapsed=True, classes="tool-row")
        self.tool_name = name
        self.summary = summary

    def finish(self, output: str, ok: bool) -> None:
        lines = output.strip().splitlines()
        shown = "\n".join(lines[:60]) + (f"\n… {len(lines) - 60} more lines" if len(lines) > 60 else "")
        self.output.update(shown or "(no output)")
        mark = "✓" if ok else "✗"
        self.title = escape(f"{mark} {self.tool_name}" + (f"  {self.summary}" if self.summary else ""))
        self.add_class("ok" if ok else "failed")


class AssistantMessage(Vertical):
    """Streams Markdown, thinking and tool rows for one assistant turn."""

    def __init__(self, provider_name: str, model: str, color: str, icon: str, show_thinking: bool = True) -> None:
        super().__init__(classes="assistant-msg")
        self.provider_name = provider_name
        self.model = model
        self.color = color
        self.icon = icon
        self.show_thinking = show_thinking
        self.text = ""
        self._md: Markdown | None = None
        self._stream = None
        self._thinking: Static | None = None
        self._thinking_text = ""
        self._tools: dict[str, ToolRow] = {}
        self._spinner: Static | None = None

    def _head(self) -> Text:
        head = Text()
        head.append(f"{self.icon} ", style=f"bold {self.color}")
        head.append(self.provider_name, style=f"bold {self.color}")
        if self.model:
            head.append(f" · {self.model}", style="")
        return head

    def compose(self) -> ComposeResult:
        self._head_widget = Static(self._head(), classes="msg-head")
        yield self._head_widget
        self._spinner = Static(Text("  ≋ thinking…", style="dim italic"), classes="spinner")
        yield self._spinner

    def set_model(self, exact: str) -> None:
        """Show the exact model once the provider reports it."""
        if exact and exact != self.model:
            self.model = exact
            if getattr(self, "_head_widget", None) is not None:
                self._head_widget.update(self._head())

    def styles_border(self) -> None:
        self.styles.border_left = ("outer", self.color)

    def on_mount(self) -> None:
        self.styles_border()
        self._started = time.monotonic()
        self._spin_timer = self.set_interval(1.0, self._tick_spinner)

    def _tick_spinner(self) -> None:
        if self._spinner is None:
            self._spin_timer.stop()
            return
        secs = int(time.monotonic() - self._started)
        hint = "  · still waiting, esc to stop" if secs >= 30 else ""
        self._spinner.update(Text(f"  ≋ thinking… {secs}s{hint}", style="dim italic"))

    def _hide_spinner(self) -> None:
        if self._spinner is not None:
            self._spinner.remove()
            self._spinner = None

    async def add_text(self, delta: str) -> None:
        if not delta:
            return
        self._hide_spinner()
        self._thinking = None  # next thinking starts a new block
        if self._md is None:
            self._md = Markdown("", classes="msg-body")
            await self.mount(self._md)
            self._stream = Markdown.get_stream(self._md)
            self._line, self._in_fence = "", False
        self.text += delta
        await self._stream.write(self._hard_breaks(delta))

    def _hard_breaks(self, delta: str) -> str:
        """Keep the model's line breaks: Markdown joins single newlines into one
        paragraph, so a list of lines ("1", "2", "3") would run together. Outside
        code fences a newline after text becomes a hard break ("  \n")."""
        out = []
        for ch in delta:
            if ch != "\n":
                self._line += ch
                out.append(ch)
                continue
            line = self._line.strip()
            if line.startswith(("```", "~~~")):
                self._in_fence = not self._in_fence
                out.append("\n")
            elif self._in_fence or not line or line.endswith("\\") or self._line.endswith("  "):
                out.append("\n")
            else:
                out.append("  \n")
            self._line = ""
        return "".join(out)

    async def _close_text(self) -> None:
        if self._stream is not None:
            await self._stream.stop()
            self._stream = None
        self._md = None

    async def add_thinking(self, delta: str) -> None:
        if not self.show_thinking or not delta:
            return
        self._hide_spinner()
        if self._thinking is None:
            await self._close_text()
            self._thinking_text = ""
            self._thinking = Static("", classes="thinking", markup=False)
            await self.mount(self._thinking)
        self._thinking_text += delta
        tail = self._thinking_text.strip()
        if len(tail) > 600:
            tail = "…" + tail[-600:]
        self._thinking.update(Text(tail, style="italic"))

    async def add_tool(self, call_id: str, name: str, summary: str) -> None:
        self._hide_spinner()
        await self._close_text()
        self._thinking = None
        row = ToolRow(name, summary, self.color)
        self._tools[call_id or f"_{len(self._tools)}"] = row
        await self.mount(row)

    def finish_tool(self, call_id: str, output: str, ok: bool) -> None:
        row = self._tools.get(call_id)
        if row is None and self._tools:
            row = list(self._tools.values())[-1]
        if row is not None:
            row.finish(output, ok)

    async def add_notice(self, text: str, level: str) -> None:
        await self.mount(NoticeLine(text, level))

    async def finish(self, footer: Text | None = None) -> None:
        self._hide_spinner()
        await self._close_text()
        if footer is not None and footer.plain:
            await self.mount(Static(footer, classes="msg-foot"))


class StatusBar(Static):
    """One-line bar: active model, cwd, tokens, hints."""

    def update_status(self, *, icon: str, color: str, provider: str, model: str, kind: str, cwd: str,
                      usage: str = "", busy: bool = False, mode: str = "", repo: str = "") -> None:
        t = Text()
        t.append(" ≋ shrk ", style=f"bold {BODY}")
        t.append("│", style="dim")
        t.append(f" {icon} ", style=f"bold {color}")
        t.append(provider, style=f"bold {color}")
        t.append(f" · {model}", style="bold")
        t.append(f"  [{kind}]", style="dim")
        if mode:
            t.append(f"  ⛨ {mode}", style="dim")
        if repo:
            t.append(f"   ⎇ {repo}", style=f"bold {CHEEK}")
        else:
            t.append(f"   {cwd}", style="dim")
        if usage:
            t.append(f"   {usage}", style="dim")
        if busy:
            t.append("   ● working — esc to stop", style="bold italic")
        self.update(t)


class CommandPopup(OptionList):
    """Slash-command suggestions shown above the prompt."""

    def show_matches(self, commands: list[tuple[str, str]], prefix: str) -> int:
        self.clear_options()
        matches = [c for c in commands if c[0].startswith(prefix)] or [
            c for c in commands if prefix.strip("/") in c[0]
        ]
        for name, help_text in matches[:12]:
            t = Text()
            t.append(f"{name:<14}", style="bold")
            t.append(help_text, style="dim")
            self.add_option(Option(t, id=name))
        if matches:
            self.highlighted = 0
        self.display = bool(matches)
        return len(matches)
