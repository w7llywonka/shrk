"""Side panels: lifetime token graph (left) and usage meters (right)."""

from __future__ import annotations

from rich.text import Text
from textual.widgets import Static

from ..usage import daily_totals, fmt_count, graph_rows, meter, row_tokens

INNER = 28  # content columns of a side panel (the CSS width of 32 adds border and padding)
DAYS = INNER // 2
GRAPH_HEIGHT = 8
MUTED = "#6c7a89"


def _heat(fraction: float) -> str:
    return "#e5534b" if fraction >= 0.9 else "#d29922" if fraction >= 0.7 else "#3fb950"


def token_graph(rows: list[dict], colors: dict[str, str], names: dict[str, str], now: float | None = None) -> Text:
    """The left panel: tokens per day over the last two weeks, plus lifetime totals."""
    days = daily_totals(rows, DAYS, now)
    totals = [d["total"] for d in days]
    out = Text()
    out.append("TOKENS", style="bold")
    out.append(f" · {DAYS} days\n", style=MUTED)
    if not any(totals):
        out.append("\nNo usage recorded yet.\nEvery reply you get is\ncounted here.\n", style=MUTED)
    else:
        out.append(f"peak {fmt_count(max(totals))}\n", style=MUTED)
        lines = graph_rows(totals, GRAPH_HEIGHT)
        for line in lines:
            for ch, day in zip(line, days):
                by = day["by_provider"]
                color = colors.get(max(by, key=by.get), "#888888") if by else MUTED
                out.append(ch * 2, style=color)
            out.append("\n")
        out.append("─" * INNER + "\n", style=MUTED)
        out.append(f"{days[0]['day']:%d %b}".ljust(INNER - 5) + "today\n", style=MUTED)

    day_totals = {d["day"]: d["total"] for d in daily_totals(rows, 7, now)}
    ordered = [day_totals[k] for k in sorted(day_totals)]
    stats = [
        ("Today", ordered[-1] if ordered else 0),
        ("7 days", sum(ordered)),
        ("All time", sum(row_tokens(r) for r in rows)),
    ]
    out.append("\n")
    for label, value in stats:
        out.append(f"{label:<9}", style=MUTED)
        out.append(f"{fmt_count(value):>{INNER - 9}}\n", style="bold")
    total_in = sum(int(r.get("in", 0) or 0) for r in rows)
    total_out = sum(int(r.get("out", 0) or 0) for r in rows)
    if total_in or total_out:
        out.append(f"↑{fmt_count(total_in)} in  ↓{fmt_count(total_out)} out\n", style=MUTED)

    by_provider: dict[str, int] = {}
    for r in rows:
        by_provider[r.get("provider", "?")] = by_provider.get(r.get("provider", "?"), 0) + row_tokens(r)
    if by_provider:
        out.append("\n")
        for key, value in sorted(by_provider.items(), key=lambda kv: -kv[1])[:6]:
            name = names.get(key, key)[: INNER - 9]
            out.append("● ", style=colors.get(key, "#888888"))
            out.append(f"{name:<{INNER - 9}}")
            out.append(f"{fmt_count(value):>7}\n", style=MUTED)
    return out


def usage_meters(
    quotas: list[tuple[str, str, list[tuple[str, float]], str]],
    chat: list[tuple[str, str, int]],
) -> Text:
    """The right panel.

    quotas: (provider name, color, [(window label, fraction used)], note)
    chat:   (provider name, color, tokens used in this chat)
    """
    out = Text()
    out.append("USAGE\n", style="bold")
    if not quotas:
        out.append("\nSign in to a subscription\nto see its quota here.\n", style=MUTED)
    for name, color, windows, note in quotas:
        out.append(f"\n{name}\n", style=f"bold {color}")
        width = min(max((len(label) + 1 for label, _ in windows), default=5), 12)
        width = max(width, 5)
        bar = INNER - width - 5  # label + bar + " 100%"
        for label, fraction in windows:
            out.append(f"{label[: width - 1]:<{width}}", style=MUTED)
            out.append(meter(fraction, bar), style=_heat(fraction))
            out.append(f"{fraction:>5.0%}\n")
        if note:
            out.append(f"{note}\n", style=MUTED)

    out.append("\nTHIS CHAT\n", style="bold")
    total = sum(t for _, _, t in chat)
    if not total:
        out.append("No tokens yet.\n", style=MUTED)
    for name, color, tokens in sorted(chat, key=lambda c: -c[2]):
        out.append(f"{name[: INNER - 8]}\n", style=color)
        out.append(meter(tokens / total, INNER - 8), style=color)
        out.append(f"{fmt_count(tokens):>8}\n")
    if total:
        out.append(f"{'Total':<{INNER - 8}}", style=MUTED)
        out.append(f"{fmt_count(total):>8}\n", style="bold")
    return out


class SidePanel(Static):
    """A fixed-width column beside the chat."""

    def __init__(self, **kw) -> None:
        super().__init__(classes="sidebar", **kw)
