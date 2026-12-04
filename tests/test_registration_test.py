"""Integration tests for the registration smoke test."""

import ast
import os
from pathlib import Path
import subprocess
import sys

import pytest


@pytest.mark.parametrize(
    "command",
    [
        ["registration_test.py"],
        ["-m", "sitk_tools.registration_test"],
    ],
)
def test_registration_smoke_test(command):
    """Run both smoke-test entry points and check their estimated translation."""
    root = Path(__file__).resolve().parent.parent
    result = subprocess.run(
        [sys.executable, *command],
        cwd=root,
        env={**os.environ, "PYTHONPATH": str(root / "src")},
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    estimated_line = next(
        line for line in result.stdout.splitlines()
        if line.startswith("Estimated fixed-to-moving translation: ")
    )
    translation = ast.literal_eval(estimated_line.split(": ", 1)[1])
    assert translation == pytest.approx((5.0, -3.0), abs=0.5)
    assert "Registration passed." in result.stdout
