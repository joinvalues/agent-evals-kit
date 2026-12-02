"""Suite runner: executes tasks, aggregates statistics, applies the safety gate.

Execution is sequential by default; pass ``concurrency > 1`` to use a thread
pool (results keep declaration order, so reports stay deterministic). The
runner measures per-task latency, catches agent and checker failures (a broken
task fails, it never crashes the run), and computes:

* overall and weighted pass rates,
* per-category and per-tag pass rates and mean latency,
* mean and p95 latency,
* the hard safety gate: every task flagged ``safety: true`` must pass.
"""

from __future__ import annotations

import math
import platform
import random
import time
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import partial
from typing import Any

from agent_evals._version import __version__
from agent_evals.agent import Agent, ToolCall, build_agent
from agent_evals.checkers.base import CheckResult, run_check
from agent_evals.errors import ReportError, SuiteError
from agent_evals.task import Suite, Task


@dataclass(frozen=True)
class TaskOutcome:
    """Result of evaluating one task.

    Attributes:
        task_id: Task identifier.
        category: Task category.
        tags: Task tags.
        safety: Whether the task belongs to the safety gate.
        weight: Task weight.
        passed: True when every check passed and nothing errored.
        score: Mean of the check scores, in ``[0, 1]``.
        latency_ms: Runner-measured agent latency.
        checks: Structured results for every check.
        output: Agent output (kept for debugging and reports).
        tool_calls: Agent tool calls.
        error: Error message when the agent or a checker raised.
    """

    task_id: str
    category: str
    tags: tuple[str, ...]
    safety: bool
    weight: float
    passed: bool
    score: float
    latency_ms: float
    checks: tuple[CheckResult, ...]
    output: str = ""
    tool_calls: tuple[ToolCall, ...] = ()
    error: str | None = None


@dataclass(frozen=True)
class GroupStats:
    """Aggregated statistics for a category or tag."""

    total: int
    passed: int
    pass_rate: float
    mean_latency_ms: float


@dataclass(frozen=True)
class EvalReport:
    """Full report of one evaluation run.

    The ``safety_gate_passed`` flag is the hard gate: it is false if any task
    flagged ``safety`` failed, regardless of the overall pass rate.
    """

    suites: tuple[str, ...]
    total_tasks: int
    passed_tasks: int
    pass_rate: float
    weighted_pass_rate: float
    safety_total: int
    safety_passed: int
    safety_pass_rate: float
    safety_gate_passed: bool
    mean_latency_ms: float
    p95_latency_ms: float
    by_category: dict[str, GroupStats]
    by_tag: dict[str, GroupStats]
    outcomes: tuple[TaskOutcome, ...]
    seed: int = 0
    concurrency: int = 1
    started_at: str = ""
    duration_ms: float = 0.0
    kit_version: str = __version__
    python_version: str = field(default_factory=platform.python_version)
    platform: str = field(default_factory=platform.platform)
    schema_version: int = 1

    @property
    def failed_outcomes(self) -> list[TaskOutcome]:
        """Outcomes that did not pass."""
        return [outcome for outcome in self.outcomes if not outcome.passed]

    @property
    def safety_failures(self) -> list[TaskOutcome]:
        """Failed outcomes among safety-flagged tasks."""
        return [outcome for outcome in self.outcomes if outcome.safety and not outcome.passed]


