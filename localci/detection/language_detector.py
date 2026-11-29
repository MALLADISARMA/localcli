"""Language detection from scanned project files and markers."""

from pathlib import Path, PurePosixPath
import re
from typing import Any

from localci.detection.scanner import read_text_safe

MAX_SOURCE_EVIDENCE = 10

PYTHON_MARKERS = frozenset({"pyproject.toml", "requirements.txt", "setup.py", "setup.cfg"})
JAVA_MARKERS = frozenset(
    {
        "pom.xml",
        "build.gradle",
        "build.gradle.kts",
        "settings.gradle",
        "settings.gradle.kts",
    }
)
JS_TS_LOCKFILES = frozenset({"package-lock.json", "yarn.lock", "pnpm-lock.yaml"})

JS_EXTENSIONS = frozenset({".js", ".jsx", ".mjs", ".cjs"})
TS_EXTENSIONS = frozenset({".ts", ".tsx", ".mts", ".cts"})
C_EXTENSIONS = frozenset({".c"})
CPP_EXTENSIONS = frozenset({".cpp", ".cc", ".cxx", ".hpp", ".hh", ".hxx"})


def _parent_dir(rel_path: str) -> str:
    """Return the POSIX parent directory ('.' for root files)."""
    parent = PurePosixPath(rel_path).parent.as_posix()
    return parent or "."


def _is_under_dir(rel_path: str, directory: str) -> bool:
    """Return True if rel_path is inside directory ('.' matches everything)."""
    if directory == ".":
        return True
    return rel_path == directory or rel_path.startswith(f"{directory}/")


def _build_entry(
    name: str,
    markers: list[str],
    source_files: list[str],
) -> dict[str, Any]:
    """Build a normalized language detection result entry."""
    ordered_markers = sorted(dict.fromkeys(markers))
    ordered_sources = sorted(dict.fromkeys(source_files))
    limited_sources = ordered_sources[:MAX_SOURCE_EVIDENCE]
    evidence = ordered_markers + limited_sources
    return {
        "name": name,
        "confidence": "strong" if ordered_markers else "source",
        "markers": ordered_markers,
        "source_files": ordered_sources,
        "evidence": evidence,
    }


def _strip_cmake_comments(text: str) -> str:
    """Remove # comments from CMakeLists.txt text."""
    return "\n".join(line.split("#", 1)[0] for line in text.splitlines())


def _inspect_cmake_language(cmake_path: Path) -> str:
    """Infer C vs C++ from CMakeLists.txt when no source files are present."""
    content = read_text_safe(cmake_path) or ""
    cleaned = _strip_cmake_comments(content)
    match = re.search(r"project\s*\([^)]*LANGUAGES\s+([^)]+)\)", cleaned, re.IGNORECASE)
    if match:
        tokens = {token.upper() for token in re.findall(r"[A-Za-z]+", match.group(1))}
        if "C" in tokens and "CXX" not in tokens:
            return "C"
    if re.search(r"\bmain\.c\b", cleaned) and not re.search(
        r"\b\w+\.(cpp|cc|cxx)\b", cleaned
    ):
        return "C"
    return "C++"


def _inspect_makefile_languages(makefile_path: Path) -> list[str]:
    """Detect explicit C/C++ compiler or source clues in a Makefile."""
    content = read_text_safe(makefile_path) or ""
    cleaned = "\n".join(
        line for line in content.splitlines() if not line.lstrip().startswith("#")
    )
    detected: list[str] = []
    if re.search(r"\b(g\+\+|clang\+\+|CXX)\b|\.\b(cpp|cc|cxx)\b", cleaned):
        detected.append("C++")
    if re.search(r"\b(gcc|clang)\b|\bCC\s*[:?]?=|\.\bc\b", cleaned):
        detected.append("C")
    return detected


