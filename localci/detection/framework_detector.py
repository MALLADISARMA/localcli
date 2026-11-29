"""Framework detection from project manifest and dependency files."""

import ast
import configparser
from pathlib import Path, PurePosixPath
import re
from typing import Any
import xml.etree.ElementTree as ET

from localci.detection.scanner import read_json_file, read_text_safe, read_toml_file

PYTHON_FRAMEWORKS = {
    "django": "Django",
    "flask": "Flask",
    "fastapi": "FastAPI",
}

JS_FRAMEWORKS = {
    "react": "React",
    "next": "Next.js",
    "express": "Express",
}


def _normalize_python_package(name: str) -> str:
    """Normalize a Python package name according to PEP 503 rules."""
    return re.sub(r"[-_.]+", "-", name.strip().lower())


def _extract_requirement_name(requirement_line: str) -> str | None:
    """Extract the package name from a pip/PEP 508 requirement string."""
    stripped = requirement_line.split("#", 1)[0].strip()
    if not stripped or stripped.startswith("-"):
        return None
    if stripped.startswith(("http://", "https://", "git+", "file:")):
        return None
    match = re.match(r"^([A-Za-z0-9][A-Za-z0-9._-]*)", stripped)
    if not match:
        return None
    return _normalize_python_package(match.group(1))


def _is_requirements_file(rel_path: str) -> bool:
    """Return True if rel_path looks like a pip requirements text file."""
    path_obj = PurePosixPath(rel_path)
    name = path_obj.name.lower()
    if name == "requirements.txt":
        return True
    if name.startswith("requirements") and name.endswith(".txt"):
        return True
    return "requirements" in path_obj.parts[:-1] and name.endswith(".txt")


def _extract_python_deps_from_pyproject(data: dict[str, Any]) -> set[str]:
    """Collect declared Python dependency package names from parsed pyproject.toml."""
    packages: set[str] = set()

    project = data.get("project")
    if isinstance(project, dict):
        deps = project.get("dependencies")
        if isinstance(deps, list):
            for item in deps:
                if isinstance(item, str):
                    pkg = _extract_requirement_name(item)
                    if pkg:
                        packages.add(pkg)

        optional_deps = project.get("optional-dependencies")
        if isinstance(optional_deps, dict):
            for group_list in optional_deps.values():
                if isinstance(group_list, list):
                    for item in group_list:
                        if isinstance(item, str):
                            pkg = _extract_requirement_name(item)
                            if pkg:
                                packages.add(pkg)

    dep_groups = data.get("dependency-groups")
    if isinstance(dep_groups, dict):
        for group_list in dep_groups.values():
            if isinstance(group_list, list):
                for item in group_list:
                    if isinstance(item, str):
                        pkg = _extract_requirement_name(item)
                        if pkg:
                            packages.add(pkg)

    tool = data.get("tool")
    if isinstance(tool, dict):
        poetry = tool.get("poetry")
        if isinstance(poetry, dict):
            for section_name in ("dependencies", "dev-dependencies"):
                section = poetry.get(section_name)
                if isinstance(section, dict):
                    for pkg_name in section:
                        if isinstance(pkg_name, str):
                            packages.add(_normalize_python_package(pkg_name))
            groups = poetry.get("group")
            if isinstance(groups, dict):
                for group_cfg in groups.values():
                    if isinstance(group_cfg, dict):
                        group_deps = group_cfg.get("dependencies")
                        if isinstance(group_deps, dict):
                            for pkg_name in group_deps:
                                if isinstance(pkg_name, str):
                                    packages.add(_normalize_python_package(pkg_name))

    return packages


def _extract_python_deps_from_setup_cfg(content: str) -> set[str]:
    """Collect declared Python dependencies from setup.cfg using configparser."""
    parser = configparser.ConfigParser()
    try:
        parser.read_string(content)
    except configparser.Error:
        return set()

    packages: set[str] = set()
    if parser.has_section("options") and parser.has_option("options", "install_requires"):
        raw = parser.get("options", "install_requires")
        for line in raw.splitlines():
            pkg = _extract_requirement_name(line)
            if pkg:
                packages.add(pkg)

    if parser.has_section("options.extras_require"):
        for _, raw in parser.items("options.extras_require"):
            for line in raw.splitlines():
                pkg = _extract_requirement_name(line)
                if pkg:
                    packages.add(pkg)

    return packages


def _extract_strings_from_ast(node: ast.AST) -> list[str]:
    """Extract string constants from simple list, tuple, set, or dict AST nodes."""
    results: list[str] = []
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        results.append(node.value)
    elif isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        for element in node.elts:
            results.extend(_extract_strings_from_ast(element))
    elif isinstance(node, ast.Dict):
        for val in node.values:
            results.extend(_extract_strings_from_ast(val))
    return results


def _extract_python_deps_from_setup_py(content: str) -> set[str]:
    """Collect declared dependencies from setup.py statically via AST without executing code."""
    try:
        tree = ast.parse(content)
    except SyntaxError:
        return set()

    packages: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        is_setup_call = (
            (isinstance(node.func, ast.Name) and node.func.id == "setup")
            or (isinstance(node.func, ast.Attribute) and node.func.attr == "setup")
        )
        if not is_setup_call:
            continue
        for kw in node.keywords:
            if kw.arg in {"install_requires", "extras_require"}:
                for raw_req in _extract_strings_from_ast(kw.value):
                    pkg = _extract_requirement_name(raw_req)
                    if pkg:
                        packages.add(pkg)
    return packages


