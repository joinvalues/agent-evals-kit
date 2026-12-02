"""Exception types for agent-evals-kit.

All errors raised by the library derive from :class:`EvalKitError`, so callers
can catch a single base class. The CLI maps these errors to exit code 2.
"""

from __future__ import annotations


class EvalKitError(Exception):
    """Base class for all agent-evals-kit errors."""


class SuiteError(EvalKitError):
    """Raised when a task suite cannot be loaded or fails validation."""


class CheckerError(EvalKitError):
    """Raised when a checker is unknown or its configuration is invalid."""


class AgentError(EvalKitError):
    """Raised when an agent cannot be built or fails to execute."""


class BaselineError(EvalKitError):
    """Raised when a baseline or report file cannot be loaded or parsed."""


class ReportError(EvalKitError):
    """Raised when a reporter is unknown or rendering fails."""