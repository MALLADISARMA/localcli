"""Pipeline stage suggestion engine based on detected project evidence."""

import configparser
import os
from pathlib import Path, PurePosixPath
import re
import shutil
from typing import Any

from localci.detection.scanner import read_json_file, read_text_safe, read_toml_file

NPM_DEFAULT_TEST_SCRIPT = 'echo "Error: no test specified" && exit 1'


def _parent_dir(rel_path: str) -> str:
    """Return the POSIX parent directory ('.' for root files)."""
    parent = PurePosixPath(rel_path).parent.as_posix()
    return parent or "."


def _normalize_pkg(name: str) -> str:
    """Normalize a Python package name."""
    return re.sub(r"[-_.]+", "-", name.strip().lower())


def _extract_req_name(line: str) -> str | None:
    """Extract a Python package name from a requirement line."""
    cleaned = line.split("#", 1)[0].strip()
    if not cleaned or cleaned.startswith("-"):
        return None
    if cleaned.startswith(("http://", "https://", "git+", "file:")):
        return None
    match = re.match(r"^([A-Za-z0-9][A-Za-z0-9._-]*)", cleaned)
    return _normalize_pkg(match.group(1)) if match else None


def _is_requirements_file(rel_path: str) -> bool:
    """Return True if rel_path is a pip requirements file."""
    path_obj = PurePosixPath(rel_path)
    name = path_obj.name.lower()
    if name == "requirements.txt":
        return True
    if name.startswith("requirements") and name.endswith(".txt"):
        return True
    return "requirements" in path_obj.parts[:-1] and name.endswith(".txt")


def _collect_python_metadata(
    root: Path, files: list[str]
) -> tuple[dict[str, list[str]], dict[str, list[str]], list[str]]:
    """Collect evidence for Python test frameworks, linters, and test files."""
    test_evidence: dict[str, list[str]] = {}
    linter_evidence: dict[str, list[str]] = {}
    test_files: list[str] = []

    def _add(mapping: dict[str, list[str]], key: str, evidence: str) -> None:
        items = mapping.setdefault(key, [])
        if evidence not in items:
            items.append(evidence)

    for rel_path in files:
        path_obj = PurePosixPath(rel_path)
        name = path_obj.name
        lower_name = name.lower()

        if path_obj.suffix.lower() == ".py" and (
            lower_name.startswith("test_") or lower_name.endswith("_test.py")
        ):
            test_files.append(rel_path)

        if name in {"pytest.ini", "conftest.py"}:
            _add(test_evidence, "pytest", rel_path)
        elif name in {"ruff.toml", ".ruff.toml"}:
            _add(linter_evidence, "ruff", rel_path)
        elif name == ".flake8":
            _add(linter_evidence, "flake8", rel_path)
        elif name in {".pylintrc", "pylintrc"}:
            _add(linter_evidence, "pylint", rel_path)

        full_path = root / rel_path
        if _is_requirements_file(rel_path):
            content = read_text_safe(full_path) or ""
            for line in content.splitlines():
                pkg = _extract_req_name(line)
                if pkg == "pytest":
                    _add(test_evidence, "pytest", f"{rel_path} (pytest)")
                elif pkg in {"ruff", "flake8", "pylint"}:
                    _add(linter_evidence, pkg, f"{rel_path} ({pkg})")

        elif name == "pyproject.toml":
            parsed = read_toml_file(full_path)
            if not parsed:
                continue
            tool = parsed.get("tool")
            if isinstance(tool, dict):
                if "pytest" in tool:
                    _add(test_evidence, "pytest", f"{rel_path} ([tool.pytest])")
                for linter_name in ("ruff", "flake8", "pylint"):
                    if linter_name in tool:
                        _add(
                            linter_evidence,
                            linter_name,
                            f"{rel_path} ([tool.{linter_name}])",
                        )
                poetry = tool.get("poetry")
                if isinstance(poetry, dict):
                    for sec in ("dependencies", "dev-dependencies"):
                        sec_dict = poetry.get(sec)
                        if isinstance(sec_dict, dict):
                            for dep_name in sec_dict:
                                norm = _normalize_pkg(str(dep_name))
                                if norm == "pytest":
                                    _add(test_evidence, "pytest", f"{rel_path} (pytest)")
                                elif norm in {"ruff", "flake8", "pylint"}:
                                    _add(linter_evidence, norm, f"{rel_path} ({norm})")
                    groups = poetry.get("group")
                    if isinstance(groups, dict):
                        for grp in groups.values():
                            if isinstance(grp, dict) and isinstance(grp.get("dependencies"), dict):
                                for dep_name in grp["dependencies"]:
                                    norm = _normalize_pkg(str(dep_name))
                                    if norm == "pytest":
                                        _add(test_evidence, "pytest", f"{rel_path} (pytest)")
                                    elif norm in {"ruff", "flake8", "pylint"}:
                                        _add(linter_evidence, norm, f"{rel_path} ({norm})")

            dep_lists: list[Any] = []
            project = parsed.get("project")
            if isinstance(project, dict):
                dep_lists.append(project.get("dependencies"))
                opt = project.get("optional-dependencies")
                if isinstance(opt, dict):
                    dep_lists.extend(opt.values())
            dep_groups = parsed.get("dependency-groups")
            if isinstance(dep_groups, dict):
                dep_lists.extend(dep_groups.values())

            for dep_list in dep_lists:
                if not isinstance(dep_list, list):
                    continue
                for item in dep_list:
                    if not isinstance(item, str):
                        continue
                    pkg = _extract_req_name(item)
                    if pkg == "pytest":
                        _add(test_evidence, "pytest", f"{rel_path} (pytest)")
                    elif pkg in {"ruff", "flake8", "pylint"}:
                        _add(linter_evidence, pkg, f"{rel_path} ({pkg})")

        elif name == "setup.cfg":
            content = read_text_safe(full_path)
            if content:
                cfg = configparser.ConfigParser()
                try:
                    cfg.read_string(content)
                except configparser.Error:
                    cfg = None
                if cfg is not None:
                    if cfg.has_section("tool:pytest"):
                        _add(test_evidence, "pytest", f"{rel_path} ([tool:pytest])")
                    if cfg.has_section("flake8"):
                        _add(linter_evidence, "flake8", f"{rel_path} ([flake8])")
                    if cfg.has_section("pylint") or any(
                        sec.startswith("pylint.") for sec in cfg.sections()
                    ):
                        _add(linter_evidence, "pylint", f"{rel_path} ([pylint])")

    return test_evidence, linter_evidence, test_files


