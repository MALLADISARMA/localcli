"""Project directory scanner and safe configuration file readers."""

import json
from pathlib import Path
import re
from typing import Any

try:
    import tomllib  # Python 3.11+
except ModuleNotFoundError:  # pragma: no cover - exercised on Python 3.10
    tomllib = None

IGNORED_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        ".gradle",
        ".mypy_cache",
        ".next",
        ".pytest_cache",
        ".ruff_cache",
        ".tox",
        ".venv",
        "venv",
        "node_modules",
        "__pycache__",
        "dist",
        "build",
        "target",
        ".idea",
        ".vscode",
    }
)


def scan_project(root: Path | None = None) -> dict[str, Any]:
    """Scan a project directory safely without modifying files or following symlinks."""
    project_root = root if root is not None else Path.cwd()
    files: list[str] = []
    directories: list[str] = []
    unreadable_paths: list[str] = []

    def _walk(current_dir: Path) -> None:
        try:
            entries = sorted(current_dir.iterdir(), key=lambda entry: entry.name)
        except OSError:
            if current_dir == project_root:
                unreadable_paths.append(".")
            else:
                unreadable_paths.append(current_dir.relative_to(project_root).as_posix())
            return

        for entry in entries:
            try:
                is_symlink = entry.is_symlink()
                is_dir = not is_symlink and entry.is_dir()
                is_file = not is_symlink and entry.is_file()
            except OSError:
                unreadable_paths.append(entry.relative_to(project_root).as_posix())
                continue

            if is_dir:
                if entry.name in IGNORED_DIRS:
                    continue
                directories.append(entry.relative_to(project_root).as_posix())
                _walk(entry)
            elif is_file:
                files.append(entry.relative_to(project_root).as_posix())

    _walk(project_root)

    return {
        "root": project_root,
        "project_name": project_root.name or str(project_root),
        "files": files,
        "directories": directories,
        "unreadable_paths": unreadable_paths,
        "is_empty": len(files) == 0 and len(directories) == 0,
    }


def read_text_safe(path: Path) -> str | None:
    """Read a UTF-8 text file safely, returning None on decode or OS errors."""
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def read_json_file(path: Path) -> dict[str, Any] | None:
    """Parse a JSON object file safely, returning None on invalid or unreadable files."""
    content = read_text_safe(path)
    if content is None:
        return None
    try:
        parsed = json.loads(content)
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


def _strip_toml_comment(line: str) -> str:
    """Remove trailing TOML comments outside single or double quoted strings."""
    in_single = False
    in_double = False
    escaped = False
    for index, char in enumerate(line):
        if escaped:
            escaped = False
            continue
        if char == "\\" and in_double:
            escaped = True
            continue
        if char == "'" and not in_double:
            in_single = not in_single
        elif char == '"' and not in_single:
            in_double = not in_double
        elif char == "#" and not in_single and not in_double:
            return line[:index]
    return line


def _split_toml_items(text: str) -> list[str]:
    """Split top-level comma-separated TOML items respecting quotes and nesting."""
    items: list[str] = []
    current: list[str] = []
    depth = 0
    in_single = False
    in_double = False
    escaped = False

    for char in text:
        if escaped:
            current.append(char)
            escaped = False
            continue
        if char == "\\" and in_double:
            current.append(char)
            escaped = True
            continue
        if char == "'" and not in_double:
            in_single = not in_single
            current.append(char)
        elif char == '"' and not in_single:
            in_double = not in_double
            current.append(char)
        elif not in_single and not in_double:
            if char in "[{":
                depth += 1
                current.append(char)
            elif char in "]}":
                depth = max(0, depth - 1)
                current.append(char)
            elif char == "," and depth == 0:
                piece = "".join(current).strip()
                if piece:
                    items.append(piece)
                current = []
            else:
                current.append(char)
        else:
            current.append(char)

    tail = "".join(current).strip()
    if tail:
        items.append(tail)
    return items


def _split_toml_assignment(line: str) -> tuple[str, str] | None:
    """Split a TOML key = value line outside quotes."""
    in_single = False
    in_double = False
    escaped = False
    for index, char in enumerate(line):
        if escaped:
            escaped = False
            continue
        if char == "\\" and in_double:
            escaped = True
            continue
        if char == "'" and not in_double:
            in_single = not in_single
        elif char == '"' and not in_single:
            in_double = not in_double
        elif char == "=" and not in_single and not in_double:
            return line[:index].strip(), line[index + 1 :].strip()
    return None


def _split_toml_key_path(raw_key: str) -> list[str]:
    """Split a dotted TOML key path, stripping surrounding quotes on key segments."""
    parts: list[str] = []
    current: list[str] = []
    in_single = False
    in_double = False

    for char in raw_key:
        if char == "'" and not in_double:
            in_single = not in_single
        elif char == '"' and not in_single:
            in_double = not in_double
        elif char == "." and not in_single and not in_double:
            segment = "".join(current).strip()
            if segment:
                parts.append(segment)
            current = []
        else:
            current.append(char)

    tail = "".join(current).strip()
    if tail:
        parts.append(tail)
    return parts


