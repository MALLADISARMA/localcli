"""Implementation of the run command."""

from pathlib import Path
import time

from localci.core.config_loader import load_config
from localci.core.runner import run_pipeline
from localci.history.recorder import record_execution
from localci.utils.constants import CONFIG_FILENAME
from localci.utils.exceptions import LocalCIError


def run_command() -> int:
    """Load configuration and execute all configured pipeline stages."""
    working_directory = Path.cwd()
    config_path = working_directory / CONFIG_FILENAME
    configuration = load_config(config_path)
    interrupted = False
    start = time.perf_counter()
    summary = run_pipeline(configuration, working_directory=working_directory)
    summary["duration_seconds"] = time.perf_counter() - start
    try:
        record_execution(configuration, summary, working_directory)
    except KeyboardInterrupt:
        interrupted = True
    except LocalCIError as error:
        print(f"Warning: could not save execution history: {error}")
    if interrupted:
        raise KeyboardInterrupt
    return summary["exit_code"]
