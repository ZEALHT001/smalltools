"""PyInstaller bootstrap (single-file exe): GUI, CLI flags, or ``--run``."""

from __future__ import annotations

import sys

from app.cli import main as cli_main

_CLI_FLAGS = {"--self-check", "--version", "--list-ops", "--run", "--params", "--report"}


def _should_run_cli(argv: list[str]) -> bool:
    return any(arg in _CLI_FLAGS for arg in argv) or any(
        arg.startswith("--run=") for arg in argv
    )


if __name__ == "__main__":
    if _should_run_cli(sys.argv[1:]):
        sys.exit(cli_main(sys.argv[1:]))
    from app.ui.bootstrap import run

    run()