def _parse_toml_value(raw_value: str) -> Any:
    """Parse a basic TOML value for Python 3.10 fallback compatibility."""
    value = raw_value.strip()
    if not value:
        return ""
    if (value.startswith('"""') and value.endswith('"""') and len(value) >= 6) or (
        value.startswith("'''") and value.endswith("'''") and len(value) >= 6
    ):
        return value[3:-3]
    if (value.startswith('"') and value.endswith('"')) or (
        value.startswith("'") and value.endswith("'")
    ):
        return value[1:-1]
    if value == "true":
        return True
    if value == "false":
        return False
    if re.fullmatch(r"[+-]?\d+", value):
        return int(value)
    if value.startswith("[") and value.endswith("]"):
        inner = value[1:-1].strip()
        if not inner:
            return []
        return [_parse_toml_value(item) for item in _split_toml_items(inner)]
    if value.startswith("{") and value.endswith("}"):
        inner = value[1:-1].strip()
        table: dict[str, Any] = {}
        if not inner:
            return table
        for item in _split_toml_items(inner):
            assignment = _split_toml_assignment(item)
            if assignment is None:
                continue
            key_path = _split_toml_key_path(assignment[0])
            parsed_val = _parse_toml_value(assignment[1])
            target = table
            for key in key_path[:-1]:
                target = target.setdefault(key, {})
            if key_path:
                target[key_path[-1]] = parsed_val
        return table
    return value


def _bracket_balance(text: str) -> int:
    """Compute net open brackets/braces outside quoted strings."""
    balance = 0
    in_single = False
    in_double = False
    escaped = False
    for char in text:
        if escaped:
            escaped = False
            continue
        if char == "\\" and in_double:
            escaped = True
            continue
        if char == "'" and not in_double:
            in_single = not in_single
        elif char == '"' and not in_single:
            in_double = not in_double
        elif not in_single and not in_double:
            if char in "[{":
                balance += 1
            elif char in "]}":
                balance -= 1
    return balance


def _parse_toml_fallback(content: str) -> dict[str, Any]:
    """Parse common TOML sections, arrays, and inline tables on Python 3.10."""
    data: dict[str, Any] = {}
    current_table: dict[str, Any] = data
    pending_key: str | None = None
    pending_chunks: list[str] = []
    pending_balance = 0

    for raw_line in content.splitlines():
        cleaned = _strip_toml_comment(raw_line).strip()
        if not cleaned:
            continue

        if pending_key is not None:
            pending_chunks.append(cleaned)
            pending_balance += _bracket_balance(cleaned)
            if pending_balance <= 0:
                full_value = " ".join(pending_chunks)
                key_path = _split_toml_key_path(pending_key)
                target = current_table
                for key in key_path[:-1]:
                    target = target.setdefault(key, {})
                if key_path:
                    target[key_path[-1]] = _parse_toml_value(full_value)
                pending_key = None
                pending_chunks = []
                pending_balance = 0
            continue

        if cleaned.startswith("[[") and cleaned.endswith("]]"):
            header = cleaned[2:-2].strip()
            key_path = _split_toml_key_path(header)
            target = data
            for key in key_path[:-1]:
                target = target.setdefault(key, {})
            if key_path:
                array_list = target.setdefault(key_path[-1], [])
                if isinstance(array_list, list):
                    new_item: dict[str, Any] = {}
                    array_list.append(new_item)
                    current_table = new_item
            continue

        if cleaned.startswith("[") and cleaned.endswith("]"):
            header = cleaned[1:-1].strip()
            key_path = _split_toml_key_path(header)
            target = data
            for key in key_path:
                existing = target.get(key)
                if not isinstance(existing, dict):
                    target[key] = {}
                target = target[key]
            current_table = target
            continue

        assignment = _split_toml_assignment(cleaned)
        if assignment is None:
            continue
        raw_key, raw_value = assignment
        balance = _bracket_balance(raw_value)
        if balance > 0:
            pending_key = raw_key
            pending_chunks = [raw_value]
            pending_balance = balance
        else:
            key_path = _split_toml_key_path(raw_key)
            target = current_table
            for key in key_path[:-1]:
                existing = target.get(key)
                if not isinstance(existing, dict):
                    target[key] = {}
                target = target[key]
            if key_path:
                target[key_path[-1]] = _parse_toml_value(raw_value)

    return data


def read_toml_file(path: Path) -> dict[str, Any] | None:
    """Parse a TOML file safely using tomllib (3.11+) or a Python 3.10 fallback."""
    content = read_text_safe(path)
    if content is None:
        return None
    if tomllib is not None:
        try:
            parsed = tomllib.loads(content)
        except tomllib.TOMLDecodeError:
            return None
        return parsed if isinstance(parsed, dict) else None
    try:
        return _parse_toml_fallback(content)
    except Exception:
        return None
