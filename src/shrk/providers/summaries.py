"""One-line summaries of tool calls for the chat log."""

from __future__ import annotations

from typing import Any

_KEYS = ("command", "file_path", "path", "pattern", "url", "query", "description", "prompt")


def summarize_args(name: str, args: Any) -> str:
    if isinstance(args, str):
        return _clip(args)
    if not isinstance(args, dict):
        return ""
    for key in _KEYS:
        value = args.get(key)
        if isinstance(value, str) and value:
            return _clip(value)
        if isinstance(value, list) and value:
            return _clip(" ".join(map(str, value)))
    for value in args.values():
        if isinstance(value, str) and value:
            return _clip(value)
    return ""


def _clip(text: str, n: int = 120) -> str:
    text = " ".join(text.split())
    return text if len(text) <= n else text[: n - 1] + "…"


def flatten_output(content: Any) -> str:
    """Tool result content may be a string or a list of content blocks."""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict):
                if block.get("type") == "text":
                    parts.append(block.get("text", ""))
                elif block.get("type") == "image":
                    parts.append("[image]")
                else:
                    parts.append(str(block.get("text") or block.get("content") or ""))
            else:
                parts.append(str(block))
        return "\n".join(p for p in parts if p)
    return str(content)
