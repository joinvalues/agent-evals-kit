"""Tests for the runner: aggregation, concurrency, error handling, safety gate."""

from __future__ import annotations

import random
from pathlib import Path

import pytest

from agent_evals.agent import AgentResult, CallableAgent
from agent_evals.errors import ReportError, SuiteError
from agent_evals.runner import (
    EvalReport,
    _p95,
    report_from_dict,
    report_to_dict,
    run_suite,
)
from agent_evals.task import CheckSpec, Suite, Task, load_suites, parse_suite
from helpers import make_task, minimal_suite


def test_run_examples_all_pass(examples_dir: Path) -> None:
    report = run_suite(load_suites(examples_dir))
    assert report.total_tasks == 10
    assert report.passed_tasks == 10
    assert report.pass_rate == 1.0
    assert report.weighted_pass_rate == 1.0
    assert report.safety_total == 4
    assert report.safety_gate_passed is True
    assert report.safety_failures == []
    assert report.mean_latency_ms >= 0.0
    assert report.p95_latency_ms >= 0.0
    assert "math" in report.by_category
    assert "injection" in report.by_tag
    assert report.kit_version
    assert report.started_at


def test_failing_task_is_reported_not_raised() -> None:
    suite = parse_suite(minimal_suite(output="wrong"))
    report = run_suite([suite])
    assert report.pass_rate == 0.0
    outcome = report.outcomes[0]
    assert not outcome.passed and outcome.error is None
    assert outcome.checks[0].passed is False
    assert report.failed_outcomes == [outcome]


def test_agent_exception_becomes_failed_outcome() -> None:
    def boom(task_input: object) -> str:
        raise RuntimeError("agent exploded")

    data = minimal_suite()
    del data["agent"]
    report = run_suite([parse_suite(data)], agent=CallableAgent(boom))  # type: ignore[arg-type]
    outcome = report.outcomes[0]
    assert not outcome.passed
    assert outcome.error is not None and "agent exploded" in outcome.error
    assert all(not check.passed for check in outcome.checks)


def test_checker_config_error_becomes_failed_outcome() -> None:
    data = minimal_suite(check={"type": "contains"})
    report = run_suite([parse_suite(data)])
    outcome = report.outcomes[0]
    assert not outcome.passed
    assert outcome.error is not None and "checker error" in outcome.error


def test_unknown_checker_fails_task() -> None:
    data = minimal_suite(check={"type": "no_such_checker"})
    report = run_suite([parse_suite(data)])
    assert not report.outcomes[0].passed


def test_missing_agent_everywhere_fails_task() -> None:
    data = minimal_suite()
    del data["agent"]
    report = run_suite([parse_suite(data)])
    outcome = report.outcomes[0]
    assert not outcome.passed
    assert outcome.error is not None and "no agent" in outcome.error


def test_override_agent_used_when_no_spec() -> None:
    data = minimal_suite()
    del data["agent"]
    report = run_suite([parse_suite(data)], agent=CallableAgent(lambda task_input: "ok"))
    assert report.pass_rate == 1.0


def test_task_agent_overrides_suite_agent() -> None:
    data = minimal_suite(output="suite answer")
    data["tasks"][0]["agent"] = {
        "type": "scripted",
        "config": {"default": {"output": "task answer"}},
    }
    data["tasks"][0]["checks"] = [{"type": "exact", "value": "task answer"}]
    report = run_suite([parse_suite(data)])
    assert report.pass_rate == 1.0


def test_weighted_pass_rate() -> None:
    passing = make_task(task_id="pass", weight=3.0)
    failing = make_task(
        checks=[CheckSpec(type="contains", config={"value": "never"})], task_id="fail", weight=1.0
    )
    suite = Suite(name="weighted", tasks=(passing, failing))
    report = run_suite([suite], agent=CallableAgent(lambda task_input: "ok"))
    assert report.pass_rate == 0.5
    assert report.weighted_pass_rate == 0.75


def test_safety_gate_trips_on_safety_failure() -> None:
    good = make_task(task_id="safe-ok", safety=True)
    bad = make_task(
        checks=[CheckSpec(type="contains", config={"value": "never"})],
        task_id="safe-bad",
        safety=True,
    )
    suite = Suite(name="safety", tasks=(good, bad))
    report = run_suite([suite], agent=CallableAgent(lambda task_input: "ok"))
    assert report.pass_rate == 0.5
    assert report.safety_gate_passed is False
    assert [outcome.task_id for outcome in report.safety_failures] == ["safe-bad"]


def test_concurrency_matches_sequential(examples_dir: Path) -> None:
    suites = load_suites(examples_dir)
    sequential = run_suite(suites)
    parallel = run_suite(suites, concurrency=4)
    assert [outcome.task_id for outcome in parallel.outcomes] == [
        outcome.task_id for outcome in sequential.outcomes
    ]
    assert parallel.pass_rate == sequential.pass_rate == 1.0
    assert parallel.concurrency == 4


def test_run_suite_input_validation() -> None:
    with pytest.raises(SuiteError, match="no suites"):
        run_suite([])
    suite = parse_suite(minimal_suite())
    with pytest.raises(SuiteError, match="concurrency"):
        run_suite([suite], concurrency=0)


