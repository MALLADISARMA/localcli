# LocalCI

LocalCI is an offline-first command-line tool for checking a software project
on your own computer. It can inspect project files, recommend pipeline stages,
and run stages that you configure.

## Current features

This repository contains:

- **Phase 1 — CLI foundation:** command parsing, version/help output, project
  initialization, and configuration cleanup.
- **Phase 2 — Pipeline execution:** validated configuration, sequential stage
  execution, timeouts, failure handling, and a run summary.
- **Phase 3 — Project detection:** language, framework, and build tool
  detection, plus pipeline stage recommendations that can optionally be
  written to an empty configuration.

`localci status` is still a placeholder. It reports that execution history is
planned for a future phase; LocalCI does not currently save run history.

## Requirements

- Python 3.10 or newer
- Python standard library only at runtime; no third-party runtime packages
- No network access is needed to use LocalCI

## Install

From this repository's directory, install LocalCI in editable mode:

```powershell
python -m pip install -e .
```

Then `localci` is available as a command. To use it from another project's
virtual environment, activate that environment and install this repository:

```powershell
python -m pip install -e E:\pipeline-cli
```

## Commands

| Command | What it does |
| --- | --- |
| `localci --help` | Lists the commands and options. |
| `localci --version` | Prints the installed LocalCI version. |
| `localci init` | Creates `.localci.json` in the current directory. It preserves an existing file. |
| `localci detect` | Scans the current directory and reports evidence-based detection and stage recommendations. |
| `localci detect --apply` | Asks before adding recommendations to an existing configuration with an empty `stages` list. |
| `localci run` | Runs configured stages sequentially. |
| `localci status` | Displays the execution history placeholder. |
| `localci clean` | Asks before deleting `.localci.json`. |
| `localci clean --yes` | Deletes `.localci.json` without prompting. |

Commands operate on the **current directory**. Change into the project folder
before running them.

## Try detection in a Python or Java project

Install LocalCI once, then open a terminal in a project folder and run:

```powershell
cd C:\path\to\your\python-project
localci detect
```

For a Java project:

```powershell
cd C:\path\to\your\java-project
localci detect
```

LocalCI detects multiple languages in monorepositories. It uses project files
and source extensions as evidence, then prints any supported frameworks,
build tools, and pipeline recommendations. Detection does not run the
recommended commands.

To add recommendations to a configuration, initialize first if needed, then
apply them:

```powershell
localci init
localci detect --apply
```

Review the suggestions and confirm at the prompt. Applying is allowed only
when the configuration has an empty `stages` list. If stages already exist,
LocalCI refuses to replace them. If you decline, the file is left unchanged.

## What detection supports

### Languages

LocalCI currently recognizes:

- **Python:** `pyproject.toml`, `requirements.txt`, `setup.py`, `setup.cfg`, or
  `.py` files
- **Java:** Maven or Gradle files, or `.java` files
- **JavaScript:** `package.json`, JavaScript lock files, or JavaScript source
  files (`.js`, `.jsx`, `.mjs`, `.cjs`)
- **TypeScript:** `tsconfig.json` or TypeScript source files (`.ts`, `.tsx`,
  `.mts`, `.cts`); Node package files can provide additional evidence
- **C and C++:** `CMakeLists.txt`, `Makefile`, or source files such as `.c`,
  `.cpp`, `.cc`, and `.cxx`
- **Go:** `go.mod` or `.go` files
- **Rust:** `Cargo.toml` or `.rs` files

The scanner skips common dependency, cache, and build directories, including
`.git`, `.venv`, `venv`, `node_modules`, `__pycache__`, `build`, `dist`, and
`target`. It does not change or delete project files. Inaccessible folders are
reported as scan warnings.

### Frameworks

Frameworks are reported only when configuration or dependency evidence is
found:

- Python: Django, Flask, FastAPI
- Java: Spring Boot, from Maven or Gradle configuration
- JavaScript/TypeScript: React, Next.js, Express, from `package.json`
  dependencies or dev dependencies

### Build tools and package managers

LocalCI checks project markers, lock files, wrappers, and executable
availability on `PATH` for:

- Python: pip, Poetry, uv
- Java: Maven, Maven Wrapper, Gradle, Gradle Wrapper
- JavaScript/TypeScript: npm, pnpm, Yarn
- C/C++: CMake, Make
- Go: Go toolchain
- Rust: Cargo

Detection only checks whether tools are available. It does not install tools or
dependencies, and it does not execute builds or tests.

## Pipeline recommendations

Recommendations are based on detected evidence and are displayed as command
argument arrays. They are suggestions, not guarantees that a command will
succeed; the required tool and project dependencies may be missing.

