"""Small shared helpers used across the package."""

from __future__ import annotations

import importlib
from collections.abc import Callable
from typing import Any, cast

from agent_evals.errors import EvalKitError


def import_callable(dotted_path: str) -> Callable[..., Any]:
    """Import a callable from a dotted path.

    Accepts ``package.module:function`` (preferred) or ``package.module.function``.

    Args:
        dotted_path: Import path of the callable.

    Returns:
        The imported callable.

    Raises:
        EvalKitError: If the path is malformed, the module cannot be imported,
            the attribute does not exist, or the attribute is not callable.
    """
    if not isinstance(dotted_path, str) or not dotted_path:
        raise EvalKitError(f"callable path must be a non-empty string, got {dotted_path!r}")
    if ":" in dotted_path:
        module_name, _, attr = dotted_path.partition(":")
    else:
        module_name, _, attr = dotted_path.rpartition(".")
    if not module_name or not attr:
        raise EvalKitError(
            f"invalid callable path {dotted_path!r}, expected 'package.module:function'"
        )
    try:
        module = importlib.import_module(module_name)
    except ImportError as exc:
        raise EvalKitError(f"cannot import module {module_name!r}: {exc}") from exc
    try:
        obj = getattr(module, attr)
    except AttributeError as exc:
        raise EvalKitError(f"module {module_name!r} has no attribute {attr!r}") from exc
    if not callable(obj):
        raise EvalKitError(f"{dotted_path!r} is not callable")
    return cast(Callable[..., Any], obj)