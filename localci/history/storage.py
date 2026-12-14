"""Safe JSON persistence for local execution records."""

import json
import os
import tempfile
from pathlib import Path
from typing import Any

from localci.utils.exceptions import LocalCIError

FILENAME = ".localci_history.json"


def load_history(project_dir: Path) -> dict[str, Any]:
    """Load and validate the project history, or return an empty history."""
    project_dir = Path(project_dir)
    path = project_dir / FILENAME
    if not path.exists():
        return {"version": 1, "runs": []}

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise LocalCIError(
            f"Malformed JSON in history file {path}: {error}. "
            "Repair or move the file before running again."
        ) from error
    except OSError as error:
        raise LocalCIError(f"Could not read history file {path}: {error}") from error

    if not isinstance(data, dict):
        raise LocalCIError(f"Invalid history schema in {path}: expected a JSON object.")
    if data.get("version") != 1:
        raise LocalCIError(
            f"Invalid history schema in {path}: expected version 1."
        )
    if not isinstance(data.get("runs"), list):
        raise LocalCIError(
            f"Invalid history schema in {path}: \"runs\" must be a list."
        )

    ids: list[str] = []
    for index, run in enumerate(data["runs"]):
        if not isinstance(run, dict):
            raise LocalCIError(
                f"Invalid history schema in {path}: run {index} must be an object."
            )
        run_id = run.get("run_id")
        if not isinstance(run_id, str) or not run_id:
            raise LocalCIError(
                f"Invalid history schema in {path}: run {index} has no valid run_id."
            )
        ids.append(run_id)
    if len(ids) != len(set(ids)):
        raise LocalCIError(
            f"Invalid history schema in {path}: duplicate run_id values are not allowed."
        )
    return data


def save_history(project_dir: Path, data: dict[str, Any]) -> None:
    """Atomically validate and persist history for a project directory."""
    if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("runs"), list):
        raise LocalCIError("Cannot save history: invalid history data schema.")

    ids: list[str] = []
    for index, run in enumerate(data["runs"]):
        if not isinstance(run, dict):
            raise LocalCIError(
                f"Cannot save history: run {index} must be an object."
            )
        run_id = run.get("run_id")
        if not isinstance(run_id, str) or not run_id:
            raise LocalCIError(
                f"Cannot save history: run {index} must have a valid run_id."
            )
        ids.append(run_id)
    if len(ids) != len(set(ids)):
        raise LocalCIError(
            "Cannot save history: duplicate run_id values would overwrite existing records."
        )

    project_dir = Path(project_dir)
    try:
        project_dir.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise LocalCIError(
            f"Could not create history directory {project_dir}: {error}"
        ) from error

    target = project_dir / FILENAME
    temp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=project_dir,
            prefix=".localci_history.",
            suffix=".tmp",
            delete=False,
        ) as temp_file:
            temp_path = Path(temp_file.name)
            json.dump(data, temp_file, indent=2, ensure_ascii=False)
            temp_file.write("\n")
            temp_file.flush()
            os.fsync(temp_file.fileno())
        os.replace(temp_path, target)
        temp_path = None
    except OSError as error:
        raise LocalCIError(
            f"Could not write history file {target}: {error}"
        ) from error
    finally:
        if temp_path is not None:
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                pass