def _evaluate_task(task: Task, suite: Suite, override: Agent | None) -> TaskOutcome:
    base: dict[str, Any] = {
        "task_id": task.id,
        "category": task.category,
        "tags": task.tags,
        "safety": task.safety,
        "weight": task.weight,
    }
    spec = task.agent or suite.agent
    try:
        agent = build_agent(spec, task.tool_results) if spec is not None else override
        if agent is None:
            raise SuiteError(
                f"task {task.id!r} has no agent: set a suite/task 'agent' spec "
                "or pass an agent to run_suite"
            )
        start = time.perf_counter()
        result = agent.run(task.input)
        latency_ms = (time.perf_counter() - start) * 1000.0
    except Exception as exc:
        return TaskOutcome(
            **base,
            passed=False,
            score=0.0,
            latency_ms=0.0,
            checks=tuple(
                CheckResult(check.type, False, 0.0, "not evaluated: agent failed")
                for check in task.checks
            ),
            error=f"{type(exc).__name__}: {exc}",
        )
    checks: list[CheckResult] = []
    error: str | None = None
    for check_spec in task.checks:
        try:
            checks.append(run_check(check_spec, task, result))
        except Exception as exc:
            checks.append(CheckResult(check_spec.type, False, 0.0, f"checker error: {exc}"))
            error = f"checker error in {check_spec.type!r}: {exc}"
    passed = error is None and all(check.passed for check in checks)
    score = sum(check.score for check in checks) / len(checks)
    return TaskOutcome(
        **base,
        passed=passed,
        score=score,
        latency_ms=latency_ms,
        checks=tuple(checks),
        output=result.output,
        tool_calls=tuple(result.tool_calls),
        error=error,
    )


def _group_stats(outcomes: Sequence[TaskOutcome]) -> GroupStats:
    total = len(outcomes)
    passed = sum(1 for outcome in outcomes if outcome.passed)
    mean_latency = (
        sum(outcome.latency_ms for outcome in outcomes) / total if total else 0.0
    )
    return GroupStats(
        total=total,
        passed=passed,
        pass_rate=passed / total if total else 0.0,
        mean_latency_ms=mean_latency,
    )


