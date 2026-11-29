"""Provider-neutral conversation history.

A Session is a list of user/assistant messages. Each assistant message records
which provider and model wrote it, so one conversation can hop between Claude,
ChatGPT, Gemini and others. Subscription engines keep their own native session
ids; `native` tracks how much of the transcript each engine has already seen so
only the missing part is replayed when you switch back.
"""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .config import DATA_DIR

SESSIONS_DIR = DATA_DIR / "sessions"


@dataclass
class Message:
    role: str  # "user" | "assistant"
    content: str
    provider: str = ""
    model: str = ""
    ts: float = field(default_factory=time.time)
    tools: list[dict[str, Any]] = field(default_factory=list)  # summary of tool calls
    exact_model: str = ""  # what the provider actually ran, e.g. claude-opus-5-5
    tokens: int | None = None
    images: list[str] = field(default_factory=list)  # attached image files (user messages)


@dataclass
class Session:
    id: str = field(default_factory=lambda: time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6])
    cwd: str = ""
    repo: str = ""  # GitHub owner/name this chat is connected to (/repo)
    created: float = field(default_factory=time.time)
    messages: list[Message] = field(default_factory=list)
    # provider key -> {"id": native session id, "seen": number of messages it has seen}
    native: dict[str, dict[str, Any]] = field(default_factory=dict)

    @property
    def title(self) -> str:
        for m in self.messages:
            if m.role == "user":
                text = " ".join(m.content.split())
                return text[:70] + ("…" if len(text) > 70 else "")
        return "(empty)"

    def add(self, msg: Message) -> Message:
        self.messages.append(msg)
        return msg

    def unseen_by(self, provider: str, upto: int | None = None) -> tuple[str | None, list[Message]]:
        """Native id (if any) and the messages this provider hasn't seen yet,
        excluding the final `upto` boundary (defaults to all messages)."""
        upto = len(self.messages) if upto is None else upto
        info = self.native.get(provider)
        if info and info.get("id"):
            return info["id"], self.messages[info.get("seen", 0) : upto]
        return None, self.messages[:upto]

    def mark_seen(self, provider: str, native_id: str | None) -> None:
        if native_id:
            self.native[provider] = {"id": native_id, "seen": len(self.messages)}

    # -- persistence -----------------------------------------------------
    def save(self, directory: Path = SESSIONS_DIR) -> Path:
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"{self.id}.json"
        data = asdict(self)
        path.write_text(json.dumps(data, indent=1), encoding="utf-8")
        return path

    @classmethod
    def load(cls, path: Path) -> "Session":
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        msgs = [Message(**m) for m in data.pop("messages", [])]
        return cls(messages=msgs, **data)

    @staticmethod
    def list_saved(directory: Path = SESSIONS_DIR, limit: int = 100) -> list[Path]:
        if not directory.exists():
            return []
        files = sorted(directory.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
        return files[:limit]


def render_transcript(messages: list[Message], label: str = "Earlier conversation") -> str:
    """Flatten messages so a stateless engine can pick up the conversation."""
    if not messages:
        return ""
    lines = [f"<{label.lower().replace(' ', '_')}>"]
    for m in messages:
        if m.role == "user":
            shown = "".join(f"\n[attached image: {Path(i).name}]" for i in m.images)
            lines.append(f"User: {m.content}{shown}")
        else:
            who = f"{m.provider}/{m.model}" if m.provider else "assistant"
            lines.append(f"Assistant ({who}): {m.content}")
    lines.append(f"</{label.lower().replace(' ', '_')}>")
    return "\n\n".join(lines)
