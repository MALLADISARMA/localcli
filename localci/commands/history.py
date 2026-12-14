"""Display persistent execution history."""

from pathlib import Path
from typing import Any

from localci.history.storage import load_history
from localci.utils.constants import GENERAL_ERROR, SUCCESS
from localci.utils.exceptions import LocalCIError


SUPPORTED_STATUSES = ("success", "failed", "partial", "skipped")


def positive_integer(value: str) -> int:
    """Argparse converter for positive integer options."""
    try:
        number = int(value)
    except (TypeError, ValueError) as error:
        raise ValueError("must be a positive integer") from error
    if number < 1:
        raise ValueError("must be a positive integer")
    return number


def _format_duration(value: Any) -> str:
    try:
        return f"{float(value):.2f}s"
    except (TypeError, ValueError):
        return "0.00s"


def history_command(
    limit: int | None = None,
    status: str | None = None,
    run_id: str | None = None,
) -> int:
    """Display recent runs or detailed information for one run."""
    if limit is not None:
        try:
            limit = positive_integer(str(limit))
        except ValueError as error:
            raise LocalCIError(f"Invalid --limit value: {error}") from error
    if status is not None:
        status = status.lower()
        if status not in SUPPORTED_STATUSES:
            raise LocalCIError(
                f"Invalid --status value '{status}'. "
                "Choose success, failed, partial, or skipped."
            )

    project_directory = Path.cwd()
    data = load_history(project_directory)
    runs = data["runs"]
    if not runs:
        print("No execution history found. Run 'localci run' to create one.")
        return SUCCESS

    if run_id is not None:
        selected = next(
            (run for run in runs if run.get("run_id") == run_id),
            None,
        )
        if selected is None:
            raise LocalCIError(
                f"Unknown run ID '{run_id}'. Use 'localci history' to list run IDs.",
                GENERAL_ERROR,
            )
        print(f"Run ID: {selected.get('run_id')}")
        print(f"Timestamp: {selected.get('timestamp')}")
        print(f"Project: {selected.get('project')}")
        print(f"Language: {selected.get('language') or 'Unknown'}")
        print(f"Overall status: {str(selected.get('status', '')).upper()}")
        print(f"Duration: {_format_duration(selected.get('duration_seconds'))}")
        print(
            "Stage totals: "
            f"{selected.get('total_stages', 0)} total, "
            f"{selected.get('successful_stages', 0)} successful, "
            f"{selected.get('failed_stages', 0)} failed, "
            f"{selected.get('skipped_stages', 0)} skipped"
        )
        print()
        for stage in selected.get("stages", []):
            print(f"Stage: {stage.get('name', '')}")
            print(f"  Command: {stage.get('command') or 'N/A'}")
            print(f"  Status: {str(stage.get('status', '')).upper()}")
            print(f"  Start: {stage.get('start_time') or 'N/A'}")
            print(f"  End: {stage.get('end_time') or 'N/A'}")
            print(f"  Duration: {_format_duration(stage.get('duration_seconds'))}")
            print(f"  Exit code: {stage.get('exit_code') if stage.get('exit_code') is not None else 'N/A'}")
            print(f"  Error: {stage.get('error') or 'None'}")
            print()
        return SUCCESS

    filtered = runs
    if status is not None:
        filtered = [
            run for run in runs
            if str(run.get("status", "")).lower() == status
        ]
    if not filtered:
        print(
            f"No execution history found for status '{status}'."
            if status
            else "No execution history found."
        )
        return SUCCESS

    if limit is not None:
        filtered = filtered[-limit:]

    headers = ("RUN ID", "DATE", "LANGUAGE", "STATUS", "DURATION", "PASSED", "FAILED")
    rows = [
        (
            str(run.get("run_id", "")),
            str(run.get("timestamp", "")),
            str(run.get("language") or "Unknown"),
            str(run.get("status", "")).upper(),
            _format_duration(run.get("duration_seconds")),
            str(run.get("successful_stages", 0)),
            str(run.get("failed_stages", 0)),
        )
        for run in reversed(filtered)
    ]
    widths = [
        max(len(headers[index]), *(len(row[index]) for row in rows))
        for index in range(len(headers))
    ]

    def format_row(row: tuple[str, ...]) -> str:
        return " | ".join(
            value.ljust(widths[index])
            for index, value in enumerate(row)
        )

    print(format_row(headers))
    print("-+-".join("-" * width for width in widths))
    for row in rows:
        print(format_row(row))
    return SUCCESS
