"""Common provider interface and the events providers stream back to the UI."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Awaitable, Callable

from ..config import Config
from ..keystore import SecretStore
from ..session import Message, Session

# ---------------------------------------------------------------- events


@dataclass
class TextDelta:
    text: str


@dataclass
class Thinking:
    text: str


@dataclass
class ToolCall:
    id: str
    name: str
    summary: str  # one-line human description, e.g. "ls -la" or "src/app.py"
    args: dict[str, Any] = field(default_factory=dict)


@dataclass
class ToolResult:
    id: str
    output: str
    ok: bool = True


@dataclass
class Notice:
    text: str
    level: str = "info"  # info | warning | error


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float | None = None
    billed: bool = True  # False for subscriptions (cost is notional)


@dataclass
class NativeSession:
    id: str


@dataclass
class ModelResolved:
    """The exact model the provider actually used (e.g. opus -> claude-opus-5-5)."""

    model: str


@dataclass
class Done:
    pass


@dataclass
class Error:
    message: str


Event = TextDelta | Thinking | ToolCall | ToolResult | Notice | Usage | NativeSession | ModelResolved | Done | Error

AskPermission = Callable[[str, str, dict[str, Any]], Awaitable[bool]]


@dataclass
class TurnContext:
    cwd: str
    config: Config
    keys: SecretStore
    session: Session
    ask_permission: AskPermission
    system_prompt: str = ""


def latest_images(ctx: Any) -> list[str]:
    """Image files attached to the message being answered."""
    messages = getattr(getattr(ctx, "session", None), "messages", None)
    return list(messages[-1].images) if messages else []


# ---------------------------------------------------------------- models


@dataclass
class ModelInfo:
    provider: str  # provider key
    id: str  # model id passed to the provider
    label: str = ""
    note: str = ""

    @property
    def ref(self) -> str:
        return f"{self.provider}:{self.id}"


@dataclass
class Status:
    ready: bool
    detail: str
    fix: str = ""  # what to do to make it ready


KIND_SUBSCRIPTION = "subscription"
KIND_API = "api"
KIND_LOCAL = "local"


class Provider:
    key: str = ""
    name: str = ""
    kind: str = KIND_API
    color: str = "#888888"
    icon: str = "●"

    def __init__(self, config: Config, keys: SecretStore) -> None:
        self.config = config
        self.keys = keys

    @property
    def enabled(self) -> bool:
        return True

    async def status(self) -> Status:  # pragma: no cover - overridden
        raise NotImplementedError

    async def list_models(self) -> list[ModelInfo]:  # pragma: no cover - overridden
        raise NotImplementedError

    def stream(self, prompt: str, model: str, ctx: TurnContext) -> AsyncIterator[Event]:
        """Run one turn. `prompt` is the new user message (already appended
        to ctx.session.messages as the last message)."""
        raise NotImplementedError  # pragma: no cover

    def history_for_turn(self, ctx: TurnContext) -> list[Message]:
        """All messages before the new user message."""
        return ctx.session.messages[:-1]
