"""Pytest configuration: make helpers importable and expose example paths."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from helpers import EXAMPLES_DIR  # noqa: E402


@pytest.fixture(scope="session")
def examples_dir() -> Path:
    return EXAMPLES_DIR