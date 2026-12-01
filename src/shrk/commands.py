"""Slash commands."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Command:
    name: str
    help: str
    usage: str = ""


COMMANDS: list[Command] = [
    Command("/model", "switch model (any provider)", "/model [provider:model]"),
    Command("/settings", "edit everything", "/settings [tab]"),
    Command("/login", "sign in to a subscription or GitHub", "/login claude|chatgpt|gemini|github"),
    Command("/logout", "sign out of a subscription", "/logout claude|chatgpt"),
    Command("/repo", "connect a GitHub repo to this chat", "/repo [owner/name | url | off]"),
    Command("/key", "add an API key", "/key anthropic|openai|gemini|openrouter"),
    Command("/import", "import a local model (.gguf or endpoint URL)", "/import <path.gguf|http://…/v1> [name]"),
    Command("/goal", "give the model a goal to work on until it's done", "/goal <what you want achieved>"),
    Command("/new", "start a new conversation"),
    Command("/history", "resume a saved conversation"),
    Command("/clear", "clear the screen (keeps context)"),
    Command("/theme", "switch theme", "/theme [name]"),
    Command("/cd", "change working directory", "/cd <path>"),
    Command("/usage", "check subscription usage and API balances"),
    Command("/image", "attach an image file (alt+v pastes from the clipboard)", "/image <file | clear>"),
    Command("/effort", "set reasoning effort", "/effort [level]"),
    Command("/speed", "set ChatGPT speed", "/speed [mode]"),
    Command("/doctor", "check every provider"),
    Command("/update", "check for a new version of shrk", "/update [force]"),
    Command("/help", "show help"),
    Command("/exit", "quit"),
]

BY_NAME = {c.name: c for c in COMMANDS}
ALIASES = {"/repos": "/repo", "/github": "/repo", "/models": "/model", "/quit": "/exit", "/q": "/exit", "/config": "/settings", "/resume": "/history", "/keys": "/key", "/upgrade": "/update"}


def parse(line: str) -> tuple[str, str] | None:
    """'/model claude:opus' -> ('/model', 'claude:opus'); None for plain text."""
    line = line.strip()
    if not line.startswith("/") or line.startswith("//"):
        return None
    name, _, arg = line.partition(" ")
    name = ALIASES.get(name.lower(), name.lower())
    if name not in BY_NAME and ("/" in name[1:] or "\\" in name):
        return None  # "/etc/fstab is broken, why?" is a message, not a command
    return name, arg.strip()


def goal_prompt(goal: str) -> str:
    """The message sent to the model for '/goal <goal>': it must treat this as a goal to
    pursue autonomously, not a one-off question. The goal comes first so chat titles read well."""
    return (
        f"Goal: {goal.strip()}\n\n"
        "This is a goal, not a single question. Start working on it now and keep going on your own "
        "until it is actually achieved. First, briefly state how you will tell it is done. Then plan "
        "the steps, carry them out with your tools, and check each result as you go. If something "
        "fails, diagnose it and try another approach instead of stopping. Only ask me something if "
        "you are truly blocked. When you finish, verify the goal is met and summarise what you did "
        "and how you checked it. If it can't be fully achieved, say exactly what is left and why."
    )


def popup_entries() -> list[tuple[str, str]]:
    return [(c.name, c.help) for c in COMMANDS]