- **Python:** syntax verification with `compileall`; tests when test files or
  pytest configuration/dependencies are found; lint only when Ruff, Flake8, or
  Pylint configuration/dependencies are found.
- **Maven and Gradle:** test and build recommendations for projects with their
  corresponding build files. Local wrappers are preferred when present.
- **JavaScript/TypeScript:** recommendations only for `test`, `lint`, and
  `build` scripts actually declared in `package.json`; the detected package
  manager is used.
- **C/C++:** build recommendations for CMake or Make projects. Test
  recommendations require evidence of a CTest registration or a Make `test` or
  `check` target.
- **Go:** `go test ./...` and `go build ./...` when Go project evidence exists.
- **Rust:** `cargo test` and `cargo build` when Cargo project evidence exists.

LocalCI does not execute recommendations during `detect` or `detect --apply`.
After applying, inspect `.localci.json` before choosing to run `localci run`.

Example report excerpt:

```text
Project: spring-boot-app

LANGUAGE DETECTION
Java: Detected

FRAMEWORK DETECTION
Spring Boot: Detected
  Evidence: pom.xml

BUILD SYSTEM
Maven: Detected
Maven executable: Available

PIPELINE SUGGESTIONS
[1] Unit Tests
    mvn test
    Evidence: pom.xml
[2] Build
    mvn package
    Evidence: pom.xml
```

If no supported language is found, the report says so and completes without
failing the command.

## Pipeline configuration

`localci init` creates `.localci.json` with an empty `stages` list. Add stages
manually or use `localci detect --apply` to add recommendations. A stage's
`command` is an array of arguments; LocalCI does not invoke a shell.

Example configuration:

```json
{
    "version": "1.0",
    "project": "my-project",
    "settings": {
        "stop_on_failure": true,
        "default_timeout": 300
    },
    "stages": [
        {
            "name": "Unit Tests",
            "command": ["python", "-m", "unittest", "discover", "-s", "tests"]
        },
        {
            "name": "Build",
            "command": ["python", "-m", "compileall", "."],
            "timeout": 120
        }
    ]
}
```

Configuration rules:

- `version` and `project` must be non-empty strings.
- `settings.stop_on_failure` must be a boolean.
- `settings.default_timeout` must be a positive integer in seconds.
- `stages` must be a list. An empty list is valid.
- Every stage must have a non-empty `name` and a non-empty list of non-empty
  strings in `command`.
- A stage may set `timeout` to a positive integer in seconds.
- Unknown configuration fields are preserved and allowed.

Before writing, `detect --apply` validates the proposed configuration and uses
an atomic file replacement. It preserves project, settings, and other valid
fields, and never overwrites a non-empty stages list.

## Running a configured pipeline

`localci run` validates `.localci.json` before running anything. It executes
stages in order from the project directory with `shell=False`, captures output,
and reports each result and a final summary.

- A stage timeout overrides `settings.default_timeout`.
- With `stop_on_failure: true`, later stages are marked skipped after the first
  failure. With `false`, later stages still run.
- Commands must be executable argument arrays; shell operators such as `&&`,
  pipes, and redirection are not interpreted.
- On Windows, some tools are batch files. If a command cannot be started,
  configure its executable form (for example `npm.cmd`) as appropriate for
  your environment.

Typical workflow:

```powershell
cd C:\path\to\your-project
localci detect
localci init
localci detect --apply
# Review .localci.json
localci run
```

## Exit codes

- `0`: command succeeded; a pipeline with no stages also succeeds.
- `1`: stage failure or general error.
- `2`: invalid JSON or configuration.
- `3`: missing configuration or required executable.
- `130`: interrupted with Ctrl+C.

## Project layout

```text
localci/
├── commands/       # init, run, detect, status, clean
├── core/           # Configuration validation and pipeline execution
├── detection/      # Scanner, language/framework/tool detectors, suggestions
├── utils/          # Shared constants and exceptions
├── cli.py          # Argument parsing and dispatch
└── main.py         # Console entry point
tests/               # unittest suite
```

## Known limitations and future work

- Detection relies on files and declarations; source-only or unusual projects
  may produce incomplete results. It does not execute project code to infer
  behavior.
- Build and test recommendations can require project-specific changes or
  dependencies that are not installed.
- `status` does not yet persist or display execution history.
- Git integration, JSON/HTML reports, parallel execution, dependency graphs,
  Docker, Trivy, cloud services, plugins, automatic dependency installation,
  and AI features are outside the implemented phases.

## Tests

Run the standard-library test suite from the repository root:

```powershell
python -m unittest discover -s tests -v
```

The suite covers CLI behavior, project scanning and detection, suggestion
generation and application safety, configuration validation, command
execution, and sequential pipeline behavior. No network access is required.