def _local_tag(tag: str) -> str:
    """Strip an XML namespace prefix if present."""
    if "}" in tag:
        return tag.split("}", 1)[1]
    return tag


def _child_text(element: ET.Element, name: str) -> str:
    """Return stripped text of the first direct child matching local tag name."""
    for child in element:
        if _local_tag(child.tag) == name and child.text:
            return child.text.strip()
    return ""


def _pom_has_spring_boot(content: str) -> bool:
    """Inspect Maven pom.xml parent and dependency elements for Spring Boot."""
    try:
        root = ET.fromstring(content)
    except ET.ParseError:
        return False

    for elem in root.iter():
        tag = _local_tag(elem.tag)
        if tag in {"parent", "dependency"}:
            group_id = _child_text(elem, "groupId")
            artifact_id = _child_text(elem, "artifactId")
            if group_id == "org.springframework.boot":
                return True
            if artifact_id.startswith("spring-boot-starter"):
                return True
    return False


def _strip_gradle_comments(content: str) -> str:
    """Remove /* ... */ and // ... comments from Gradle build scripts."""
    without_block = re.sub(r"/\*.*?\*/", "", content, flags=re.DOTALL)
    return re.sub(r"//.*", "", without_block)


def _gradle_has_spring_boot(content: str) -> bool:
    """Inspect Gradle build configuration for Spring Boot plugins or starters."""
    cleaned = _strip_gradle_comments(content)
    return bool(
        re.search(
            r"""['"]org\.springframework\.boot['":]|\bspring-boot-starter\b""",
            cleaned,
        )
    )


def detect_frameworks(scan_result: dict[str, Any]) -> dict[str, Any]:
    """Identify supported frameworks using project dependency and manifest evidence."""
    root: Path = scan_result["root"]
    files: list[str] = scan_result["files"]

    framework_evidence: dict[str, tuple[str, list[str]]] = {}

    def _add_evidence(framework_name: str, language: str, evidence_item: str) -> None:
        if framework_name not in framework_evidence:
            framework_evidence[framework_name] = (language, [])
        ev_list = framework_evidence[framework_name][1]
        if evidence_item not in ev_list:
            ev_list.append(evidence_item)

    for rel_path in files:
        path_obj = PurePosixPath(rel_path)
        name = path_obj.name
        full_path = root / rel_path

        if _is_requirements_file(rel_path):
            content = read_text_safe(full_path)
            if content is not None:
                for line in content.splitlines():
                    pkg = _extract_requirement_name(line)
                    if pkg and pkg in PYTHON_FRAMEWORKS:
                        _add_evidence(
                            PYTHON_FRAMEWORKS[pkg],
                            "Python",
                            f"{rel_path} ({pkg})",
                        )

        elif name == "pyproject.toml":
            parsed_toml = read_toml_file(full_path)
            if parsed_toml is not None:
                for pkg in sorted(_extract_python_deps_from_pyproject(parsed_toml)):
                    if pkg in PYTHON_FRAMEWORKS:
                        _add_evidence(
                            PYTHON_FRAMEWORKS[pkg],
                            "Python",
                            f"{rel_path} ({pkg})",
                        )

        elif name == "setup.cfg":
            content = read_text_safe(full_path)
            if content is not None:
                for pkg in sorted(_extract_python_deps_from_setup_cfg(content)):
                    if pkg in PYTHON_FRAMEWORKS:
                        _add_evidence(
                            PYTHON_FRAMEWORKS[pkg],
                            "Python",
                            f"{rel_path} ({pkg})",
                        )

        elif name == "setup.py":
            content = read_text_safe(full_path)
            if content is not None:
                for pkg in sorted(_extract_python_deps_from_setup_py(content)):
                    if pkg in PYTHON_FRAMEWORKS:
                        _add_evidence(
                            PYTHON_FRAMEWORKS[pkg],
                            "Python",
                            f"{rel_path} ({pkg})",
                        )

        elif name == "pom.xml":
            content = read_text_safe(full_path)
            if content is not None and _pom_has_spring_boot(content):
                _add_evidence("Spring Boot", "Java", rel_path)

        elif name in {"build.gradle", "build.gradle.kts"}:
            content = read_text_safe(full_path)
            if content is not None and _gradle_has_spring_boot(content):
                _add_evidence("Spring Boot", "Java", rel_path)

        elif name == "package.json":
            package_data = read_json_file(full_path)
            if package_data is not None:
                for section_name in ("dependencies", "devDependencies"):
                    section = package_data.get(section_name)
                    if not isinstance(section, dict):
                        continue
                    for dep_name in section:
                        if dep_name in JS_FRAMEWORKS:
                            _add_evidence(
                                JS_FRAMEWORKS[dep_name],
                                "JavaScript/TypeScript",
                                f"{rel_path} ({section_name}.{dep_name})",
                            )

    frameworks = [
        {
            "name": fw_name,
            "language": lang,
            "evidence": ev_list,
        }
        for fw_name, (lang, ev_list) in framework_evidence.items()
    ]

    return {
        "frameworks": frameworks,
        "detected_names": [item["name"] for item in frameworks],
    }
