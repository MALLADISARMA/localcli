"""Automatic project detection and pipeline suggestion components for LocalCI."""

from localci.detection.framework_detector import detect_frameworks
from localci.detection.language_detector import detect_languages
from localci.detection.scanner import scan_project
from localci.detection.suggestion_engine import generate_suggestions
from localci.detection.tool_detector import detect_tools

__all__ = [
    "detect_frameworks",
    "detect_languages",
    "detect_tools",
    "generate_suggestions",
    "scan_project",
]
