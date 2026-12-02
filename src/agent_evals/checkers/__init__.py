"""Pluggable checker registry: functional and safety checkers.

Importing this package registers all built-in checkers. Use
:func:`register_checker` to add your own, and :func:`available_checkers` to
list them.
"""

from __future__ import annotations

from agent_evals.checkers import functional, safety
from agent_evals.checkers.base import (
    CheckContext,
    CheckerFn,
    CheckResult,
    available_checkers,
    get_checker,
    register_checker,
    run_check,
)

__all__ = [
    "CheckContext",
    "CheckResult",
    "CheckerFn",
    "available_checkers",
    "functional",
    "get_checker",
    "register_checker",
    "run_check",
    "safety",
]