# LocalCI

LocalCI is an offline-first, cross-platform command-line tool for defining and
running repeatable project checks locally. Configure test, compile, lint, or
build commands as pipeline stages, run them in order, and inspect results and
history. LocalCI does not choose or run checks automatically unless you review
and apply its optional detection suggestions.

## At a glance

- Python 3.10+ and Python standard library only at runtime.
- Local execution; no database, cloud service, API, or network access.
- JSON configuration and JSON execution history stored in the project folder.
- Sequential subprocess execution with timeout and failure handling.
- Project scanning and recommendations for supported languages and tools.
- Persistent history, per-stage details, and aggregate metrics.

## System design

```text
User command
    |
    v
localci.main / cli.py  -- parse arguments and dispatch
    |
    +-- init / clean    -- create or remove .localci.json
    |
    +-- detect          -- scan -> detect evidence -> suggest stages
    |                                      |
    |                                      +-- optional confirmed config update
    |
    +-- run             -- load and validate .localci.json
    |                       -> runner executes stages in order
    |                       -> executor invokes each command (shell=False)
    |                       -> recorder builds a sanitized run record
    |                       -> storage atomically saves .localci_history.json
    |
    +-- history         -- read, filter, and display saved run records
    +-- metrics         -- calculate aggregates from saved run records
```

### Component responsibilities

| Area | Responsibility |
| --- | --- |
| `localci/cli.py`, `localci/main.py`, `localci/__main__.py` | Argument parsing, command dispatch, entry points, and top-level error handling. |
| `localci/commands/` | User-facing command workflows: initialization, detection, execution, history, metrics, status, and cleanup. |
| `localci/core/config_loader.py` | Loads and validates `.localci.json`. |
| `localci/core/runner.py` | Runs configured stages sequentially and builds the pipeline summary. |
| `localci/core/executor.py` | Starts a single command as a subprocess and handles exit, timeout, and launch errors. |
| `localci/detection/` | Scans project files and infers supported languages, frameworks, tools, and recommendations. |
| `localci/history/recorder.py` | Converts a pipeline summary into a timestamped, sanitized record. |
| `localci/history/storage.py` | Validates and atomically reads/writes local JSON history. |
| `tests/` | Standard-library `unittest` suite. |

## Install

From the LocalCI repository, install in editable mode:

```powershell
python -m pip install -e .
```

Alternatively, run from the source checkout:

```powershell
python -m localci --help
```

The package requires Python 3.10 or newer. Runtime dependencies are limited to
the standard library.

## Quick start

Run commands from the directory of the project you want LocalCI to operate on:

```powershell
Set-Location 'C:\path\to\your-project'
localci init
localci detect
```

`init` creates `.localci.json` with no stages. `detect` reports project
evidence and suggestions but does not execute them. To add suggestions to an
empty stages list, run `localci detect --apply`, review the prompt, then
inspect `.localci.json` before executing anything:

```powershell
localci detect --apply
# Review .localci.json and its commands
localci run
localci history
localci metrics
```

`detect --apply` refuses to replace a non-empty stages list. You can also edit
the configuration yourself and add the checks your project requires.

## Command reference

All commands use the current working directory as the project directory.

| Command | Description |
| --- | --- |
| `localci --help` | List commands and options. |
| `localci --version` | Print the installed version. |
| `localci init` | Create `.localci.json`; do not overwrite an existing file. |
| `localci detect` | Scan the project and report detection evidence and stage suggestions. |
| `localci detect --apply` | Offer to add suggestions to an empty stages list. |
| `localci run` | Validate and run the configured stages; save a history record. |
| `localci history` | List saved runs, newest first. |
| `localci history --limit 10` | List at most the latest 10 runs. |
| `localci history --status failed` | List failed runs. Supported statuses: `success`, `failed`, `partial`, `skipped`. |
| `localci history --run-id <RUN_ID>` | Show a run and its stage details. |
| `localci metrics` | Calculate metrics over all stored runs. |
| `localci metrics --last 10` | Calculate metrics over the latest 10 runs. |
| `localci status` | Show the legacy compatibility notice. |
| `localci clean` | Ask before deleting `.localci.json`. |
| `localci clean --yes` | Delete `.localci.json` without prompting. |

