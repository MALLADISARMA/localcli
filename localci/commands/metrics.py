"""Calculate execution metrics from persistent history."""

from pathlib import Path
from typing import Any

from localci.history.storage import load_history
from localci.utils.constants import SUCCESS
from localci.utils.exceptions import LocalCIError


def positive_integer(value: str) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError) as error:
        raise ValueError("must be a positive integer") from error
    if number < 1:
        raise ValueError("must be a positive integer")
    return number


def _duration(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _count(run: dict[str, Any], key: str) -> int:
    try:
        return int(run.get(key, 0) or 0)
    except (TypeError, ValueError):
        return 0


def metrics_command(last: int | None = None) -> int:
    """Print aggregate metrics for all or the latest runs."""
    if last is not None:
        try:
            last = positive_integer(str(last))
        except ValueError as error:
            raise LocalCIError(f"Invalid --last value: {error}") from error

    data = load_history(Path.cwd())
    runs = data["runs"]
    if last is not None:
        runs = runs[-last:]

    print("LOCALCI EXECUTION METRICS")
    print()

    total = len(runs)
    status_counts = {
        status: sum(str(run.get("status", "")).lower() == status for run in runs)
        for status in ("success", "failed", "partial", "skipped")
    }
    success_rate = (status_counts["success"] / total * 100.0) if total else 0.0
    failure_rate = (status_counts["failed"] / total * 100.0) if total else 0.0

    print(f"Total Runs: {total}")
    print(f"Successful Runs: {status_counts['success']}")
    print(f"Failed Runs: {status_counts['failed']}")
    print(f"Partial Runs: {status_counts['partial']}")
    print(f"Skipped Runs: {status_counts['skipped']}")
    print(f"Success Rate: {success_rate:.2f}%")
    print(f"Failure Rate: {failure_rate:.2f}%")

    durations = [(run, _duration(run.get("duration_seconds"))) for run in runs]
    average = sum(duration for _, duration in durations) / total if total else 0.0
    if durations:
        fastest = min(durations, key=lambda item: item[1])
        slowest = max(durations, key=lambda item: item[1])
        fastest_text = f"{fastest[1]:.2f}s (run {fastest[0].get('run_id', '')})"
        slowest_text = f"{slowest[1]:.2f}s (run {slowest[0].get('run_id', '')})"
    else:
        fastest_text = "N/A"
        slowest_text = "N/A"

    print(f"Average Execution Duration: {average:.2f}s")
    print(f"Fastest Execution: {fastest_text}")
    print(f"Slowest Execution: {slowest_text}")

    stage_totals = sum(_count(run, "total_stages") for run in runs)
    successful_stages = sum(_count(run, "successful_stages") for run in runs)
    failed_stages = sum(_count(run, "failed_stages") for run in runs)
    skipped_stages = sum(_count(run, "skipped_stages") for run in runs)
    print()
    print(f"Total Stages: {stage_totals}")
    print(f"Successful Stages: {successful_stages}")
    print(f"Failed Stages: {failed_stages}")
    print(f"Skipped Stages: {skipped_stages}")
    return SUCCESS
