"""``python -m convmill``: CLI when given a subcommand, otherwise the GUI."""

import sys


def main() -> int:
    argv = sys.argv[1:]
    if argv and argv[0] in ("inspect", "validate", "generate", "suggest", "sheet", "tooltable", "send", "review", "doctor", "--version", "-h", "--help"):
        from convmill.cli import main as cli
        return cli(argv)
    from convmill.gui.app import main as gui
    return gui(argv)


if __name__ == "__main__":
    sys.exit(main())
