"""Allow LocalCI to run as a Python module."""

from localci.main import main


if __name__ == "__main__":
    raise SystemExit(main())
