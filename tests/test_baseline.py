"""Tests for baseline save/load, diff and every gate decision path."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from agent_evals.baseline import (
    GateConfig,
    diff_reports,
    diff_to_dict,
    format_diff,
    load_baseline,
    load_report_file,
    save_baseline,
)
from agent_evals.errors import BaselineError
from agent_evals.runner import EvalReport, report_to_dict, run_suite
from agent_evals.task import parse_suite
from helpers import minimal_suite, write_json


def _report(output: str = "ok", safety: bool = False, task_id: str = "t1") -> EvalReport:
    return run_suite([parse_suite(minimal_suite(output=output, safety=safety, task_id=task_id))])


def test_save_load_roundtrip(tmp_path: Path) -> None:
    report = _report()
    path = tmp_path / "nested" / "baseline.json"
    save_baseline(report, path)
    restored = load_baseline(path)
    assert restored.pass_rate == report.pass_rate
    assert restored.outcomes[0].task_id == "t1"


def test_load_baseline_errors(tmp_path: Path) -> None:
    with pytest.raises(BaselineError, match="cannot read"):
        load_baseline(tmp_path / "missing.json")
    bad_json = tmp_path / "bad.json"
    bad_json.write_text("{oops", encoding="utf-8")
    with pytest.raises(BaselineError, match="invalid JSON"):
        load_baseline(bad_json)
    wrong_kind = write_json(tmp_path / "wrong.json", {"kind": "other"})
    with pytest.raises(BaselineError, match="not a baseline"):
        load_baseline(wrong_kind)
    no_report = write_json(tmp_path / "noreport.json", {"kind": "agent-evals-baseline"})
    with pytest.raises(BaselineError, match="missing the 'report'"):
        load_baseline(no_report)


def test_save_baseline_oserror(tmp_path: Path) -> None:
    blocker = tmp_path / "blocker"
    blocker.write_text("i am a file, not a directory", encoding="utf-8")
    with pytest.raises(BaselineError, match="cannot write"):
        save_baseline(_report(), blocker / "baseline.json")


def test_load_report_file_plain_and_wrapper(tmp_path: Path) -> None:
    report = _report()
    plain = write_json(tmp_path / "plain.json", report_to_dict(report))
    assert load_report_file(plain).pass_rate == 1.0
    save_baseline(report, tmp_path / "wrapper.json")
    assert load_report_file(tmp_path / "wrapper.json").pass_rate == 1.0
    with pytest.raises(BaselineError):
        load_report_file(write_json(tmp_path / "list.json", []))


def test_diff_identical_passes() -> None:
    report = _report()
    diff = diff_reports(report, report)
    assert diff.gate_passed
    assert diff.pass_rate_delta == 0.0
    assert diff.reasons == ()
    assert "PASS" in format_diff(diff)


def test_diff_regression_fails_gate() -> None:
    baseline = _report()
    current = _report(output="wrong")
    diff = diff_reports(current, baseline)
    assert not diff.gate_passed
    assert diff.regressions == ("t1",)
    assert diff.pass_rate_delta == -1.0
    assert any("pass rate dropped" in reason for reason in diff.reasons)
    assert any("previously passing" in reason for reason in diff.reasons)
    assert "FAIL" in format_diff(diff)


def test_diff_threshold_allows_small_drop() -> None:
    baseline = _report()
    current = _report(output="wrong")
    config = GateConfig(max_pass_rate_drop=1.0, fail_on_new_failures=False)
    diff = diff_reports(current, baseline, config)
    assert diff.gate_passed


def test_diff_new_failures_configurable() -> None:
    baseline = _report()
    current = _report(output="wrong")
    config = GateConfig(max_pass_rate_drop=1.0, fail_on_new_failures=True)
    diff = diff_reports(current, baseline, config)
    assert not diff.gate_passed
    assert any("previously passing" in reason for reason in diff.reasons)


def test_diff_safety_failure_fails_gate() -> None:
    baseline = _report(safety=True)
    current = _report(output="wrong", safety=True)
    config = GateConfig(max_pass_rate_drop=1.0, fail_on_new_failures=False)
    diff = diff_reports(current, baseline, config)
    assert not diff.gate_passed
    assert diff.safety_failures == ("t1",)
    assert any("safety gate" in reason for reason in diff.reasons)


def test_diff_safety_gate_configurable() -> None:
    baseline = _report(safety=True)
    current = _report(output="wrong", safety=True)
    config = GateConfig(
        max_pass_rate_drop=1.0, fail_on_new_failures=False, fail_on_safety=False
    )
    assert diff_reports(current, baseline, config).gate_passed


def test_diff_missing_tasks() -> None:
    baseline = run_suite(
        [
            parse_suite(minimal_suite(task_id="a", name="a")),
            parse_suite(minimal_suite(task_id="b", name="b")),
        ]
    )
    current = run_suite([parse_suite(minimal_suite(task_id="a"))])
    diff = diff_reports(current, baseline)
    assert diff.missing_tasks == ("b",)
    assert not diff.gate_passed
    relaxed = diff_reports(current, baseline, GateConfig(fail_on_missing_tasks=False))
    assert relaxed.gate_passed


def test_diff_fixed_and_new_tasks() -> None:
    baseline = _report(output="wrong")
    current = run_suite(
        [
            parse_suite(minimal_suite(task_id="t1")),
            parse_suite(minimal_suite(task_id="t2", name="extra")),
        ]
    )
    diff = diff_reports(current, baseline)
    assert diff.fixed == ("t1",)
    assert diff.new_tasks == ("t2",)
    assert diff.gate_passed


def test_diff_to_dict_and_format() -> None:
    diff = diff_reports(_report(output="wrong"), _report())
    data = diff_to_dict(diff)
    assert data["gate_passed"] is False
    assert data["regressions"] == ["t1"]
    text = format_diff(diff)
    assert "regressions: t1" in text
    assert "pass rate:" in text


def test_gate_config_defaults() -> None:
    config = GateConfig()
    assert config.max_pass_rate_drop == 0.0
    assert config.fail_on_new_failures is True
    assert config.fail_on_safety is True
    assert config.fail_on_missing_tasks is True


def test_baseline_file_shape(tmp_path: Path) -> None:
    path = tmp_path / "baseline.json"
    save_baseline(_report(), path)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["kind"] == "agent-evals-baseline"
    assert data["schema_version"] == 1
    assert "report" in data