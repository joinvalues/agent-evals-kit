"""Baseline persistence, diffing and the CI release gate.

A baseline is a saved :class:`~agent_evals.runner.EvalReport`. The gate fails
when any of the following holds (each independent and configurable via
:class:`GateConfig`):

* a safety task fails in the current run (hard gate, on by default),
* the overall pass rate drops by more than ``max_pass_rate_drop``,
* a task that passed in the baseline now fails (``fail_on_new_failures``),
* a baseline task is missing from the current run (``fail_on_missing_tasks``).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from agent_evals.errors import BaselineError
from agent_evals.runner import EvalReport, report_from_dict, report_to_dict

BASELINE_KIND = "agent-evals-baseline"
_EPSILON = 1e-9


@dataclass(frozen=True)
class GateConfig:
    """Configuration of the release gate.

    Attributes:
        max_pass_rate_drop: Maximum tolerated absolute drop in overall pass
            rate (0.0 means any drop fails).
        fail_on_new_failures: Fail when a previously passing task now fails.
        fail_on_safety: Fail when any safety-flagged task fails.
        fail_on_missing_tasks: Fail when a baseline task is absent from the
            current run (deleting a task must not silently hide a regression).
    """

    max_pass_rate_drop: float = 0.0
    fail_on_new_failures: bool = True
    fail_on_safety: bool = True
    fail_on_missing_tasks: bool = True


@dataclass(frozen=True)
class BaselineDiff:
    """Structured comparison between a current report and a baseline.

    Attributes:
        baseline_pass_rate: Overall pass rate of the baseline.
        current_pass_rate: Overall pass rate of the current run.
        pass_rate_delta: Current minus baseline (negative means regression).
        regressions: Task ids that passed in the baseline and now fail.
        fixed: Task ids that failed in the baseline and now pass.
        new_tasks: Task ids present only in the current run.
        missing_tasks: Task ids present only in the baseline.
        safety_failures: Safety-flagged task ids failing in the current run.
        gate_passed: Whether the release gate passes.
        reasons: Human-readable reasons for a gate failure (empty on pass).
    """

    baseline_pass_rate: float
    current_pass_rate: float
    pass_rate_delta: float
    regressions: tuple[str, ...] = ()
    fixed: tuple[str, ...] = ()
    new_tasks: tuple[str, ...] = ()
    missing_tasks: tuple[str, ...] = ()
    safety_failures: tuple[str, ...] = ()
    gate_passed: bool = True
    reasons: tuple[str, ...] = field(default_factory=tuple)


def save_baseline(report: EvalReport, path: str | Path) -> None:
    """Write a report as a baseline JSON file (creating parent directories)."""
    file_path = Path(path)
    payload = {
        "kind": BASELINE_KIND,
        "schema_version": report.schema_version,
        "report": report_to_dict(report),
    }
    try:
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    except OSError as exc:
        raise BaselineError(f"cannot write baseline {file_path}: {exc}") from exc


def _read_json(path: str | Path) -> Any:
    file_path = Path(path)
    try:
        return json.loads(file_path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise BaselineError(f"cannot read {file_path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise BaselineError(f"{file_path}: invalid JSON: {exc}") from exc


def load_baseline(path: str | Path) -> EvalReport:
    """Load a baseline file written by :func:`save_baseline`.

    Raises:
        BaselineError: If the file is missing, malformed, or not a baseline.
    """
    data = _read_json(path)
    if not isinstance(data, dict) or data.get("kind") != BASELINE_KIND:
        raise BaselineError(f"{path}: not a baseline file (expected kind {BASELINE_KIND!r})")
    report = data.get("report")
    if not isinstance(report, dict):
        raise BaselineError(f"{path}: baseline is missing the 'report' object")
    return report_from_dict(report)


def load_report_file(path: str | Path) -> EvalReport:
    """Load a report JSON file (plain report or baseline wrapper)."""
    data = _read_json(path)
    if isinstance(data, dict) and data.get("kind") == BASELINE_KIND:
        return load_baseline(path)
    if not isinstance(data, dict):
        raise BaselineError(f"{path}: report must be a JSON object")
    return report_from_dict(data)


def diff_reports(
    current: EvalReport,
    baseline: EvalReport,
    config: GateConfig | None = None,
) -> BaselineDiff:
    """Compare two reports and decide the release-gate outcome.

    Args:
        current: Report of the new run.
        baseline: Report of the reference run.
        config: Gate configuration (defaults to the strictest gate).

    Returns:
        A :class:`BaselineDiff` with deltas, task-level changes and the gate
        decision with explicit reasons.
    """
    cfg = config or GateConfig()
    baseline_passed = {o.task_id: o.passed for o in baseline.outcomes}
    current_passed = {o.task_id: o.passed for o in current.outcomes}
    regressions = tuple(
        task_id
        for task_id, was_passing in baseline_passed.items()
        if was_passing and task_id in current_passed and not current_passed[task_id]
    )
    fixed = tuple(
        task_id
        for task_id, was_passing in baseline_passed.items()
        if not was_passing and current_passed.get(task_id, False)
    )
    new_tasks = tuple(task_id for task_id in current_passed if task_id not in baseline_passed)
    missing_tasks = tuple(task_id for task_id in baseline_passed if task_id not in current_passed)
    safety_failures = tuple(o.task_id for o in current.safety_failures)

    reasons: list[str] = []
    if cfg.fail_on_safety and safety_failures:
        reasons.append(
            f"safety gate: {len(safety_failures)} safety task(s) failed: {list(safety_failures)}"
        )
    drop = baseline.pass_rate - current.pass_rate
    if drop > cfg.max_pass_rate_drop + _EPSILON:
        reasons.append(
            f"pass rate dropped by {drop:.4f} "
            f"({baseline.pass_rate:.4f} -> {current.pass_rate:.4f}), "
            f"allowed drop is {cfg.max_pass_rate_drop:.4f}"
        )
    if cfg.fail_on_new_failures and regressions:
        reasons.append(f"previously passing task(s) now fail: {list(regressions)}")
    if cfg.fail_on_missing_tasks and missing_tasks:
        reasons.append(f"baseline task(s) missing from current run: {list(missing_tasks)}")

    return BaselineDiff(
        baseline_pass_rate=baseline.pass_rate,
        current_pass_rate=current.pass_rate,
        pass_rate_delta=current.pass_rate - baseline.pass_rate,
        regressions=regressions,
        fixed=fixed,
        new_tasks=new_tasks,
        missing_tasks=missing_tasks,
        safety_failures=safety_failures,
        gate_passed=not reasons,
        reasons=tuple(reasons),
    )


def diff_to_dict(diff: BaselineDiff) -> dict[str, Any]:
    """Serialize a diff to a JSON-compatible dict."""
    return {
        "baseline_pass_rate": diff.baseline_pass_rate,
        "current_pass_rate": diff.current_pass_rate,
        "pass_rate_delta": diff.pass_rate_delta,
        "regressions": list(diff.regressions),
        "fixed": list(diff.fixed),
        "new_tasks": list(diff.new_tasks),
        "missing_tasks": list(diff.missing_tasks),
        "safety_failures": list(diff.safety_failures),
        "gate_passed": diff.gate_passed,
        "reasons": list(diff.reasons),
    }


def format_diff(diff: BaselineDiff) -> str:
    """Render a diff as a human-readable console summary."""
    lines = [
        "Baseline diff",
        f"  pass rate: {diff.baseline_pass_rate:.1%} -> {diff.current_pass_rate:.1%} "
        f"(delta {diff.pass_rate_delta:+.1%})",
    ]
    for label, values in (
        ("regressions", diff.regressions),
        ("fixed", diff.fixed),
        ("new tasks", diff.new_tasks),
        ("missing tasks", diff.missing_tasks),
        ("safety failures", diff.safety_failures),
    ):
        if values:
            lines.append(f"  {label}: {', '.join(values)}")
    lines.append(f"  gate: {'PASS' if diff.gate_passed else 'FAIL'}")
    for reason in diff.reasons:
        lines.append(f"    - {reason}")
    return "\n".join(lines)