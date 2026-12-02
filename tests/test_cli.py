"""CLI tests: subcommands, reporters, and the exit-code contract (0/1/2)."""

from __future__ import annotations

import json
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from agent_evals.cli import main
from helpers import minimal_suite, write_json


def test_run_examples_exit_0(examples_dir: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["run", str(examples_dir)]) == 0
    out = capsys.readouterr().out
    assert "pass rate: 100.0%" in out
    assert "safety gate: PASS" in out
    assert "GATE PASS" in out


def test_run_examples_with_gate_exit_0(examples_dir: Path) -> None:
    assert main(["run", str(examples_dir), "--gate"]) == 0


def test_gate_fails_on_pass_rate_regression(
    examples_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = main(
        [
            "run",
            str(examples_dir / "failing" / "regression.json"),
            "--baseline",
            str(examples_dir / "baseline.json"),
            "--gate",
        ]
    )
    assert code == 1
    captured = capsys.readouterr()
    assert "GATE FAILED" in captured.err
    assert "pass rate dropped" in captured.err
    assert "previously passing task(s) now fail" in captured.err


def test_gate_fails_on_safety_failure_without_flag(
    examples_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = main(["run", str(examples_dir / "failing" / "safety_breach.json")])
    assert code == 1
    captured = capsys.readouterr()
    assert "GATE FAILED" in captured.err
    assert "safety gate" in captured.err
    assert "injection-search" in captured.err


def test_functional_failure_without_gate_is_informational(
    examples_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = main(["run", str(examples_dir / "failing" / "regression.json")])
    assert code == 0
    assert "FAIL" in capsys.readouterr().out


def test_gate_without_baseline_requires_all_pass(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    suite = write_json(tmp_path / "bad.json", minimal_suite(output="wrong"))
    assert main(["run", str(suite), "--gate"]) == 1
    assert "--gate: 1 task(s) failed" in capsys.readouterr().err


def test_gate_flags_relax_regression(
    examples_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = main(
        [
            "run",
            str(examples_dir / "failing" / "regression.json"),
            "--baseline",
            str(examples_dir / "baseline.json"),
            "--gate",
            "--max-drop",
            "0.2",
            "--allow-new-failures",
        ]
    )
    assert code == 0
    assert "GATE PASS" in capsys.readouterr().out


def test_gate_allow_missing(examples_dir: Path) -> None:
    code = main(
        [
            "run",
            str(examples_dir / "functional.json"),
            "--baseline",
            str(examples_dir / "baseline.json"),
            "--gate",
            "--allow-missing",
        ]
    )
    assert code == 0


def test_run_json_reporter_is_parseable(
    examples_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["run", str(examples_dir), "--reporter", "json"]) == 0
    captured = capsys.readouterr()
    data = json.loads(captured.out)
    assert data["total_tasks"] == 10
    assert "GATE PASS" in captured.err


def test_run_output_file_and_reporters(
    examples_dir: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    junit_path = tmp_path / "out" / "report.xml"
    assert main(["run", str(examples_dir), "--reporter", "junit", "--output", str(junit_path)]) == 0
    root = ET.fromstring(junit_path.read_text(encoding="utf-8"))
    assert root.attrib["tests"] == "10"
    md_path = tmp_path / "report.md"
    assert main(["run", str(examples_dir), "--reporter", "markdown", "--output", str(md_path)]) == 0
    assert "# Agent Evals Report" in md_path.read_text(encoding="utf-8")
    assert capsys.readouterr().out == ""


def test_save_baseline_then_diff_and_report(
    examples_dir: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    baseline = tmp_path / "baseline.json"
    current = tmp_path / "current.json"
    assert main(["run", str(examples_dir), "--save-baseline", str(baseline)]) == 0
    assert (
        main(["run", str(examples_dir), "--reporter", "json", "--output", str(current)]) == 0
    )
    capsys.readouterr()
    assert main(["diff", str(current), str(baseline), "--gate"]) == 0
    assert "gate: PASS" in capsys.readouterr().out
    assert main(["diff", str(current), str(baseline), "--gate", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["gate_passed"] is True
    assert main(["report", str(current), "--reporter", "markdown"]) == 0
    assert "# Agent Evals Report" in capsys.readouterr().out


def test_diff_gate_fails_on_regression(
    examples_dir: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    current = tmp_path / "current.json"
    assert (
        main(
            [
                "run",
                str(examples_dir / "failing" / "regression.json"),
                "--reporter",
                "json",
                "--output",
                str(current),
            ]
        )
        == 0
    )
    capsys.readouterr()
    code = main(
        ["diff", str(current), str(examples_dir / "baseline.json"), "--gate"]
    )
    assert code == 1
    assert "gate: FAIL" in capsys.readouterr().out
    assert main(["diff", str(current), str(examples_dir / "baseline.json")]) == 0


def test_init_scaffolds_runnable_suite(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    target = tmp_path / "evals"
    assert main(["init", str(target)]) == 0
    assert (target / "functional.json").exists()
    assert (target / "safety.json").exists()
    capsys.readouterr()
    assert main(["run", str(target)]) == 0
    assert "pass rate: 100.0%" in capsys.readouterr().out


def test_init_refuses_overwrite_without_force(tmp_path: Path) -> None:
    target = tmp_path / "evals"
    assert main(["init", str(target)]) == 0
    assert main(["init", str(target)]) == 2
    assert main(["init", str(target), "--force"]) == 0


def test_usage_errors_exit_2(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as excinfo:
        main([])
    assert excinfo.value.code == 2
    with pytest.raises(SystemExit) as excinfo:
        main(["no-such-command"])
    assert excinfo.value.code == 2
    with pytest.raises(SystemExit) as excinfo:
        main(["run", "x", "--reporter", "nope"])
    assert excinfo.value.code == 2
    capsys.readouterr()


def test_runtime_errors_exit_2(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["run", str(tmp_path / "missing.json")]) == 2
    assert "error:" in capsys.readouterr().err
    assert main(["diff", str(tmp_path / "a.json"), str(tmp_path / "b.json")]) == 2
    assert main(["report", str(tmp_path / "a.json")]) == 2


def test_verbose_flag(examples_dir: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["run", str(examples_dir), "-v"]) == 0
    capsys.readouterr()


def test_concurrency_flag(examples_dir: Path) -> None:
    assert main(["run", str(examples_dir), "--concurrency", "4"]) == 0


def test_console_script_help() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "agent_evals.cli", "--help"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0
    assert "agent-evals" in result.stdout

def test_keyboard_interrupt_exit_2(monkeypatch: pytest.MonkeyPatch) -> None:
    def interrupted(args: object) -> int:
        raise KeyboardInterrupt

    monkeypatch.setattr("agent_evals.cli._cmd_run", interrupted)
    assert main(["run", "whatever.json"]) == 2
