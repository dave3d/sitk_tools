#!/usr/bin/env python3
# pylint: disable=wrong-import-position
"""Run the SimpleITK registration smoke test from the repository root."""

from pathlib import Path
import sys

_SRC = Path(__file__).resolve().parent / "src"
if _SRC.exists():
    sys.path.insert(0, str(_SRC))

from sitk_tools.registration_test import main


if __name__ == "__main__":
    raise SystemExit(main())
