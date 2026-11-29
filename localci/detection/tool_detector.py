"""Build system, package manager, and executable availability detection."""

from pathlib import Path, PurePosixPath
import shutil
from typing import Any

from localci.detection.scanner import read_json_file, read_toml_file


def _find_executable(*names: str) -> str | None:
    """Return the resolved path for the first executable found on PATH."""
    for name in names:
        resolved = shutil.which(name)
        if resolved:
            return resolved
    return None


def _add_tool(
    tools: list[dict[str, Any]],
    name: str,
    category: str,
    executable: str,
    available: bool,
    resolved_path: str | None,
    evidence: list[str],
    is_wrapper: bool = False,
) -> None:
    """Append a structured tool detection entry."""
    tools.append(
        {
            "name": name,
            "category": category,
            "executable": executable,
            "available": available,
            "resolved_path": resolved_path,
            "evidence": sorted(dict.fromkeys(evidence)),
            "is_wrapper": is_wrapper,
        }
    )


def detect_tools(
    scan_result: dict[str, Any],
    language_result: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Identify build systems, package managers, wrappers, and tool availability."""
    root: Path = scan_result["root"]
    files: list[str] = scan_result["files"]
    detected_languages = set(
        language_result.get("detected_names", []) if language_result else []
    )

    by_name: dict[str, list[str]] = {}
    for rel_path in files:
        by_name.setdefault(PurePosixPath(rel_path).name, []).append(rel_path)

    tools: list[dict[str, Any]] = []

    # Python tools: pip, Poetry, uv
    python_manifests = (
        by_name.get("pyproject.toml", [])
        + by_name.get("requirements.txt", [])
        + by_name.get("setup.py", [])
        + by_name.get("setup.cfg", [])
    )
    if "Python" in detected_languages or python_manifests:
        pip_path = _find_executable("pip", "pip3")
        pip_evidence = python_manifests or [
            f for f in files if f.endswith(".py")
        ][:3]
        _add_tool(
            tools,
            name="pip",
            category="Python",
            executable="pip",
            available=pip_path is not None,
            resolved_path=pip_path,
            evidence=pip_evidence,
        )

        poetry_evidence: list[str] = list(by_name.get("poetry.lock", []))
        uv_evidence: list[str] = list(by_name.get("uv.lock", []))

        for pyproject_rel in by_name.get("pyproject.toml", []):
            parsed = read_toml_file(root / pyproject_rel)
            if not parsed:
                continue
            tool_section = parsed.get("tool")
            if isinstance(tool_section, dict):
                if "poetry" in tool_section:
                    poetry_evidence.append(f"{pyproject_rel} ([tool.poetry])")
                if "uv" in tool_section:
                    uv_evidence.append(f"{pyproject_rel} ([tool.uv])")

        if poetry_evidence:
            poetry_path = _find_executable("poetry")
            _add_tool(
                tools,
                name="Poetry",
                category="Python",
                executable="poetry",
                available=poetry_path is not None,
                resolved_path=poetry_path,
                evidence=poetry_evidence,
            )

        if uv_evidence:
            uv_path = _find_executable("uv")
            _add_tool(
                tools,
                name="uv",
                category="Python",
                executable="uv",
                available=uv_path is not None,
                resolved_path=uv_path,
                evidence=uv_evidence,
            )

    # Java tools: Maven, Maven Wrapper, Gradle, Gradle Wrapper
    pom_files = by_name.get("pom.xml", [])
    if pom_files:
        mvn_path = _find_executable("mvn")
        _add_tool(
            tools,
            name="Maven",
            category="Java",
            executable="mvn",
            available=mvn_path is not None,
            resolved_path=mvn_path,
            evidence=pom_files,
        )

    mvnw_files = by_name.get("mvnw", []) + by_name.get("mvnw.cmd", [])
    if mvnw_files:
        wrapper_exec = mvnw_files[0]
        _add_tool(
            tools,
            name="Maven Wrapper",
            category="Java",
            executable=wrapper_exec,
            available=True,
            resolved_path=str(root / wrapper_exec),
            evidence=mvnw_files,
            is_wrapper=True,
        )

    gradle_files = (
        by_name.get("build.gradle", [])
        + by_name.get("build.gradle.kts", [])
        + by_name.get("settings.gradle", [])
        + by_name.get("settings.gradle.kts", [])
    )
    if gradle_files:
        gradle_path = _find_executable("gradle")
        _add_tool(
            tools,
            name="Gradle",
            category="Java",
            executable="gradle",
            available=gradle_path is not None,
            resolved_path=gradle_path,
            evidence=gradle_files,
        )

    gradlew_files = by_name.get("gradlew", []) + by_name.get("gradlew.bat", [])
    if gradlew_files:
        wrapper_exec = gradlew_files[0]
        _add_tool(
            tools,
            name="Gradle Wrapper",
            category="Java",
            executable=wrapper_exec,
            available=True,
            resolved_path=str(root / wrapper_exec),
            evidence=gradlew_files,
            is_wrapper=True,
        )

    # JavaScript / TypeScript package managers: pnpm, Yarn, npm
    package_json_files = by_name.get("package.json", [])
    pnpm_evidence = list(by_name.get("pnpm-lock.yaml", []))
    yarn_evidence = list(by_name.get("yarn.lock", []))
    npm_lock_evidence = list(by_name.get("package-lock.json", []))

    for pkg_rel in package_json_files:
        pkg_data = read_json_file(root / pkg_rel)
        if not pkg_data:
            continue
        pkg_manager = pkg_data.get("packageManager")
        if isinstance(pkg_manager, str):
            if pkg_manager.startswith("pnpm@"):
                pnpm_evidence.append(f"{pkg_rel} (packageManager)")
            elif pkg_manager.startswith("yarn@"):
                yarn_evidence.append(f"{pkg_rel} (packageManager)")
            elif pkg_manager.startswith("npm@"):
                npm_lock_evidence.append(f"{pkg_rel} (packageManager)")

    if pnpm_evidence:
        pnpm_path = _find_executable("pnpm")
        _add_tool(
            tools,
            name="pnpm",
            category="JavaScript/TypeScript",
            executable="pnpm",
            available=pnpm_path is not None,
            resolved_path=pnpm_path,
            evidence=pnpm_evidence,
        )

    if yarn_evidence:
        yarn_path = _find_executable("yarn")
        _add_tool(
            tools,
            name="Yarn",
            category="JavaScript/TypeScript",
            executable="yarn",
            available=yarn_path is not None,
            resolved_path=yarn_path,
            evidence=yarn_evidence,
        )

    if npm_lock_evidence or (package_json_files and not pnpm_evidence and not yarn_evidence):
        npm_path = _find_executable("npm")
        _add_tool(
            tools,
            name="npm",
            category="JavaScript/TypeScript",
            executable="npm",
            available=npm_path is not None,
            resolved_path=npm_path,
            evidence=npm_lock_evidence or package_json_files,
        )

    # C / C++ build systems: CMake, Make
    cmake_files = by_name.get("CMakeLists.txt", [])
    if cmake_files:
        cmake_path = _find_executable("cmake")
        _add_tool(
            tools,
            name="CMake",
            category="C/C++",
            executable="cmake",
            available=cmake_path is not None,
            resolved_path=cmake_path,
            evidence=cmake_files,
        )

    makefiles = by_name.get("Makefile", [])
    if makefiles:
        make_path = _find_executable("make")
        _add_tool(
            tools,
            name="Make",
            category="C/C++",
            executable="make",
            available=make_path is not None,
            resolved_path=make_path,
            evidence=makefiles,
        )

    # Go toolchain
    go_mod_files = by_name.get("go.mod", [])
    go_files = [f for f in files if f.endswith(".go")]
    if "Go" in detected_languages or go_mod_files or go_files:
        go_path = _find_executable("go")
        _add_tool(
            tools,
            name="Go toolchain",
            category="Go",
            executable="go",
            available=go_path is not None,
            resolved_path=go_path,
            evidence=go_mod_files or go_files[:3],
        )

    # Rust Cargo
    cargo_files = by_name.get("Cargo.toml", [])
    rs_files = [f for f in files if f.endswith(".rs")]
    if "Rust" in detected_languages or cargo_files or rs_files:
        cargo_path = _find_executable("cargo")
        _add_tool(
            tools,
            name="Cargo",
            category="Rust",
            executable="cargo",
            available=cargo_path is not None,
            resolved_path=cargo_path,
            evidence=cargo_files or rs_files[:3],
        )

    return {
        "tools": tools,
        "detected_names": [item["name"] for item in tools],
    }