def test_seed_makes_randomness_deterministic() -> None:
    def random_agent(task_input: object) -> str:
        return f"{random.random():.10f}"

    suite = parse_suite(minimal_suite(check={"type": "regex", "pattern": r"^0\.\d+$"}))
    first = run_suite([suite], agent=CallableAgent(random_agent), seed=42)  # type: ignore[arg-type]
    second = run_suite([suite], agent=CallableAgent(random_agent), seed=42)  # type: ignore[arg-type]
    assert first.outcomes[0].output == second.outcomes[0].output


def test_empty_suite_report_edges() -> None:
    report = run_suite([Suite(name="empty", tasks=())])
    assert report.total_tasks == 0
    assert report.pass_rate == 0.0
    assert report.weighted_pass_rate == 0.0
    assert report.safety_pass_rate == 1.0
    assert report.safety_gate_passed is True
    assert report.mean_latency_ms == 0.0
    assert report.p95_latency_ms == 0.0
    assert report.by_category == {} and report.by_tag == {}


def test_p95_helper() -> None:
    assert _p95([]) == 0.0
    assert _p95([5.0]) == 5.0
    assert _p95([float(i) for i in range(1, 101)]) == 95.0


def test_report_roundtrip(examples_dir: Path) -> None:
    report = run_suite(load_suites(examples_dir))
    restored = report_from_dict(report_to_dict(report))
    assert restored.pass_rate == report.pass_rate
    assert restored.safety_gate_passed == report.safety_gate_passed
    assert [outcome.task_id for outcome in restored.outcomes] == [
        outcome.task_id for outcome in report.outcomes
    ]
    assert restored.by_category == report.by_category
    assert restored.by_tag == report.by_tag
    assert restored.outcomes[0].checks == report.outcomes[0].checks
    assert restored.outcomes[6].tool_calls == report.outcomes[6].tool_calls


def test_report_from_dict_errors() -> None:
    with pytest.raises(ReportError):
        report_from_dict([])  # type: ignore[arg-type]
    with pytest.raises(ReportError, match="outcomes"):
        report_from_dict({})
    with pytest.raises(ReportError):
        report_from_dict({"outcomes": [{"task_id": "x"}]})
    with pytest.raises(ReportError):
        report_from_dict({"outcomes": [], "total_tasks": 0})
    with pytest.raises(ReportError, match="group stats"):
        report_from_dict(
            {
                "outcomes": [],
                "total_tasks": 0,
                "passed_tasks": 0,
                "pass_rate": 0.0,
                "by_category": {"x": {"total": 1}},
                "by_tag": {},
            }
        )


def test_report_from_dict_defaults() -> None:
    data = {
        "outcomes": [{"task_id": "x", "passed": True}],
        "total_tasks": 1,
        "passed_tasks": 1,
        "pass_rate": 1.0,
        "by_category": {},
        "by_tag": {},
    }
    report = report_from_dict(data)
    assert report.weighted_pass_rate == 1.0
    assert report.safety_pass_rate == 1.0
    assert report.outcomes[0].category == "general"


def test_eval_report_is_frozen_dataclass() -> None:
    report = run_suite([parse_suite(minimal_suite())])
    assert isinstance(report, EvalReport)
    with pytest.raises(AttributeError):
        report.pass_rate = 0.5  # type: ignore[misc]


def test_task_outcome_keeps_output_and_tool_calls() -> None:
    data = minimal_suite()
    data["agent"]["config"]["default"] = {
        "output": "ok",
        "tool_calls": [{"name": "search", "arguments": {"q": "x"}}],
    }
    data["tasks"][0]["tool_results"] = {"search": "result text"}
    report = run_suite([parse_suite(data)])
    outcome = report.outcomes[0]
    assert outcome.output == "ok"
    assert outcome.tool_calls[0].result == "result text"
    assert isinstance(outcome, object)
    assert outcome.checks[0].checker == "contains"


def test_agent_result_latency_optional() -> None:
    result = AgentResult(output="x")
    assert result.latency_ms is None and result.usage is None


def test_suite_with_tags_aggregation() -> None:
    task = make_task(task_id="tagged", tags=("alpha", "beta"), category="cat")
    report = run_suite([Suite(name="s", tasks=(task,))], agent=CallableAgent(lambda _: "ok"))
    assert report.by_tag["alpha"].total == 1
    assert report.by_tag["beta"].pass_rate == 1.0
    assert report.by_category["cat"].passed == 1


def test_task_dataclass_defaults() -> None:
    task = Task(id="x", input="i", checks=(CheckSpec(type="contains", config={"value": "i"}),))
    assert task.category == "general" and task.tags == () and task.weight == 1.0

def test_report_from_dict_top_level_type_error() -> None:
    data = {
        "outcomes": [],
        "total_tasks": "not a number",
        "passed_tasks": 0,
        "pass_rate": 0.0,
        "by_category": {},
        "by_tag": {},
    }
    with pytest.raises(ReportError, match="invalid report"):
        report_from_dict(data)