def _choose_maven_command(files_set: set[str], directory: str) -> tuple[str, str]:
    """Return the Maven command executable and tool display name for a directory."""
    prefix = "" if directory == "." else f"{directory}/"
    has_cmd = f"{prefix}mvnw.cmd" in files_set
    has_sh = f"{prefix}mvnw" in files_set
    if os.name == "nt" and has_cmd:
        return (f"{prefix}mvnw.cmd" if prefix else "mvnw.cmd"), "Maven Wrapper"
    if has_sh:
        return (f"./{prefix}mvnw" if prefix else "./mvnw"), "Maven Wrapper"
    if has_cmd:
        return (f"{prefix}mvnw.cmd" if prefix else "mvnw.cmd"), "Maven Wrapper"
    return "mvn", "Maven"


def _choose_gradle_command(files_set: set[str], directory: str) -> tuple[str, str]:
    """Return the Gradle command executable and tool display name for a directory."""
    prefix = "" if directory == "." else f"{directory}/"
    has_bat = f"{prefix}gradlew.bat" in files_set
    has_sh = f"{prefix}gradlew" in files_set
    if os.name == "nt" and has_bat:
        return (f"{prefix}gradlew.bat" if prefix else "gradlew.bat"), "Gradle Wrapper"
    if has_sh:
        return (f"./{prefix}gradlew" if prefix else "./gradlew"), "Gradle Wrapper"
    if has_bat:
        return (f"{prefix}gradlew.bat" if prefix else "gradlew.bat"), "Gradle Wrapper"
    return "gradle", "Gradle"


