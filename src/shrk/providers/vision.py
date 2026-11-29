"""Which models can read images. Subscription CLIs and the big hosted APIs all
can; for OpenRouter we use the catalogue's modalities, for everything else
(including local models) we go by the model name."""

from __future__ import annotations

import re

_VISION_NAME = re.compile(
    r"vision|llava|bakllava|moondream|pixtral|minicpm-?v|internvl|-vl\b|-vl-|vl-|qwen\d*(\.\d+)?-?vl|"
    r"gemma-?3|llama-?3\.2-(11|90)b|llama-?4|mistral-small-?3|granite.*vision|phi-?3.*vision|phi-?4-multimodal|"
    r"gpt-4o|gpt-4\.1|gpt-4-turbo|gpt-5|chatgpt-4o|\bo[134](-|$)|gemini|claude",
    re.IGNORECASE,
)

ALWAYS = {"claude", "chatgpt", "gemini", "anthropic", "google"}


def can_read_images(provider: str, model: str, catalogue: dict[str, bool] | None = None) -> bool:
    if provider in ALWAYS:
        return True
    if catalogue and model in catalogue:
        return catalogue[model]
    return bool(_VISION_NAME.search(model or ""))