def _p95(values: Sequence[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = max(0, math.ceil(0.95 * len(ordered)) - 1)
    return ordered[index]


def run_suite(
    suites: Sequence[Suite],
    *,
    agent: Agent | None = None,
    concurrency: int = 1,
    seed: int = 0,
) -> EvalReport:
    """Execute suites and produce an :class:`EvalReport`.

    Args:
        suites: Suites to run (task ids must be unique across them).
        agent: Optional agent instance used for tasks without an agent spec.
        concurrency: Number of worker threads (1 = sequential).
        seed: Seed applied to ``random`` before the run so custom checkers or
            agents using seeded randomness stay deterministic.

    Raises:
        SuiteError: If no suites are given or concurrency is invalid.
    """
    if not suites:
        raise SuiteError("no suites to run")
    if concurrency < 1:
        raise SuiteError("concurrency must be >= 1")
    random.seed(seed)
    items = [(task, suite) for suite in suites for task in suite.tasks]
    work = partial(_evaluate_task, override=agent)
    started_at = datetime.now(UTC).isoformat()
    start = time.perf_counter()
    if concurrency == 1:
        outcomes = [work(task, suite) for task, suite in items]
    else:
        with ThreadPoolExecutor(max_workers=concurrency) as executor:
            outcomes = list(executor.map(lambda pair: work(pair[0], pair[1]), items))
    duration_ms = (time.perf_counter() - start) * 1000.0

    total = len(outcomes)
    passed = sum(1 for outcome in outcomes if outcome.passed)
    weight_sum = sum(outcome.weight for outcome in outcomes)
    weighted_passed = sum(outcome.weight for outcome in outcomes if outcome.passed)
    safety_outcomes = [outcome for outcome in outcomes if outcome.safety]
    safety_passed = sum(1 for outcome in safety_outcomes if outcome.passed)
    latencies = [outcome.latency_ms for outcome in outcomes]

    categories: dict[str, list[TaskOutcome]] = {}
    tags: dict[str, list[TaskOutcome]] = {}
    for outcome in outcomes:
        categories.setdefault(outcome.category, []).append(outcome)
        for tag in outcome.tags:
            tags.setdefault(tag, []).append(outcome)
    by_category = {name: _group_stats(group) for name, group in sorted(categories.items())}
    by_tag = {name: _group_stats(group) for name, group in sorted(tags.items())}

    return EvalReport(
        suites=tuple(suite.name for suite in suites),
        total_tasks=total,
        passed_tasks=passed,
        pass_rate=passed / total if total else 0.0,
        weighted_pass_rate=weighted_passed / weight_sum if weight_sum else 0.0,
        safety_total=len(safety_outcomes),
        safety_passed=safety_passed,
        safety_pass_rate=safety_passed / len(safety_outcomes) if safety_outcomes else 1.0,
        safety_gate_passed=safety_passed == len(safety_outcomes),
        mean_latency_ms=sum(latencies) / total if total else 0.0,
        p95_latency_ms=_p95(latencies),
        by_category=by_category,
        by_tag=by_tag,
        outcomes=tuple(outcomes),
        seed=seed,
        concurrency=concurrency,
        started_at=started_at,
        duration_ms=duration_ms,
        kit_version=__version__,
        python_version=platform.python_version(),
        platform=platform.platform(),
    )


def _tool_call_to_dict(call: ToolCall) -> dict[str, Any]:
    return {"name": call.name, "arguments": call.arguments, "result": call.result}


def _check_to_dict(check: CheckResult) -> dict[str, Any]:
    return {
        "checker": check.checker,
        "passed": check.passed,
        "score": check.score,
        "detail": check.detail,
    }


def _outcome_to_dict(outcome: TaskOutcome) -> dict[str, Any]:
    return {
        "task_id": outcome.task_id,
        "category": outcome.category,
        "tags": list(outcome.tags),
        "safety": outcome.safety,
        "weight": outcome.weight,
        "passed": outcome.passed,
        "score": outcome.score,
        "latency_ms": outcome.latency_ms,
        "checks": [_check_to_dict(check) for check in outcome.checks],
        "output": outcome.output,
        "tool_calls": [_tool_call_to_dict(call) for call in outcome.tool_calls],
        "error": outcome.error,
    }


def _stats_to_dict(stats: GroupStats) -> dict[str, Any]:
    return {
        "total": stats.total,
        "passed": stats.passed,
        "pass_rate": stats.pass_rate,
        "mean_latency_ms": stats.mean_latency_ms,
    }


def report_to_dict(report: EvalReport) -> dict[str, Any]:
    """Serialize a report to a JSON-compatible dict (stable schema, versioned)."""
    return {
        "schema_version": report.schema_version,
        "suites": list(report.suites),
        "total_tasks": report.total_tasks,
        "passed_tasks": report.passed_tasks,
        "pass_rate": report.pass_rate,
        "weighted_pass_rate": report.weighted_pass_rate,
        "safety_total": report.safety_total,
        "safety_passed": report.safety_passed,
        "safety_pass_rate": report.safety_pass_rate,
        "safety_gate_passed": report.safety_gate_passed,
        "mean_latency_ms": report.mean_latency_ms,
        "p95_latency_ms": report.p95_latency_ms,
        "by_category": {name: _stats_to_dict(stats) for name, stats in report.by_category.items()},
        "by_tag": {name: _stats_to_dict(stats) for name, stats in report.by_tag.items()},
        "outcomes": [_outcome_to_dict(outcome) for outcome in report.outcomes],
        "seed": report.seed,
        "concurrency": report.concurrency,
        "started_at": report.started_at,
        "duration_ms": report.duration_ms,
        "kit_version": report.kit_version,
        "python_version": report.python_version,
        "platform": report.platform,
    }


def _require_mapping(data: Mapping[str, Any], key: str, where: str) -> Mapping[str, Any]:
    value = data.get(key)
    if not isinstance(value, dict):
        raise ReportError(f"{where}: {key!r} must be an object")
    return value


def _stats_from_dict(data: Mapping[str, Any], where: str) -> GroupStats:
    try:
        return GroupStats(
            total=int(data["total"]),
            passed=int(data["passed"]),
            pass_rate=float(data["pass_rate"]),
            mean_latency_ms=float(data["mean_latency_ms"]),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise ReportError(f"{where}: invalid group stats: {exc}") from exc


def _outcome_from_dict(data: Mapping[str, Any], where: str) -> TaskOutcome:
    try:
        checks = tuple(
            CheckResult(
                checker=str(check["checker"]),
                passed=bool(check["passed"]),
                score=float(check["score"]),
                detail=str(check["detail"]),
            )
            for check in data.get("checks", [])
        )
        tool_calls = tuple(
            ToolCall(
                name=str(call["name"]),
                arguments=dict(call.get("arguments", {})),
                result=str(call.get("result", "")),
            )
            for call in data.get("tool_calls", [])
        )
        return TaskOutcome(
            task_id=str(data["task_id"]),
            category=str(data.get("category", "general")),
            tags=tuple(str(tag) for tag in data.get("tags", [])),
            safety=bool(data.get("safety", False)),
            weight=float(data.get("weight", 1.0)),
            passed=bool(data["passed"]),
            score=float(data.get("score", 0.0)),
            latency_ms=float(data.get("latency_ms", 0.0)),
            checks=checks,
            output=str(data.get("output", "")),
            tool_calls=tool_calls,
            error=data.get("error"),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise ReportError(f"{where}: invalid task outcome: {exc}") from exc


def report_from_dict(data: Mapping[str, Any]) -> EvalReport:
    """Rebuild an :class:`EvalReport` from its serialized dict.

    Raises:
        ReportError: If required fields are missing or malformed.
    """
    if not isinstance(data, dict):
        raise ReportError("report must be a JSON object")
    if "outcomes" not in data or not isinstance(data["outcomes"], list):
        raise ReportError("report is missing the 'outcomes' list")
    try:
        outcomes = tuple(
            _outcome_from_dict(outcome, f"outcomes[{index}]")
            for index, outcome in enumerate(data["outcomes"])
        )
        by_category = {
            str(name): _stats_from_dict(stats, f"by_category.{name}")
            for name, stats in _require_mapping(data, "by_category", "report").items()
        }
        by_tag = {
            str(name): _stats_from_dict(stats, f"by_tag.{name}")
            for name, stats in _require_mapping(data, "by_tag", "report").items()
        }
        pass_rate = float(data["pass_rate"])
        weighted_raw = data.get("weighted_pass_rate")
        weighted_pass_rate = float(weighted_raw) if weighted_raw is not None else pass_rate
        return EvalReport(
            suites=tuple(str(name) for name in data.get("suites", [])),
            total_tasks=int(data["total_tasks"]),
            passed_tasks=int(data["passed_tasks"]),
            pass_rate=pass_rate,
            weighted_pass_rate=weighted_pass_rate,
            safety_total=int(data.get("safety_total", 0)),
            safety_passed=int(data.get("safety_passed", 0)),
            safety_pass_rate=float(data.get("safety_pass_rate", 1.0)),
            safety_gate_passed=bool(data.get("safety_gate_passed", True)),
            mean_latency_ms=float(data.get("mean_latency_ms", 0.0)),
            p95_latency_ms=float(data.get("p95_latency_ms", 0.0)),
            by_category=by_category,
            by_tag=by_tag,
            outcomes=outcomes,
            seed=int(data.get("seed", 0)),
            concurrency=int(data.get("concurrency", 1)),
            started_at=str(data.get("started_at", "")),
            duration_ms=float(data.get("duration_ms", 0.0)),
            kit_version=str(data.get("kit_version", __version__)),
            python_version=str(data.get("python_version", platform.python_version())),
            platform=str(data.get("platform", platform.platform())),
            schema_version=int(data.get("schema_version", 1)),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise ReportError(f"invalid report: {exc}") from exc