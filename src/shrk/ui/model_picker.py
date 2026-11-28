"""/model: pick any model from any provider."""

from __future__ import annotations

import asyncio

from rich.text import Text
from textual import on, work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Input, OptionList, Static
from textual.widgets.option_list import Option

from ..providers.base import ModelInfo, Provider, Status
from ..providers.registry import Registry

KIND_LABEL = {"subscription": "subscription", "api": "API key", "local": "local"}


def score(query: str, provider: str, model: ModelInfo) -> int | None:
    """Lower is better; None means no match. Exact substrings beat fuzzy."""
    def norm(x: str) -> str:
        return " ".join(x.lower().replace("-", " ").replace("_", " ").split())

    q = norm(query)
    name = norm(f"{model.label} {model.id}")
    if not q:
        return 0
    if name.startswith(q) or norm(model.id.split("/")[-1]).startswith(q) or norm(model.id.split("/")[-1]).removeprefix("gpt ").startswith(q):
        return 0
    if q in name:
        return 1
    if all(word in f"{norm(provider)} {name}" for word in q.split()):
        return 2
    if fuzzy(q, name):
        return 3
    return None


def fuzzy(query: str, text: str) -> bool:
    query = query.lower().replace(" ", "")
    text = text.lower()
    i = 0
    for ch in text:
        if i < len(query) and ch == query[i]:
            i += 1
    return i == len(query)


class ModelPicker(ModalScreen[str | None]):
    BINDINGS = [
        Binding("escape", "dismiss(None)", "Close"),
        Binding("down", "move(1)", show=False),
        Binding("up", "move(-1)", show=False),
    ]

    def __init__(self, registry: Registry, current: str) -> None:
        super().__init__(classes="modal")
        self.registry = registry
        self.current = current
        self.groups: dict[str, tuple[Provider, Status | None, list[ModelInfo]]] = {}
        self.pending: set[str] = set()  # providers whose models are still loading (not "loading": that is Textual's full-screen spinner)

    def compose(self) -> ComposeResult:
        with Vertical(id="picker", classes="dialog"):
            yield Static(Text("Switch model", style="bold"), classes="dialog-title")
            yield Input(placeholder="Search your models…", id="picker-search")
            yield OptionList(id="picker-list")
            yield Static(
                Text("↑↓ move · enter select · esc close · showing providers you've set up", style="dim"),
                classes="dialog-hint",
            )

    def on_mount(self) -> None:
        for p in self.registry.ordered():
            cached = self.registry.cached_models(p.key)
            self.groups[p.key] = (p, self.registry.cached_status(p.key), cached)
            if not cached:
                self.pending.add(p.key)
        self.refresh_list()
        self.load_all()

    @work(exclusive=True)
    async def load_all(self) -> None:
        async def one(p: Provider) -> None:
            status, models = await asyncio.gather(self.registry.status(p.key), self.registry.models_for(p.key))
            self.groups[p.key] = (p, status, models)
            self.pending.discard(p.key)
            self.refresh_list()

        await asyncio.gather(*(one(p) for p in self.registry.ordered()))

    def refresh_list(self) -> None:
        ol = self.query_one("#picker-list", OptionList)
        query = self.query_one("#picker-search", Input).value.strip()
        keep = ol.highlighted_option.id if ol.highlighted_option and not query else None
        ol.clear_options()
        best: tuple[tuple[int, int, int], int] | None = None  # (rank key, option index)
        kind_order = {"subscription": 0, "api": 1, "local": 2}
        idx = 0
        seen: set[str] = set()
        not_ready: list[tuple[Provider, Status]] = []
        checking = False
        for key, (p, status, models) in self.groups.items():
            # only list providers that are actually set up, and only the
            # models they report
            if status is None:
                checking = True
                continue
            if not status.ready:
                not_ready.append((p, status))
                continue
            scored = []
            for m in models:
                sc = score(query, p.name, m)
                if sc is not None and m.ref not in seen:
                    seen.add(m.ref)
                    scored.append((sc, m))
            if query:
                scored.sort(key=lambda x: x[0])
            shown = scored
            if query and not shown:
                continue
            ready = True
            head = Text()
            head.append(f"{p.icon} {p.name}", style=f"bold {p.color}")
            head.append(f"  {KIND_LABEL.get(p.kind, p.kind)}", style="dim")
            head.append(f"  ● {status.detail}", style="green")
            ol.add_option(Option(head, id=f"hdr:{key}", disabled=True))
            idx += 1
            if key in self.pending and not models:
                ol.add_option(Option(Text("    loading models…", style="dim italic"), disabled=True))
                idx += 1
            for sc, m in shown[:200]:
                t = Text("    ")
                is_current = m.ref == self.current
                t.append("✓ " if is_current else "  ", style="bold green")
                # exact model id first, friendly name and notes after it
                exact = self.registry.exact_model(p.key, m.id)
                t.append(exact, style="bold")
                if exact != m.id:
                    t.append(f"  ({m.id})", style="dim")
                if m.label and m.label not in (m.id, exact):
                    t.append(f"  {m.label}", style="")
                if m.note:
                    t.append(f"  · {m.note}", style="dim italic")
                ol.add_option(Option(t, id=m.ref))
                if query:
                    rank = sc
                elif m.ref == keep:
                    rank = -2
                elif is_current:
                    rank = -1
                else:
                    rank = 0
                # ties go to providers that work, subscriptions first
                key_rank = (rank, 0 if ready else 1, kind_order.get(p.kind, 3))
                if best is None or key_rank < best[0]:
                    best = (key_rank, idx)
                idx += 1
            if not models and key not in self.pending:
                ol.add_option(Option(Text("    no models reported", style="dim"), disabled=True))
                idx += 1
        if checking:
            ol.add_option(Option(Text("  checking providers…", style="dim italic"), disabled=True))
        if not_ready and not query:
            t = Text("\n  Not set up: ", style="dim")
            t.append(" · ".join(f"{p.name} ({st.fix or st.detail})" for p, st in not_ready), style="dim")
            t.append("\n  Add more in /settings", style="dim italic")
            ol.add_option(Option(t, disabled=True))
        if best is not None:
            ol.highlighted = best[1]

    @on(Input.Changed, "#picker-search")
    def _search(self) -> None:
        self.refresh_list()

    @on(Input.Submitted, "#picker-search")
    def _submit(self) -> None:
        ol = self.query_one("#picker-list", OptionList)
        opt = ol.highlighted_option
        if opt and opt.id and not opt.id.startswith("hdr:"):
            self.dismiss(opt.id)
        else:
            q = self.query_one("#picker-search", Input).value.strip()
            if ":" in q:  # allow typing a raw ref like openrouter:some/model
                self.dismiss(q)

    @on(OptionList.OptionSelected, "#picker-list")
    def _selected(self, event: OptionList.OptionSelected) -> None:
        if event.option.id and not event.option.id.startswith("hdr:"):
            self.dismiss(event.option.id)

    def action_move(self, delta: int) -> None:
        ol = self.query_one("#picker-list", OptionList)
        if delta > 0:
            ol.action_cursor_down()
        else:
            ol.action_cursor_up()
