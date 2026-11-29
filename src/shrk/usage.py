"""Account usage: live quota checks, a lifetime token log, and the text
graphics (bar graph, meters) the side panels draw."""

import asyncio
import datetime
import json
import time
from pathlib import Path

import httpx

from . import oscompat
from .config import DATA_DIR

USAGE_LOG = DATA_DIR / "usage.jsonl"


# ---------------------------------------------------------------- live quotas
async def codex_windows(binary):
    """Codex quota windows as (limit name, window label, percent used); None if Codex is missing."""
    if not binary:
        return None
    proc = await asyncio.create_subprocess_exec(
        *oscompat.resolve_command([binary, "app-server"]),
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )

    async def request(message):
        proc.stdin.write(json.dumps(message).encode() + b"\n")
        await proc.stdin.drain()
        while line := await proc.stdout.readline():
            reply = json.loads(line)
            if reply.get("id") == message["id"]:
                return reply.get("result") or {}
        return {}

    try:
        await request({"id": 1, "method": "initialize", "params": {
            "clientInfo": {"name": "shrk", "version": "1"}}})
        proc.stdin.write(b'{"method":"initialized"}\n')
        result = await request({"id": 2, "method": "account/rateLimits/read", "params": {}})
        buckets = result.get("rateLimitsByLimitId") or {"Codex": result.get("rateLimits") or {}}
        readings = []
        for name, bucket in buckets.items():
            for period in ("primary", "secondary"):
                window = bucket.get(period) or {}
                if isinstance(window.get("usedPercent"), (int, float)):
                    minutes = window.get("windowDurationMins")
                    label = f"{minutes / 60:g}h" if minutes else period
                    readings.append((name, label, float(window["usedPercent"])))
        return readings
    finally:
        if proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
        await proc.wait()


async def codex_usage(binary):
    readings = await codex_windows(binary)
    if readings is None:
        return "Codex CLI unavailable"
    text = ", ".join(f"{name} {label} · {used:g}% used" for name, label, used in readings)
    return text or "Quota unavailable · check /status in Codex"


async def openrouter_balance(base_url, key):
    if base_url != "https://openrouter.ai/api/v1":
        return "Balance unavailable for custom endpoint"
    async with httpx.AsyncClient(timeout=6, headers={"Authorization": f"Bearer {key}"}) as client:
        async def read(path):
            try:
                response = await client.get(f"{base_url}/{path}")
                response.raise_for_status()
                data = response.json()["data"]
                return data if isinstance(data, dict) else {}
            except (httpx.HTTPError, ValueError, TypeError, KeyError):
                return {}

        caps, account = await asyncio.gather(read("key"), read("credits"))
    details = []
    has_balance = all(isinstance(account.get(k), (int, float)) for k in ("total_credits", "total_usage"))
    if has_balance:
        details.append(f"${account['total_credits'] - account['total_usage']:.2f} account balance")
    if isinstance(caps.get("limit_remaining"), (int, float)):
        details.append(f"${caps['limit_remaining']:.2f} left on key limit")
    elif "limit_remaining" in caps and caps["limit_remaining"] is None:
        details.append("No key spending cap")
    if not has_balance:
        details.append("Account balance unavailable")
    return " · ".join(details)


# ---------------------------------------------------------------- token log
def log_turn(provider, model, input_tokens, output_tokens, *, ts=None, path=None):
    """Append one finished turn to the lifetime token log. Never raises."""
    if not (input_tokens or output_tokens):
        return
    row = {"ts": ts or time.time(), "provider": provider, "model": model,
           "in": int(input_tokens), "out": int(output_tokens)}
    try:
        path = Path(path or USAGE_LOG)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")
    except OSError:
        pass


def read_log(path=None):
    rows = []
    try:
        with Path(path or USAGE_LOG).open(encoding="utf-8") as f:
            for line in f:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict) and isinstance(row.get("ts"), (int, float)):
                    rows.append(row)
    except OSError:
        pass
    return rows


def row_tokens(row):
    return int(row.get("in", 0) or 0) + int(row.get("out", 0) or 0)


def daily_totals(rows, days, now=None):
    """Oldest-first [{"day", "total", "by_provider"}] for the last `days` local days."""
    today = datetime.date.fromtimestamp(now or time.time())
    buckets = {today - datetime.timedelta(days=i): {} for i in range(days)}
    for row in rows:
        by = buckets.get(datetime.date.fromtimestamp(row["ts"]))
        if by is not None:
            name = row.get("provider", "?")
            by[name] = by.get(name, 0) + row_tokens(row)
    return [{"day": d, "total": sum(by.values()), "by_provider": by} for d, by in sorted(buckets.items())]


# ---------------------------------------------------------------- text graphics
EIGHTHS = " ▁▂▃▄▅▆▇█"


def fmt_count(n):
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 1000:
        return f"{n / 1000:.1f}k"
    return str(int(n))


def graph_rows(values, height):
    """Vertical bar graph: `height` rows, top first, one character per value."""
    peak = max(values, default=0)
    rows = []
    for r in range(height - 1, -1, -1):
        line = ""
        for v in values:
            units = round(v / peak * height * 8) if peak else 0
            if v and units == 0:
                units = 1
            line += EIGHTHS[max(0, min(8, units - r * 8))]
        rows.append(line)
    return rows


def meter(fraction, width):
    """Horizontal bar of `width` cells for a 0..1 fraction."""
    fraction = max(0.0, min(1.0, fraction))
    cells = fraction * width
    full = int(cells)
    index = int((cells - full) * 8) if full < width else 0
    part = EIGHTHS[index] if index else ""
    return ("█" * full + part).ljust(width, "░")
