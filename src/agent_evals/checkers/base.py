"""Checker plumbing: results, context, registry and config helpers.

A checker is a plain function ``(CheckContext) -> CheckResult`` registered under
a name. Tasks reference checkers by name in their ``checks`` list; every other
key in the check JSON object becomes the checker config. Third parties can add
checkers with :func:`register_checker` without touching the core.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from agent_evals.agent import AgentResult
from agent_evals.errors import CheckerError
from agent_evals.task import CheckSpec, Task


@dataclass(frozen=True)
class CheckResult:
    """Structured outcome of one check.

    Attributes:
        checker: Registered checker name.
        passed: Whether the check passed.
        score: Score in ``[0, 1]`` (1.0 when passed, 0.0 when failed for the
            built-in binary checkers; partial scores are allowed).
        detail: Human-readable explanation, surfaced in reports.
    """

    checker: str
    passed: bool
    score: float
    detail: str


@dataclass(frozen=True)
class CheckContext:
    """Everything a checker can inspect.

    Attributes:
        task: The task being evaluated (input, fixtures, metadata).
        result: The agent result (output, tool calls, usage).
        config: Checker-specific configuration from the task JSON.
    """

    task: Task
    result: AgentResult
    config: dict[str, Any]


CheckerFn = Callable[[CheckContext], CheckResult]

_REGISTRY: dict[str, CheckerFn] = {}


def register_checker(name: str) -> Callable[[CheckerFn], CheckerFn]:
    """Decorator registering a checker function under ``name``.

    Raises:
        CheckerError: If the name is already registered (no silent overrides).
    """

    def decorator(fn: CheckerFn) -> CheckerFn:
        if name in _REGISTRY:
            raise CheckerError(f"checker {name!r} is already registered")
        _REGISTRY[name] = fn
        return fn

    return decorator


def get_checker(name: str) -> CheckerFn:
    """Look up a registered checker.

    Raises:
        CheckerError: If the name is unknown (message lists available names).
    """
    try:
        return _REGISTRY[name]
    except KeyError:
        available = ", ".join(sorted(_REGISTRY))
        raise CheckerError(f"unknown checker {name!r} (available: {available})") from None


def available_checkers() -> list[str]:
    """Return the sorted list of registered checker names."""
    return sorted(_REGISTRY)


def run_check(spec: CheckSpec, task: Task, result: AgentResult) -> CheckResult:
    """Execute one check spec against a task and agent result."""
    fn = get_checker(spec.type)
    context = CheckContext(task=task, result=result, config=dict(spec.config))
    return fn(context)


def require_str(config: dict[str, Any], key: str, checker: str) -> str:
    """Read a required non-empty string config value or raise CheckerError."""
    value = config.get(key)
    if not isinstance(value, str) or not value:
        raise CheckerError(f"{checker}: {key!r} must be a non-empty string")
    return value


def str_list(value: Any, key: str, checker: str) -> list[str]:
    """Coerce a config value that may be a string or a list of strings."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, list) and value and all(isinstance(item, str) for item in value):
        return list(value)
    raise CheckerError(f"{checker}: {key!r} must be a string or a non-empty list of strings")


def require_str_list(config: dict[str, Any], key: str, checker: str) -> list[str]:
    """Read a required string-or-list config value."""
    if key not in config:
        raise CheckerError(f"{checker}: missing required config {key!r}")
    return str_list(config[key], key, checker)


def optional_str_list(config: dict[str, Any], key: str, checker: str) -> list[str]:
    """Read an optional string-or-list config value (default empty list)."""
    if key not in config:
        return []
    return str_list(config[key], key, checker)


def optional_bool(config: dict[str, Any], key: str, default: bool, checker: str) -> bool:
    """Read an optional boolean config value."""
    value = config.get(key, default)
    if not isinstance(value, bool):
        raise CheckerError(f"{checker}: {key!r} must be a boolean")
    return value


def require_number(config: dict[str, Any], key: str, checker: str) -> float:
    """Read a required numeric config value (bools are rejected)."""
    value = config.get(key)
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise CheckerError(f"{checker}: {key!r} must be a number")
    return float(value)


def optional_number(config: dict[str, Any], key: str, default: float, checker: str) -> float:
    """Read an optional numeric config value."""
    if key not in config:
        return default
    return require_number(config, key, checker)