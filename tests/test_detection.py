"""Tests for Phase 3 project detection and pipeline recommendations."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from localci.cli import main
from localci.detection.framework_detector import detect_frameworks
from localci.detection.language_detector import detect_languages
from localci.detection.scanner import scan_project
from localci.detection.suggestion_engine import generate_suggestions
from localci.detection.tool_detector import detect_tools
from localci.utils.constants import SUCCESS


class DetectionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def write(self, name: str, content: str = "") -> Path:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def scan(self):
        return scan_project(self.root)

    def test_scanner_finds_markers_and_ignores_dependency_directories(self) -> None:
        self.write("pyproject.toml")
        self.write("src/app.py")
        self.write("node_modules/pkg/ignored.js")
        self.write(".git/config")
        result = self.scan()
        self.assertIn("pyproject.toml", result["files"])
        self.assertIn("src/app.py", result["files"])
        self.assertFalse(any("node_modules" in item or ".git" in item for item in result["files"]))

    def test_scanner_empty_and_inaccessible_directories(self) -> None:
        self.assertTrue(self.scan()["is_empty"])
        with patch.object(Path, "iterdir", side_effect=PermissionError):
            result = scan_project(self.root)
        self.assertEqual(result["unreadable_paths"], ["."])

    def test_detects_all_supported_languages_and_multiple_languages(self) -> None:
        files = {
            "pyproject.toml": "",
            "pom.xml": "",
            "app.js": "",
            "app.ts": "",
            "main.c": "",
            "main.cpp": "",
            "go.mod": "",
            "main.go": "",
            "Cargo.toml": "",
            "main.rs": "",
        }
        for name, content in files.items():
            self.write(name, content)
        names = detect_languages(self.scan())["detected_names"]
        for language in ("Python", "Java", "JavaScript", "TypeScript", "C", "C++", "Go", "Rust"):
            self.assertIn(language, names)
        self.assertEqual(len(names), 8)

    def test_unsupported_project_is_inconclusive(self) -> None:
        self.write("notes.txt", "hello")
        self.assertEqual(detect_languages(self.scan())["languages"], [])

    def test_typescript_package_manifest_is_attributed_to_typescript(self) -> None:
        self.write("package.json", "{}")
        self.write("tsconfig.json", "{}")
        self.assertEqual(detect_languages(self.scan())["detected_names"], ["TypeScript"])

    def test_detects_python_and_javascript_frameworks_with_evidence(self) -> None:
        self.write("requirements.txt", "fastapi>=0.1\nDjango>=4\n")
        self.write("package.json", json.dumps({"dependencies": {"react": "^18", "next": "^14"}}))
        result = detect_frameworks(self.scan())
        names = {item["name"] for item in result["frameworks"]}
        self.assertEqual(names, {"FastAPI", "Django", "React", "Next.js"})
        self.assertTrue(all(item["evidence"] for item in result["frameworks"]))

    def test_detects_spring_boot_and_avoids_unrelated_framework_strings(self) -> None:
        self.write("pom.xml", """<project><parent><groupId>org.springframework.boot</groupId><artifactId>spring-boot-starter-parent</artifactId></parent></project>""")
        self.write("package.json", json.dumps({"scripts": {"build": "echo react"}}))
        names = {item["name"] for item in detect_frameworks(self.scan())["frameworks"]}
        self.assertEqual(names, {"Spring Boot"})

    def test_detect_tools_and_missing_executable(self) -> None:
        self.write("pom.xml")
        self.write("package.json", "{}")
        self.write("go.mod")
        self.write("Cargo.toml")
        scan = self.scan()
        langs = detect_languages(scan)
        with patch("localci.detection.tool_detector.shutil.which", return_value=None):
            tools = detect_tools(scan, langs)["tools"]
        names = {tool["name"] for tool in tools}
        self.assertTrue({"Maven", "npm", "Go toolchain", "Cargo"}.issubset(names))
        self.assertTrue(all(not tool["available"] for tool in tools))

    def test_detects_gradle_and_wrappers(self) -> None:
        self.write("build.gradle.kts")
        self.write("gradlew")
        scan = self.scan()
        with patch("localci.detection.tool_detector.shutil.which", return_value=None):
            tools = detect_tools(scan, detect_languages(scan))["tools"]
        by_name = {tool["name"]: tool for tool in tools}
        self.assertFalse(by_name["Gradle"]["available"])
        self.assertTrue(by_name["Gradle Wrapper"]["available"])

    def test_suggests_only_existing_node_scripts_using_detected_manager(self) -> None:
        self.write("package.json", json.dumps({"scripts": {"test": "vitest", "lint": "eslint ."}}))
        self.write("pnpm-lock.yaml")
        scan = self.scan()
        with patch("localci.detection.tool_detector.shutil.which", return_value="tool"):
            tools = detect_tools(scan, detect_languages(scan))
        suggestions = generate_suggestions(scan, detect_languages(scan), tools)
        self.assertEqual([item["name"] for item in suggestions], ["Unit Tests", "Lint"])
        self.assertTrue(all(item["command"][0] == "pnpm" for item in suggestions))

    def test_suggests_python_go_rust_maven_stages_as_argument_arrays(self) -> None:
        self.write("pyproject.toml")
        self.write("tests/test_app.py")
        self.write("go.mod")
        self.write("Cargo.toml")
        self.write("pom.xml")
        scan = self.scan()
        langs = detect_languages(scan)
        suggestions = generate_suggestions(scan, langs, {"tools": []})
        commands = [item["command"] for item in suggestions]
        self.assertIn(["python", "-m", "compileall", "."], commands)
        self.assertIn(["go", "test", "./..."], commands)
        self.assertIn(["cargo", "test"], commands)
        self.assertIn(["mvn", "package"], commands)
        self.assertTrue(all(isinstance(command, list) for command in commands))

    def test_cmake_suggests_build_but_no_unidentified_test_command(self) -> None:
        self.write("main.cpp")
        self.write("CMakeLists.txt", "project(sample LANGUAGES CXX)\nadd_executable(sample main.cpp)")
        scan = self.scan()
        langs = detect_languages(scan)
        suggestions = generate_suggestions(scan, langs, {"tools": []})
        self.assertTrue(any(item["name"].startswith("Build") for item in suggestions))
        self.assertFalse(any(item["name"].startswith("Unit Tests") for item in suggestions))

    def test_detect_cli_and_safe_apply_confirmation(self) -> None:
        self.write("package.json", json.dumps({"scripts": {"test": "node test.js"}}))
        config = {
            "version": "1.0", "project": "kept", "settings": {"stop_on_failure": True, "default_timeout": 20},
            "extra": {"keep": True}, "stages": [],
        }
        config_path = self.write(".localci.json", json.dumps(config))
        output = io.StringIO()
        with patch("pathlib.Path.cwd", return_value=self.root), patch("builtins.input", return_value="yes"):
            with redirect_stdout(output):
                self.assertEqual(main(["detect", "--apply"]), SUCCESS)
        saved = json.loads(config_path.read_text(encoding="utf-8"))
        self.assertEqual(saved["project"], "kept")
        self.assertEqual(saved["extra"], {"keep": True})
        self.assertEqual(len(saved["stages"]), 1)

    def test_decline_and_existing_stages_preserve_configuration(self) -> None:
        self.write("package.json", json.dumps({"scripts": {"test": "jest"}}))
        original = {"version": "1.0", "project": "p", "settings": {"stop_on_failure": True, "default_timeout": 20}, "stages": [{"name": "Own", "command": ["true"]}]}
        path = self.write(".localci.json", json.dumps(original))
        with patch("pathlib.Path.cwd", return_value=self.root), patch("builtins.input", return_value="no"):
            with redirect_stdout(io.StringIO()):
                main(["detect", "--apply"])
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), original)


if __name__ == "__main__":
    unittest.main()
