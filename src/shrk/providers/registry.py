"""Builds every provider from the config and resolves "provider:model" refs."""

from __future__ import annotations

import asyncio
import re
import time

from ..config import Config
from ..keystore import SecretStore
from .api import AnthropicAPI, OpenAICompat
from .base import KIND_LOCAL, ModelInfo, Provider, Status
from .claude_sub import ClaudeSubscription
from .codex_sub import ChatGPTSubscription
from .gemini_sub import GeminiSubscription

KIND_ORDER = {"subscription": 0, "api": 1, "local": 2}


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "local"


class Registry:
    def __init__(self, config: Config, keys: SecretStore) -> None:
        self.config = config
        self.keys = keys
        self.providers: dict[str, Provider] = {}
        self._status: dict[str, Status] = {}
        self._models: dict[str, tuple[float, list[ModelInfo]]] = {}
        self.rebuild()

    def rebuild(self) -> None:
        self._models = {}
        c, k = self.config, self.keys
        provs: list[Provider] = [
            ClaudeSubscription(c, k),
            ChatGPTSubscription(c, k),
            GeminiSubscription(c, k),
            AnthropicAPI(c, k),
            OpenAICompat(
                c, k, key="openai", name="OpenAI API", base_url_path="api.openai.base_url",
                base_url="https://api.openai.com/v1", key_name="openai", color="#10A37F", icon="◎",
                model_filter=("gpt-", "o1", "o3", "o4", "chatgpt-", "codex-"),
            ),
            OpenAICompat(
                c, k, key="google", name="Gemini API", base_url_path="api.gemini.base_url",
                base_url="https://generativelanguage.googleapis.com/v1beta/openai", key_name="gemini",
                color="#4C8DF6", icon="✦", model_filter=("gemini", "gemma"), include_usage=False,
            ),
            OpenAICompat(
                c, k, key="openrouter", name="OpenRouter", base_url_path="api.openrouter.base_url",
                base_url="https://openrouter.ai/api/v1", key_name="openrouter", color="#A78BFA", icon="◇",
                extra_headers={"X-Title": "shrk"},
            ),
        ]
        for ep in self.config.get("local.endpoints", []) or []:
            if not ep.get("url"):
                continue
            provs.append(
                OpenAICompat(
                    c, k, key=f"local-{slug(ep.get('name', 'local'))}", name=f"{ep.get('name', 'local')} (local)",
                    base_url=ep["url"], color="#9CA3AF", icon="⌂", kind=KIND_LOCAL,
                    supports_tools=bool(ep.get("tools", True)), include_usage=False,
                    api_key=ep.get("api_key", ""),
                )
            )
        self.providers = {p.key: p for p in provs}

    # -- lookup ----------------------------------------------------------
    def get(self, key: str) -> Provider | None:
        return self.providers.get(key)

    def resolve(self, ref: str) -> tuple[Provider, str] | None:
        """'claude:opus' -> (ClaudeSubscription, 'opus')."""
        if ":" not in ref:
            # bare model name: search subscription model lists first
            for p in self.ordered():
                for name in self._static_models(p):
                    if name == ref:
                        return p, ref
            return None
        key, model = ref.split(":", 1)
        p = self.providers.get(key)
        return (p, model) if p else None

    def _static_models(self, p: Provider) -> list[str]:
        section = getattr(p, "section", "")
        return list(self.config.get(f"subscriptions.{section}.models", []) or []) if section else []

    def ordered(self) -> list[Provider]:
        return sorted(
            (p for p in self.providers.values() if p.enabled),
            key=lambda p: KIND_ORDER.get(p.kind, 9),
        )

    # -- status ----------------------------------------------------------
    async def status(self, key: str, refresh: bool = False) -> Status:
        if refresh or key not in self._status:
            p = self.providers[key]
            try:
                self._status[key] = await asyncio.wait_for(p.status(), 20)
            except Exception as exc:  # never let a broken CLI crash the UI
                self._status[key] = Status(False, f"error: {exc}")
        return self._status[key]

    async def all_status(self, refresh: bool = False) -> dict[str, Status]:
        keys = [p.key for p in self.ordered()]
        results = await asyncio.gather(*(self.status(k, refresh) for k in keys))
        return dict(zip(keys, results))

    def cached_status(self, key: str) -> Status | None:
        return self._status.get(key)

    async def models_for(self, key: str) -> list[ModelInfo]:
        """Model list for a provider, cached for 10 minutes so /model opens instantly."""
        cached = self._models.get(key)
        if cached and time.monotonic() - cached[0] < 600 and cached[1]:
            return cached[1]
        p = self.providers[key]
        try:
            models = await asyncio.wait_for(p.list_models(), 12)
        except Exception:
            models = cached[1] if cached else []
        self._models[key] = (time.monotonic(), models)
        return models

    def cached_models(self, key: str) -> list[ModelInfo]:
        cached = self._models.get(key)
        return cached[1] if cached else []