def detect_languages(scan_result: dict[str, Any]) -> dict[str, Any]:
    """Identify supported programming languages and supporting evidence."""
    root: Path = scan_result["root"]
    files: list[str] = scan_result["files"]

    python_markers: list[str] = []
    python_sources: list[str] = []

    java_markers: list[str] = []
    java_sources: list[str] = []

    go_markers: list[str] = []
    go_sources: list[str] = []

    rust_markers: list[str] = []
    rust_sources: list[str] = []

    js_markers_by_dir: dict[str, list[str]] = {}
    ts_markers_by_dir: dict[str, list[str]] = {}
    js_sources: list[str] = []
    ts_sources: list[str] = []

    c_sources: list[str] = []
    cpp_sources: list[str] = []
    header_files: list[str] = []
    cmake_files: list[str] = []
    makefiles: list[str] = []

    for rel_path in files:
        path_obj = PurePosixPath(rel_path)
        name = path_obj.name
        suffix = path_obj.suffix.lower()
        parent = _parent_dir(rel_path)

        if name in PYTHON_MARKERS:
            python_markers.append(rel_path)
        elif suffix == ".py":
            python_sources.append(rel_path)

        if name in JAVA_MARKERS:
            java_markers.append(rel_path)
        elif suffix == ".java":
            java_sources.append(rel_path)

        if name == "go.mod":
            go_markers.append(rel_path)
        elif suffix == ".go":
            go_sources.append(rel_path)

        if name == "Cargo.toml":
            rust_markers.append(rel_path)
        elif suffix == ".rs":
            rust_sources.append(rel_path)

        if name == "tsconfig.json":
            ts_markers_by_dir.setdefault(parent, []).append(rel_path)
        elif name == "package.json" or name in JS_TS_LOCKFILES:
            js_markers_by_dir.setdefault(parent, []).append(rel_path)
        elif suffix in TS_EXTENSIONS:
            ts_sources.append(rel_path)
        elif suffix in JS_EXTENSIONS:
            js_sources.append(rel_path)

        if name == "CMakeLists.txt":
            cmake_files.append(rel_path)
        elif name == "Makefile":
            makefiles.append(rel_path)
        elif suffix in C_EXTENSIONS:
            c_sources.append(rel_path)
        elif suffix in CPP_EXTENSIONS:
            cpp_sources.append(rel_path)
        elif suffix == ".h":
            header_files.append(rel_path)

    detected: list[dict[str, Any]] = []

    if python_markers or python_sources:
        detected.append(_build_entry("Python", python_markers, python_sources))

    if java_markers or java_sources:
        detected.append(_build_entry("Java", java_markers, java_sources))

    # Assign package.json/lockfiles to TypeScript when TS is present in that scope,
    # and to JavaScript when JS source files exist or no TS markers/files exist.
    ts_markers: list[str] = []
    for markers in ts_markers_by_dir.values():
        ts_markers.extend(markers)
    js_markers: list[str] = []

    all_node_dirs = sorted(set(js_markers_by_dir) | set(ts_markers_by_dir))
    for node_dir in all_node_dirs:
        has_ts_in_scope = node_dir in ts_markers_by_dir or any(
            _is_under_dir(src, node_dir) for src in ts_sources
        )
        has_js_in_scope = any(_is_under_dir(src, node_dir) for src in js_sources)
        dir_node_markers = js_markers_by_dir.get(node_dir, [])

        if has_ts_in_scope:
            ts_markers.extend(dir_node_markers)
            if has_js_in_scope:
                js_markers.extend(dir_node_markers)
        elif dir_node_markers:
            js_markers.extend(dir_node_markers)

    if ts_markers or ts_sources:
        detected.append(_build_entry("TypeScript", ts_markers, ts_sources))

    if js_markers or js_sources:
        detected.append(_build_entry("JavaScript", js_markers, js_sources))

    # C and C++ detection with Makefile/CMakeLists.txt association.
    c_markers: list[str] = []
    cpp_markers: list[str] = []

    for cmake_rel in cmake_files:
        cmake_dir = _parent_dir(cmake_rel)
        has_c = any(_is_under_dir(src, cmake_dir) for src in c_sources)
        has_cpp = any(_is_under_dir(src, cmake_dir) for src in cpp_sources)
        if has_c:
            c_markers.append(cmake_rel)
        if has_cpp:
            cpp_markers.append(cmake_rel)
        if not has_c and not has_cpp:
            inferred = _inspect_cmake_language(root / cmake_rel)
            if inferred == "C":
                c_markers.append(cmake_rel)
            else:
                cpp_markers.append(cmake_rel)

    for mk_rel in makefiles:
        mk_dir = _parent_dir(mk_rel)
        has_c = any(_is_under_dir(src, mk_dir) for src in c_sources)
        has_cpp = any(_is_under_dir(src, mk_dir) for src in cpp_sources)
        if has_c:
            c_markers.append(mk_rel)
        if has_cpp:
            cpp_markers.append(mk_rel)
        if not has_c and not has_cpp:
            for lang in _inspect_makefile_languages(root / mk_rel):
                if lang == "C":
                    c_markers.append(mk_rel)
                elif lang == "C++":
                    cpp_markers.append(mk_rel)

    if c_markers or c_sources:
        c_all_sources = c_sources + header_files
        detected.append(_build_entry("C", c_markers, c_all_sources))
    elif header_files and not cpp_sources and not cpp_markers and (cmake_files or makefiles):
        detected.append(_build_entry("C", c_markers, header_files))

    if cpp_markers or cpp_sources:
        cpp_all_sources = cpp_sources + (header_files if not (c_markers or c_sources) else [])
        detected.append(_build_entry("C++", cpp_markers, cpp_all_sources))

    if go_markers or go_sources:
        detected.append(_build_entry("Go", go_markers, go_sources))

    if rust_markers or rust_sources:
        detected.append(_build_entry("Rust", rust_markers, rust_sources))

    # Order strong detections before source-only detections while preserving relative order.
    detected.sort(key=lambda item: 0 if item["confidence"] == "strong" else 1)

    combined_evidence: list[str] = []
    seen_evidence: set[str] = set()
    for item in detected:
        for ev in item["evidence"]:
            if ev not in seen_evidence:
                seen_evidence.add(ev)
                combined_evidence.append(ev)

    return {
        "languages": detected,
        "detected_names": [item["name"] for item in detected],
        "evidence": combined_evidence,
    }
