"""Command-line entry point: `shrk`."""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path

from . import __version__, oscompat
from .config import Config, migrate_old_dirs


def doctor(config: Config) -> int:
    from .keystore import SecretStore
    from .providers.registry import Registry

    reg = Registry(config, SecretStore())
    statuses = asyncio.run(reg.all_status(refresh=True))
    for key, st in statuses.items():
        p = reg.get(key)
        mark = "\033[32m●\033[0m" if st.ready else "\033[33m○\033[0m"
        fix = f"  → {st.fix}" if st.fix and not st.ready else ""
        print(f"{mark} {p.name:<22} {p.kind:<13} {st.detail}{fix}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="shrk", description="One terminal app for Claude, ChatGPT, Gemini, OpenRouter and local models.")
    parser.add_argument("directory", nargs="?", help="working directory (default: current)")
    parser.add_argument("-m", "--model", help="start with a model, e.g. claude:opus or chatgpt:default")
    parser.add_argument("--doctor", action="store_true", help="check providers and exit")
    parser.add_argument("--write-icon", metavar="PNG|ICO", help=argparse.SUPPRESS)
    parser.add_argument("--version", action="version", version=f"shrk {__version__}")
    args = parser.parse_args(argv)
    oscompat.prepare_console()

    if args.write_icon:
        from .ui.logo import write_icon

        print(write_icon(Path(args.write_icon).expanduser()))  # .ico -> Windows icon, else PNG
        return 0

    migrate_old_dirs()
    config = Config.load()
    if args.doctor:
        return doctor(config)

    cwd = str(Path(args.directory).expanduser().resolve()) if args.directory else os.getcwd()
    if not Path(cwd).is_dir():
        print(f"shrk: not a directory: {cwd}", file=sys.stderr)
        return 2

    from .app import build_app

    app = build_app(config, cwd, args.model)
    app.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
