"""Entry point for the GUI application (``python -m app`` or PyInstaller)."""

from __future__ import annotations

import sys


def main() -> None:
    if len(sys.argv) > 1 and any(
        a in ("--self-check", "--version", "--list-ops", "--run", "--params") or a.startswith("-")
        for a in sys.argv[1:]
    ):
        from .cli import main as cli_main

        sys.argv = [sys.argv[0]] + [a for a in sys.argv[1:]]
        code = cli_main(sys.argv[1:])
        if code:
            sys.exit(code)
        return
    from .ui.bootstrap import run

    run()


if __name__ == "__main__":
    main()