The `--limit` and `--last` values must be positive integers. A missing history
file is handled as an empty history; filtered empty results and unknown run IDs
are reported clearly.

## Pipeline configuration

`localci init` creates a `.localci.json` file. Add each check as a stage with a
human-readable name and a command argument array:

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
      "name": "Unit tests",
      "command": ["python", "-m", "unittest", "discover", "-s", "tests"]
    },
    {
      "name": "Compile",
      "command": ["python", "-m", "compileall", "."],
      "timeout": 120
    }
  ]
}
```

Configuration rules:

- `version` and `project` are non-empty strings.
- `settings.stop_on_failure` is a boolean.
- `settings.default_timeout` is a positive integer in seconds.
- `stages` is a list; an empty list is valid.
- Every stage has a non-empty `name` and a non-empty `command` list of
  non-empty strings.
- A stage may override the default timeout with a positive integer `timeout`.
- Unknown configuration fields are preserved.

Commands are invoked directly with `shell=False`. They are **not** interpreted
by a shell: `&&`, pipes, redirects, and shell variable expansion do not work
unless you explicitly invoke a shell yourself. Prefer separate stages for
separate commands. On Windows, some commands may need their executable form,
such as `npm.cmd`.

### Execution behavior

1. LocalCI loads and validates `.localci.json` before starting stages.
2. Stages run sequentially from the project directory.
3. Each stage's timeout overrides `settings.default_timeout`, when provided.
4. With `stop_on_failure: true`, later stages are recorded as skipped after
   the first failure. With `false`, execution continues.
5. LocalCI prints stage output and a pipeline summary.
6. After a completed pipeline, LocalCI attempts to save its history record.

Timeouts and command-start failures count as failed stages. A history write
warning does not replace the pipeline's exit code. An empty stages list is
valid and exits successfully; its run is recorded with zero stages.

## Project detection

`localci detect` scans without changing or executing project code. It can
recognize multiple languages in a monorepo. The scanner skips common generated
or dependency folders such as `.git`, `.venv`, `venv`, `node_modules`,
`__pycache__`, `build`, `dist`, and `target`; unreadable paths are reported.

### Supported evidence

| Category | Detection evidence |
| --- | --- |
| Python | `pyproject.toml`, `requirements.txt`, `setup.py`, `setup.cfg`, or `.py` files. |
| Java | Maven/Gradle files or `.java` files. |
| JavaScript | `package.json`, JavaScript lock files, or `.js`, `.jsx`, `.mjs`, `.cjs` files. |
| TypeScript | `tsconfig.json` or `.ts`, `.tsx`, `.mts`, `.cts` files; Node package files can contribute evidence. |
| C/C++ | `CMakeLists.txt`, `Makefile`, or supported C/C++ source files. |
| Go | `go.mod` or `.go` files. |
| Rust | `Cargo.toml` or `.rs` files. |

Framework detection covers Django, Flask, FastAPI, Spring Boot, React, Next.js,
and Express when project configuration or dependency evidence is present.
Build-tool checks cover pip, Poetry, uv, Maven and Gradle (including wrappers),
npm, pnpm, Yarn, CMake, Make, Go, and Cargo.

Suggestions are evidence-based starting points, not guarantees that a command
will work in a particular environment. Depending on detected project files,
LocalCI may suggest Python compilation/tests/linting, Java or JavaScript
scripts, C/C++ builds/tests, Go tests/builds, or Rust tests/builds. It does not
install dependencies or execute suggestions as part of detection.

## Execution history

Each completed `localci run` attempts to append a record to
`.localci_history.json` in the project directory. The file is local JSON with
this top-level shape:

```json
{
  "version": 1,
  "runs": [
    {
      "run_id": "b7b65f57-4fef-45de-9f2d-e0c9d27858c0",
      "timestamp": "2026-12-14T10:20:30+00:00",
      "project": "my-project",
      "project_path": "C:\\work\\my-project",
      "language": "Python",
      "status": "success",
      "duration_seconds": 12.45,
      "total_stages": 1,
      "successful_stages": 1,
      "failed_stages": 0,
      "skipped_stages": 0,
      "stages": [
        {
          "name": "Unit tests",
          "command": "python -m unittest discover -s tests",
          "status": "success",
          "start_time": "2026-12-14T10:20:18+00:00",
          "end_time": "2026-12-14T10:20:30+00:00",
          "duration_seconds": 12.0,
          "exit_code": 0,
          "error": null
        }
      ]
    }
  ]
}
```

### How the run ID is generated

The recorder calls Python's `uuid.uuid4()` once when it builds a new run
record. This creates a random version-4 UUID formatted as 36 characters with
hyphens, for example `b7b65f57-4fef-45de-9f2d-e0c9d27858c0`. It is not a
sequential number and does not encode the project name, time, or run order.
The history writer rejects duplicate IDs; if a generated ID already exists,
the recorder attempts a fresh UUID before saving. Copy the ID from
`localci history` to inspect its run with `--run-id`.

Run timestamps are timezone-aware UTC ISO-8601 strings. Durations are measured
with a monotonic timer. Language is the first language reported by the existing
project detector, or `null` when no language can be detected.

### Status definitions

Pipeline status is separate from stage status:

- `success`: no stage failed; every applicable stage passed.
- `failed`: at least one stage failed and none passed.
- `partial`: at least one stage passed and at least one stage failed.
- `skipped`: no stage passed or failed because all configured stages were
  skipped. An empty stages list exits with code `0`, records zero stages, and
  currently carries the `skipped` history status.

Individual stages are recorded as `success`, `failed`, or `skipped`.
Skipped stages are not included in failed-stage counts. A timeout is a failed
stage with its timeout message retained.

### Storage and secret handling

History is project-local; it is not synchronized or uploaded. Writes use a
temporary file in the project folder followed by an atomic replacement.
Existing history is loaded and appended to; malformed JSON or an invalid
schema is reported instead of silently resetting the file. If persistence
fails, LocalCI warns and preserves the pipeline result.

Common API-key, token, password, secret, and Bearer authorization patterns are
masked in recorded command strings and errors. Environment configurations and
environment variable values are not stored. Sanitization is pattern-based and
cannot recognize every secret format. Treat command arguments and history
files as potentially sensitive; avoid putting credentials directly in
commands, and inspect records before sharing them. Command output is displayed
by the executor and is not included in history records.

## Metrics

`localci metrics` calculates values from saved records, not estimates:

- Run counts are grouped by pipeline status.
- Success rate is successful runs divided by selected runs.
- Failure rate is failed runs divided by selected runs.
- Average duration is the arithmetic mean for selected runs.
- Fastest and slowest runs include their run IDs.
- Stage counts are summed separately from pipeline-status counts.

With no stored executions, counts and rates are zero and fastest/slowest runs
are shown as `N/A`.

## Exit codes

| Code | Meaning |
| --- | --- |
| `0` | Command succeeded; an empty pipeline is also a success. |
| `1` | General error or stage failure. |
| `2` | Invalid configuration or JSON. |
| `3` | Missing configuration or required executable. |
| `130` | Interrupted with Ctrl+C. |

## Development and tests

Run the standard-library test suite from the repository root:

```powershell
python -m unittest discover -s tests -v
```

Check the command surface:

```powershell
python -m localci --help
python -m localci history --help
python -m localci metrics --help
```

## Repository layout

```text
localci/
├── commands/       # CLI workflows
├── core/           # Configuration validation, pipeline runner, executor
├── detection/      # Project scanner and evidence-based detection
├── history/        # Record construction and JSON persistence
├── utils/          # Shared constants and CLI exceptions
├── cli.py          # Argument parsing and dispatch
├── main.py         # Console-script entry point
└── __main__.py     # python -m localci entry point
tests/              # unittest suite
```

## Scope and limitations

- Detection is based on files and declarations; it can miss unusual layouts
  and does not infer behavior by executing project code.
- Recommendations may require dependencies, tools, or project-specific
  adjustments that are not installed or configured.
- Stages run sequentially; parallel execution and dependency graphs are not
  implemented.
- History lives only in the project's `.localci_history.json`; moving or
  deleting that file removes LocalCI's stored run history.
- Credential masking is best-effort, not a substitute for keeping secrets out
  of command arguments and logs.
- LocalCI does not provide a web dashboard, remote storage, Git integration,
  cloud execution, automatic dependency installation, or AI features.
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
