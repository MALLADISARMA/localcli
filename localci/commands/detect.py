"""Implementation of the detect command."""

import json
import os
from pathlib import Path
import shlex
import tempfile
from typing import Any

from localci.core.config_loader import load_config, validate_config
from localci.detection.framework_detector import detect_frameworks
from localci.detection.language_detector import detect_languages
from localci.detection.scanner import scan_project
from localci.detection.suggestion_engine import generate_suggestions
from localci.detection.tool_detector import detect_tools
from localci.utils.constants import CONFIG_FILENAME, GENERAL_ERROR, SUCCESS
from localci.utils.exceptions import LocalCIError

DIVIDER = "=" * 40
SECTION_DIVIDER = "-" * 40


def _print_banner(title: str) -> None:
    """Print a centered section banner."""
    print(DIVIDER)
    print(f"{title:^40}")
    print(DIVIDER)


def _format_detection_report(
    scan_result: dict[str, Any],
    language_result: dict[str, Any],
    framework_result: dict[str, Any],
    tool_result: dict[str, Any],
    suggestions: list[dict[str, Any]],
) -> None:
    """Print a readable detection report without modifying or executing anything."""
    _print_banner("LOCALCI PROJECT DETECTOR")
    print()
    print(f"Project: {scan_result['project_name']}")
    print()

    print("LANGUAGE DETECTION")
    print(SECTION_DIVIDER)
    languages = language_result["languages"]
    if not languages:
        print("No supported project language detected.")
    else:
        for lang in languages:
            print(f"{lang['name']}: Detected")
        print()
        print("Evidence:")
        for evidence in language_result["evidence"]:
            print(f"- {evidence}")
    print()

    print("FRAMEWORK DETECTION")
    print(SECTION_DIVIDER)
    frameworks = framework_result["frameworks"]
    if not frameworks:
        print("No supported framework detected.")
    else:
        for framework in frameworks:
            print(f"{framework['name']}: Detected")
            for evidence in framework["evidence"]:
                print(f"  Evidence: {evidence}")
    print()

    print("BUILD SYSTEM")
    print(SECTION_DIVIDER)
    tools = tool_result["tools"]
    if not tools:
        print("No supported build system or package manager detected.")
    else:
        for tool in tools:
            print(f"{tool['name']}: Detected")
            if tool["is_wrapper"]:
                status_text = f"Available ({tool['executable']})"
            elif tool["available"]:
                status_text = "Available"
            else:
                status_text = "Missing (not found on PATH)"
            print(f"{tool['name']} executable: {status_text}")
    print()

    print("PIPELINE SUGGESTIONS")
    print(SECTION_DIVIDER)
    if not suggestions:
        print("No pipeline stages suggested.")
    else:
        print(
            "Note: These are recommended stages based on project evidence, "
            "not guaranteed working commands."
        )
        print()
        for index, stage in enumerate(suggestions, start=1):
            print(f"[{index}] {stage['name']}")
            print(f"    {shlex.join(stage['command'])}")
            print(f"    Evidence: {', '.join(stage['evidence'])}")
            if not stage["tool_available"]:
                print(f"    Warning: {stage['tool']} executable is not currently available.")
            print()

    unreadable = scan_result.get("unreadable_paths", [])
    if unreadable:
        print("SCAN WARNINGS")
        print(SECTION_DIVIDER)
        for path_str in unreadable:
            print(f"- Skipped inaccessible path: {path_str}")
        print()

    print(DIVIDER)
    print("Detection completed successfully.")
    print(DIVIDER)


def _write_config_atomically(config_path: Path, configuration: dict[str, Any]) -> None:
    """Safely write validated configuration JSON using atomic replacement."""
    temp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=config_path.parent,
            prefix=f".{config_path.name}.",
            suffix=".tmp",
            delete=False,
        ) as temp_file:
            temp_path = Path(temp_file.name)
            json.dump(configuration, temp_file, indent=4)
            temp_file.write("\n")
            temp_file.flush()
            os.fsync(temp_file.fileno())
        os.replace(temp_path, config_path)
    except OSError as error:
        if temp_path is not None and temp_path.exists():
            try:
                temp_path.unlink()
            except OSError:
                pass
        raise LocalCIError(f"could not update configuration: {error}") from error


def _apply_suggestions(config_path: Path, suggestions: list[dict[str, Any]]) -> int:
    """Safely add suggested stages to an empty .localci.json configuration."""
    configuration = load_config(config_path)

    if len(configuration["stages"]) > 0:
        print(
            f"Cannot apply suggestions: {config_path.name} already contains "
            "configured stages. Review or edit the configuration manually."
        )
        return GENERAL_ERROR

    if not suggestions:
        print("No pipeline suggestions to apply. Configuration left unchanged.")
        return SUCCESS

    try:
        answer = input(f"Apply {len(suggestions)} suggested stage(s) to {config_path.name}? [y/N] ")
    except EOFError:
        answer = ""

    if answer.strip().lower() not in {"y", "yes"}:
        print("Apply cancelled. Configuration left unchanged.")
        return SUCCESS

    updated_config = dict(configuration)
    updated_config["stages"] = [
        {"name": suggestion["name"], "command": list(suggestion["command"])}
        for suggestion in suggestions
    ]

    validate_config(updated_config)
    _write_config_atomically(config_path, updated_config)
    print(f"Applied {len(suggestions)} suggested stage(s) to {config_path.name}.")
    return SUCCESS


def detect_command(apply: bool = False) -> int:
    """Scan the current directory, print detection report, and optionally apply stages."""
    working_directory = Path.cwd()
    scan_result = scan_project(working_directory)
    language_result = detect_languages(scan_result)
    framework_result = detect_frameworks(scan_result)
    tool_result = detect_tools(scan_result, language_result)
    suggestions = generate_suggestions(scan_result, language_result, tool_result)

    _format_detection_report(
        scan_result=scan_result,
        language_result=language_result,
        framework_result=framework_result,
        tool_result=tool_result,
        suggestions=suggestions,
    )

    if apply:
        print()
        config_path = working_directory / CONFIG_FILENAME
        return _apply_suggestions(config_path, suggestions)

    return SUCCESS