def _choose_node_manager(
    package_data: dict[str, Any],
    files_set: set[str],
    directory: str,
) -> tuple[str, str]:
    """Choose npm, pnpm, or yarn for a package.json directory."""
    pkg_manager = package_data.get("packageManager")
    if isinstance(pkg_manager, str):
        if pkg_manager.startswith("pnpm@"):
            return "pnpm", "pnpm"
        if pkg_manager.startswith("yarn@"):
            return "yarn", "Yarn"
        if pkg_manager.startswith("npm@"):
            return "npm", "npm"

    prefix = "" if directory == "." else f"{directory}/"
    if f"{prefix}pnpm-lock.yaml" in files_set or "pnpm-lock.yaml" in files_set:
        return "pnpm", "pnpm"
    if f"{prefix}yarn.lock" in files_set or "yarn.lock" in files_set:
        return "yarn", "Yarn"
    return "npm", "npm"


def _build_node_script_command(
    manager_cmd: str,
    script_name: str,
    directory: str,
) -> list[str]:
    """Build a command argument list for a package.json script."""
    cmd = [manager_cmd]
    if directory != ".":
        if manager_cmd == "npm":
            cmd.extend(["--prefix", directory])
        elif manager_cmd == "pnpm":
            cmd.extend(["--dir", directory])
        elif manager_cmd == "yarn":
            cmd.extend(["--cwd", directory])

    if script_name == "test":
        cmd.append("test")
    elif manager_cmd == "yarn":
        cmd.append(script_name)
    else:
        cmd.extend(["run", script_name])
    return cmd


