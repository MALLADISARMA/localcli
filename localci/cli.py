"""Argument parsing and command dispatch for LocalCI."""

import argparse
from collections.abc import Sequence

from localci import __version__
from localci.commands.clean import clean_command
from localci.commands.detect import detect_command
from localci.commands.init import init_command
from localci.commands.history import history_command
from localci.commands.metrics import metrics_command
from localci.commands.run import run_command
from localci.commands.status import status_command
from localci.utils.constants import GENERAL_ERROR, INTERRUPTED, SUCCESS
from localci.utils.exceptions import LocalCIError


def build_parser() -> argparse.ArgumentParser:
    """Build the argument parser and describe all available commands."""
    parser = argparse.ArgumentParser(
        prog="localci",
        description="A free, offline-first CI/CD command-line tool.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"LocalCI version {__version__}",
    )
    commands = parser.add_subparsers(dest="command")
    commands.add_parser("init", help="Create a LocalCI configuration file.")
    commands.add_parser("run", help="Run the configured pipeline.")
    detect_parser = commands.add_parser(
        "detect",
        help="Detect project languages, frameworks, tools, and suggest stages.",
    )
    detect_parser.add_argument(
        "--apply",
        action="store_true",
        help="Add suggested pipeline stages to an empty .localci.json file.",
    )
    commands.add_parser("status", help="Show pipeline execution history.")
    history_parser = commands.add_parser(
        "history",
        help="Show persistent execution history.",
    )
    history_parser.add_argument("--limit", type=int, help="Show the latest N runs.")
    history_parser.add_argument(
        "--status",
        choices=("success", "failed", "partial", "skipped"),
        help="Filter runs by execution status.",
    )
    history_parser.add_argument("--run-id", help="Show detailed information for a run.")

    metrics_parser = commands.add_parser(
        "metrics",
        help="Show aggregate execution metrics.",
    )
    metrics_parser.add_argument("--last", type=int, help="Use the latest N runs.")

    clean_parser = commands.add_parser(
        "clean",
        help="Remove the LocalCI configuration file.",
    )
    clean_parser.add_argument(
        "--yes",
        action="store_true",
        help="Delete the configuration without asking for confirmation.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Parse command-line arguments and return the selected command's exit code."""
    parser = build_parser()
    arguments = parser.parse_args(argv)

    try:
        if arguments.command == "init":
            return init_command()
        if arguments.command == "run":
            return run_command()
        if arguments.command == "detect":
            return detect_command(apply=arguments.apply)
        if arguments.command == "status":
            return status_command()
        if arguments.command == "history":
            return history_command(
                limit=arguments.limit,
                status=arguments.status,
                run_id=arguments.run_id,
            )
        if arguments.command == "metrics":
            return metrics_command(last=arguments.last)
        if arguments.command == "clean":
            return clean_command(yes=arguments.yes)
        parser.print_help()
        return SUCCESS
    except LocalCIError as error:
        parser.exit(error.exit_code, f"localci: error: {error}\n")
    except KeyboardInterrupt:
        print("\nOperation interrupted.")
        return INTERRUPTED


if __name__ == "__main__":
    raise SystemExit(main())
