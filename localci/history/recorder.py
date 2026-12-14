"""Convert pipeline results to safe, persistent history records."""

from datetime import datetime, timezone
from pathlib import Path
import re
import uuid
from typing import Any

from localci.detection.language_detector import detect_languages
from localci.detection.scanner import scan_project
from localci.history.storage import load_history, save_history
from localci.utils.exceptions import LocalCIError


def sanitize_text(value: Any) -> str | None:
    """Mask common credential values while preserving useful diagnostics."""
    if value is None:
        return None
    text = str(value)
    text = re.sub(
        r"(?i)\b(api[_-]?key|token|password|passwd|secret|client[_-]?secret)\b(\s*[:=]\s*|\s+)"
        r"([^\s,;'\"\]]+)",
        lambda match: f"{match.group(1)}{match.group(2)}[REDACTED]",
        text,
    )
    text = re.sub(
        r"(?i)(authorization\s*:\s*bearer\s+)([^\s,;'\"\]]+)",
        r"\1[REDACTED]",
        text,
    )
    text = re.sub(
        r"(?i)(--(?:api[_-]?key|token|password|passwd|secret)(?:=|\s+))"
        r"([^\s]+)",
        r"\1[REDACTED]",
        text,
    )
    text = re.sub(
        r"(?i)\b([A-Z][A-Z0-9_]*(?:KEY|TOKEN|PASSWORD|SECRET)[A-Z0-9_]*)\s*=\s*[^\s]+",
        lambda match: f"{match.group(1)}=[REDACTED]",
        text,
    )
    return text


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _detect_language(project_dir: Path) -> str | None:
    try:
        scan_result = scan_project(project_dir)
        language_result = detect_languages(scan_result)
        names = language_result.get("detected_names", [])
        if names:
            return str(names[0])
    except (OSError, KeyError, TypeError):
        pass
    return None


def _stage_status(status: Any) -> str:
    normalized = str(status).upper()
    if normalized in {"PASSED", "SUCCESS"}:
        return "success"
    if normalized in {"SKIPPED"}:
        return "skipped"
    return "failed"


def build_execution_record(
    configuration: dict[str, Any],
    summary: dict[str, Any],
    project_dir: Path,
) -> dict[str, Any]:
    """Build a sanitized execution record without writing it."""
    project_dir = Path(project_dir)
    stages: list[dict[str, Any]] = []
    for stage in summary.get("stages", []):
        command = stage.get("command")
        if isinstance(command, (list, tuple)):
            command_text = " ".join(str(argument) for argument in command)
        elif command is not None:
            command_text = str(command)
        else:
            command_text = None

        stages.append({
            "name": sanitize_text(stage.get("name")),
            "command": sanitize_text(command_text),
            "status": _stage_status(stage.get("status")),
            "start_time": stage.get("start_time"),
            "end_time": stage.get("end_time"),
            "duration_seconds": float(stage.get("duration", 0.0) or 0.0),
            "exit_code": stage.get("exit_code"),
            "error": sanitize_text(stage.get("error")),
        })

    total = int(summary.get("total", len(stages)))
    passed = int(summary.get("passed", sum(s["status"] == "success" for s in stages)))
    failed = int(summary.get("failed", sum(s["status"] == "failed" for s in stages)))
    skipped = int(summary.get("skipped", sum(s["status"] == "skipped" for s in stages)))

    overall_status = str(summary.get("overall_status", "FAILED")).lower()
    if overall_status not in {"success", "failed", "partial", "skipped"}:
        if skipped == total and total > 0:
            overall_status = "skipped"
        elif passed > 0 and failed > 0:
            overall_status = "partial"
        elif passed == 0 and failed > 0:
            overall_status = "failed"
        elif passed == total and failed == 0:
            overall_status = "success"
        else:
            overall_status = "failed"

    return {
        "run_id": str(uuid.uuid4()),
        "timestamp": _utc_now(),
        "project": sanitize_text(configuration.get("project")),
        "project_path": str(project_dir.resolve()),
        "language": _detect_language(project_dir),
        "status": overall_status,
        "duration_seconds": float(summary.get("duration_seconds", sum(
            s["duration_seconds"] or 0.0 for s in stages
        ))),
        "total_stages": total,
        "successful_stages": passed,
        "failed_stages": failed,
        "skipped_stages": skipped,
        "stages": stages,
    }


def record_execution(
    configuration: dict[str, Any],
    summary: dict[str, Any],
    project_dir: Path,
) -> None:
    """Persist a completed run without changing pipeline exit behavior."""
    try:
        record = build_execution_record(configuration, summary, project_dir)
        history = load_history(project_dir)
        existing_ids = {run["run_id"] for run in history["runs"]}
        if record["run_id"] in existing_ids:
            record["run_id"] = str(uuid.uuid4())
        history["runs"].append(record)
        save_history(project_dir, history)
    except (LocalCIError, OSError, TypeError, ValueError) as error:
        print(f"Warning: could not save execution history: {error}")