def generate_suggestions(
    scan_result: dict[str, Any],
    language_result: dict[str, Any],
    tool_result: dict[str, Any],
) -> list[dict[str, Any]]:
    """Generate evidence-based, deduplicated pipeline stage recommendations."""
    root: Path = scan_result["root"]
    files: list[str] = scan_result["files"]
    directories: set[str] = set(scan_result["directories"])
    files_set = set(files)
    detected_languages = set(language_result.get("detected_names", []))

    tool_availability: dict[str, bool] = {}
    for tool in tool_result.get("tools", []):
        tool_availability[tool["name"]] = bool(tool["available"])

    suggestions: list[dict[str, Any]] = []
    seen_commands: set[tuple[str, ...]] = set()
    used_names: set[str] = set()

    def _add_suggestion(
        base_name: str,
        scope_label: str,
        command: list[str],
        evidence: list[str],
        tool_name: str,
        available: bool,
    ) -> None:
        cmd_key = tuple(command)
        if cmd_key in seen_commands:
            return
        seen_commands.add(cmd_key)

        stage_name = base_name
        if stage_name in used_names:
            stage_name = f"{base_name} ({scope_label})"
        counter = 2
        while stage_name in used_names:
            stage_name = f"{base_name} ({scope_label} #{counter})"
            counter += 1
        used_names.add(stage_name)

        suggestions.append(
            {
                "name": stage_name,
                "command": command,
                "evidence": sorted(dict.fromkeys(evidence)),
                "tool": tool_name,
                "tool_available": available,
                "recommended": True,
            }
        )

    # 1. Python suggestions
    if "Python" in detected_languages:
        python_available = bool(shutil.which("python") or shutil.which("python3"))
        py_markers = [
            f
            for f in files
            if PurePosixPath(f).name
            in {"pyproject.toml", "requirements.txt", "setup.py", "setup.cfg"}
        ]
        py_sources = [f for f in files if f.endswith(".py")]
        test_ev, linter_ev, test_files = _collect_python_metadata(root, files)

        if "pytest" in test_ev:
            _add_suggestion(
                "Unit Tests",
                "Python",
                ["python", "-m", "pytest"],
                test_ev["pytest"],
                "Python",
                python_available,
            )
        elif "tests" in directories or test_files:
            unittest_cmd = ["python", "-m", "unittest", "discover"]
            ev: list[str] = []
            if "tests" in directories:
                unittest_cmd.extend(["-s", "tests"])
                ev.append("tests")
            ev.extend(test_files[:3])
            _add_suggestion(
                "Unit Tests",
                "Python",
                unittest_cmd,
                ev or py_markers,
                "Python",
                python_available,
            )

        if "ruff" in linter_ev:
            _add_suggestion(
                "Lint",
                "Ruff",
                ["python", "-m", "ruff", "check", "."],
                linter_ev["ruff"],
                "Python",
                python_available,
            )
        if "flake8" in linter_ev:
            _add_suggestion(
                "Lint",
                "Flake8",
                ["python", "-m", "flake8"],
                linter_ev["flake8"],
                "Python",
                python_available,
            )
        if "pylint" in linter_ev:
            _add_suggestion(
                "Lint",
                "Pylint",
                ["python", "-m", "pylint", "."],
                linter_ev["pylint"],
                "Python",
                python_available,
            )

        if py_markers or py_sources:
            _add_suggestion(
                "Build",
                "Python",
                ["python", "-m", "compileall", "."],
                py_markers or py_sources[:3],
                "Python",
                python_available,
            )

    # 2. Java Maven suggestions
    pom_files = sorted(f for f in files if PurePosixPath(f).name == "pom.xml")
    for pom_rel in pom_files:
        pom_dir = _parent_dir(pom_rel)
        mvn_cmd, tool_name = _choose_maven_command(files_set, pom_dir)
        scope = "Maven" if pom_dir == "." else pom_dir
        available = tool_availability.get(tool_name, False)

        test_cmd = [mvn_cmd, "test"] if pom_dir == "." else [mvn_cmd, "-f", pom_rel, "test"]
        pkg_cmd = [mvn_cmd, "package"] if pom_dir == "." else [mvn_cmd, "-f", pom_rel, "package"]

        _add_suggestion("Unit Tests", scope, test_cmd, [pom_rel], tool_name, available)
        _add_suggestion("Build", scope, pkg_cmd, [pom_rel], tool_name, available)

    # 3. Java Gradle suggestions
    gradle_files = sorted(
        f
        for f in files
        if PurePosixPath(f).name
        in {"build.gradle", "build.gradle.kts", "settings.gradle", "settings.gradle.kts"}
    )
    gradle_dirs: dict[str, list[str]] = {}
    for gradle_rel in gradle_files:
        gradle_dirs.setdefault(_parent_dir(gradle_rel), []).append(gradle_rel)

    for gradle_dir, ev_files in gradle_dirs.items():
        gradle_cmd, tool_name = _choose_gradle_command(files_set, gradle_dir)
        scope = "Gradle" if gradle_dir == "." else gradle_dir
        available = tool_availability.get(tool_name, False)

        test_cmd = (
            [gradle_cmd, "test"]
            if gradle_dir == "."
            else [gradle_cmd, "-p", gradle_dir, "test"]
        )
        build_cmd = (
            [gradle_cmd, "build"]
            if gradle_dir == "."
            else [gradle_cmd, "-p", gradle_dir, "build"]
        )

        _add_suggestion("Unit Tests", scope, test_cmd, ev_files, tool_name, available)
        _add_suggestion("Build", scope, build_cmd, ev_files, tool_name, available)

    # 4. JavaScript / TypeScript package.json script suggestions
    package_json_files = sorted(
        f for f in files if PurePosixPath(f).name == "package.json"
    )
    for pkg_rel in package_json_files:
        pkg_data = read_json_file(root / pkg_rel)
        if not pkg_data:
            continue
        scripts = pkg_data.get("scripts")
        if not isinstance(scripts, dict):
            continue

        pkg_dir = _parent_dir(pkg_rel)
        manager_cmd, tool_name = _choose_node_manager(pkg_data, files_set, pkg_dir)
        scope = tool_name if pkg_dir == "." else pkg_dir
        available = tool_availability.get(tool_name, False)

        script_mapping = (
            ("test", "Unit Tests"),
            ("lint", "Lint"),
            ("build", "Build"),
        )
        for script_key, stage_label in script_mapping:
            script_value = scripts.get(script_key)
            if not isinstance(script_value, str) or not script_value.strip():
                continue
            if script_key == "test" and script_value.strip() == NPM_DEFAULT_TEST_SCRIPT:
                continue
            cmd = _build_node_script_command(manager_cmd, script_key, pkg_dir)
            _add_suggestion(
                stage_label,
                scope,
                cmd,
                [f"{pkg_rel} (scripts.{script_key})"],
                tool_name,
                available,
            )

    # 5. C / C++ build and verified test suggestions
    cmake_files = sorted(f for f in files if PurePosixPath(f).name == "CMakeLists.txt")
    cmake_dirs: set[str] = set()
    for cmake_rel in cmake_files:
        cmake_dir = _parent_dir(cmake_rel)
        cmake_dirs.add(cmake_dir)
        scope = "CMake" if cmake_dir == "." else cmake_dir
        build_dir = "build" if cmake_dir == "." else f"{cmake_dir}/build"
        cmake_available = tool_availability.get("CMake", False)

        _add_suggestion(
            "Build (Configure)",
            scope,
            ["cmake", "-S", cmake_dir, "-B", build_dir],
            [cmake_rel],
            "CMake",
            cmake_available,
        )
        _add_suggestion(
            "Build",
            scope,
            ["cmake", "--build", build_dir],
            [cmake_rel],
            "CMake",
            cmake_available,
        )

        cmake_content = read_text_safe(root / cmake_rel) or ""
        cleaned_cmake = "\n".join(
            line.split("#", 1)[0] for line in cmake_content.splitlines()
        )
        if re.search(r"\b(enable_testing|add_test)\s*\(", cleaned_cmake, re.IGNORECASE):
            _add_suggestion(
                "Unit Tests",
                scope,
                ["ctest", "--test-dir", build_dir, "--output-on-failure"],
                [f"{cmake_rel} (ctest)"],
                "CMake",
                bool(shutil.which("ctest")),
            )

    if "C" in detected_languages or "C++" in detected_languages:
        makefiles = sorted(f for f in files if PurePosixPath(f).name == "Makefile")
        for mk_rel in makefiles:
            mk_dir = _parent_dir(mk_rel)
            if mk_dir in cmake_dirs:
                continue
            scope = "Make" if mk_dir == "." else mk_dir
            make_available = tool_availability.get("Make", False)
            build_cmd = ["make"] if mk_dir == "." else ["make", "-C", mk_dir]
            _add_suggestion("Build", scope, build_cmd, [mk_rel], "Make", make_available)

            mk_content = read_text_safe(root / mk_rel) or ""
            for target in ("test", "check"):
                if re.search(rf"^{target}\s*:", mk_content, re.MULTILINE):
                    test_cmd = (
                        ["make", target]
                        if mk_dir == "."
                        else ["make", "-C", mk_dir, target]
                    )
                    _add_suggestion(
                        "Unit Tests",
                        scope,
                        test_cmd,
                        [f"{mk_rel} ({target} target)"],
                        "Make",
                        make_available,
                    )
                    break

    # 6. Go suggestions
    go_mods = sorted(f for f in files if PurePosixPath(f).name == "go.mod")
    go_available = tool_availability.get("Go toolchain", False)
    if go_mods:
        for go_mod_rel in go_mods:
            go_dir = _parent_dir(go_mod_rel)
            scope = "Go" if go_dir == "." else go_dir
            test_cmd = (
                ["go", "test", "./..."]
                if go_dir == "."
                else ["go", "-C", go_dir, "test", "./..."]
            )
            build_cmd = (
                ["go", "build", "./..."]
                if go_dir == "."
                else ["go", "-C", go_dir, "build", "./..."]
            )
            _add_suggestion(
                "Unit Tests", scope, test_cmd, [go_mod_rel], "Go toolchain", go_available
            )
            _add_suggestion(
                "Build", scope, build_cmd, [go_mod_rel], "Go toolchain", go_available
            )
    elif "Go" in detected_languages:
        go_sources = [f for f in files if f.endswith(".go")][:3]
        _add_suggestion(
            "Unit Tests",
            "Go",
            ["go", "test", "./..."],
            go_sources,
            "Go toolchain",
            go_available,
        )
        _add_suggestion(
            "Build",
            "Go",
            ["go", "build", "./..."],
            go_sources,
            "Go toolchain",
            go_available,
        )

    # 7. Rust suggestions
    cargo_tomls = sorted(f for f in files if PurePosixPath(f).name == "Cargo.toml")
    cargo_available = tool_availability.get("Cargo", False)
    for cargo_rel in cargo_tomls:
        cargo_dir = _parent_dir(cargo_rel)
        scope = "Rust" if cargo_dir == "." else cargo_dir
        test_cmd = (
            ["cargo", "test"]
            if cargo_dir == "."
            else ["cargo", "test", "--manifest-path", cargo_rel]
        )
        build_cmd = (
            ["cargo", "build"]
            if cargo_dir == "."
            else ["cargo", "build", "--manifest-path", cargo_rel]
        )
        _add_suggestion("Unit Tests", scope, test_cmd, [cargo_rel], "Cargo", cargo_available)
        _add_suggestion("Build", scope, build_cmd, [cargo_rel], "Cargo", cargo_available)

    return suggestions
