"""Tests for all four reporters and the reporter registry."""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET

import pytest

from agent_evals.errors import ReportError
from agent_evals.reporters import (
    available_reporters,
    console,
    get_reporter,
    json_reporter,
    junit,
    markdown,
    register_reporter,
)
from agent_evals.runner import EvalReport, report_to_dict, run_suite
from agent_evals.task import parse_suite
from helpers import minimal_suite


def _mixed_report() -> EvalReport:
    good = minimal_suite(task_id="good", name="good")
    bad = minimal_suite(output="wrong", task_id="bad", name="bad")
    bad["tasks"][0]["category"] = "broken"
    bad["tasks"][0]["tags"] = ["regression"]
    bad["tasks"][0]["safety"] = True
    return run_suite([parse_suite(good), parse_suite(bad)])


def test_console_report() -> None:
    text = console.render(_mixed_report())
    assert "Agent Evals Report" in text
    assert "good" in text and "bad" in text
    assert "PASS" in text and "FAIL" in text
    assert "safety gate: FAIL" in text
    assert "Failures:" in text
    assert "By category:" in text and "By tag:" in text


def test_console_report_all_pass() -> None:
    report = run_suite([parse_suite(minimal_suite())])
    text = console.render(report)
    assert "safety gate: PASS" in text
    assert "Failures:" not in text


def test_console_empty_report() -> None:
    empty = EvalReport(
        suites=(),
        total_tasks=0,
        passed_tasks=0,
        pass_rate=0.0,
        weighted_pass_rate=0.0,
        safety_total=0,
        safety_passed=0,
        safety_pass_rate=1.0,
        safety_gate_passed=True,
        mean_latency_ms=0.0,
        p95_latency_ms=0.0,
        by_category={},
        by_tag={},
        outcomes=(),
    )
    text = console.render(empty)
    assert "(none)" in text
    assert "By category:" not in text


def test_json_report_roundtrip() -> None:
    report = _mixed_report()
    data = json.loads(json_reporter.render(report))
    assert data["total_tasks"] == 2
    assert data["passed_tasks"] == 1
    assert data["outcomes"][1]["task_id"] == "bad"
    assert data == json.loads(json.dumps(report_to_dict(report), default=str))


def test_junit_report() -> None:
    text = junit.render(_mixed_report())
    root = ET.fromstring(text)
    assert root.tag == "testsuites"
    assert root.attrib["tests"] == "2"
    assert root.attrib["failures"] == "1"
    cases = root.findall("./testsuite/testcase")
    assert [case.attrib["name"] for case in cases] == ["good", "bad"]
    failures = root.findall("./testsuite/testcase/failure")
    assert len(failures) == 1
    assert failures[0].attrib["message"]
    assert root.find("./testsuite/testcase/system-out") is not None


def test_markdown_report() -> None:
    text = markdown.render(_mixed_report())
    assert "# Agent Evals Report" in text
    assert "| Task | Category |" in text
    assert "| good |" in text and "| bad |" in text
    assert "## Failures" in text
    assert "## By category" in text
    assert "Safety gate | FAIL" in text


def test_markdown_all_pass_no_failures_section() -> None:
    text = markdown.render(run_suite([parse_suite(minimal_suite())]))
    assert "## Failures" not in text


def test_reporter_registry() -> None:
    assert set(available_reporters()) == {"console", "json", "junit", "markdown"}
    assert get_reporter("console") is console.render
    with pytest.raises(ReportError, match="unknown reporter"):
        get_reporter("nope")


def test_register_custom_reporter() -> None:
    register_reporter("test-custom", lambda report: "custom")
    try:
        assert get_reporter("test-custom")(run_suite([parse_suite(minimal_suite())])) == "custom"
        with pytest.raises(ReportError, match="already registered"):
            register_reporter("test-custom", lambda report: "other")
    finally:
        from agent_evals.reporters import _REPORTERS

        del _REPORTERS["test-custom"]

def test_error_outcome_rendered_in_console_and_markdown() -> None:
    from agent_evals.agent import CallableAgent

    def boom(task_input: object) -> str:
        raise RuntimeError("agent exploded")

    data = minimal_suite()
    del data["agent"]
    report = run_suite([parse_suite(data)], agent=CallableAgent(boom))  # type: ignore[arg-type]
    console_text = console.render(report)
    assert "agent exploded" in console_text
    markdown_text = markdown.render(report)
    assert "error: RuntimeError: agent exploded" in markdown_text
