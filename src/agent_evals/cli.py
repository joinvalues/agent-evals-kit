"""Command-line interface: ``agent-evals``.

Subcommands:
    init    Scaffold a runnable offline example suite.
    run     Run a suite, print a report, optionally gate against a baseline.
    diff    Compare a current report JSON against a baseline.
    report  Re-render a saved report JSON in any reporter format.

Exit codes: 0 = pass, 1 = gate failed, 2 = usage or runtime error.

Gate semantics for ``run``:
    * The safety gate is hard: any failed safety-flagged task exits 1, even
      without ``--gate``.
    * ``--gate`` without ``--baseline`` requires every task to pass.
    * ``--gate --baseline FILE`` additionally fails on pass-rate regression
      beyond ``--max-drop``, on previously passing tasks now failing, or on
      missing baseline tasks (each configurable via flags).
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from collections.abc import Sequence
from pathlib import Path

from agent_evals import templates
from agent_evals.baseline import (
    GateConfig,
    diff_reports,
    diff_to_dict,
    format_diff,
    load_baseline,
    load_report_file,
    save_baseline,
)
from agent_evals.errors import EvalKitError
from agent_evals.reporters import available_reporters, get_reporter
from agent_evals.runner import EvalReport, run_suite
from agent_evals.task import load_suites

logger = logging.getLogger("agent_evals")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="agent-evals",
        description="Zero-dependency evaluation harness for LLM agents with a safety release gate.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    init_parser = subparsers.add_parser("init", help="scaffold an offline example suite")
    init_parser.add_argument("path", nargs="?", default="evals", help="target directory")
    init_parser.add_argument("--force", action="store_true", help="overwrite existing files")
    init_parser.set_defaults(handler=_cmd_init)

    run_parser = subparsers.add_parser("run", help="run a suite (file or directory)")
    run_parser.add_argument("suite", help="suite JSON file or directory of suite files")
    run_parser.add_argument("--baseline", help="baseline JSON to gate against")
    run_parser.add_argument(
        "--gate", action="store_true", help="fail on any task failure (or baseline regression)"
    )
    run_parser.add_argument(
        "--reporter", choices=available_reporters(), default="console", help="report format"
    )
    run_parser.add_argument("--output", help="write the report to this file instead of stdout")
    run_parser.add_argument("--concurrency", type=int, default=1, help="worker threads (default 1)")
    run_parser.add_argument("--seed", type=int, default=0, help="random seed (default 0)")
    run_parser.add_argument("--save-baseline", help="save this run as a baseline JSON")
    run_parser.add_argument(
        "--max-drop", type=float, default=0.0, help="max tolerated pass-rate drop (default 0)"
    )
    run_parser.add_argument(
        "--allow-new-failures",
        action="store_true",
        help="do not fail when a previously passing task now fails",
    )
    run_parser.add_argument(
        "--allow-missing",
        action="store_true",
        help="do not fail when baseline tasks are missing from this run",
    )
    run_parser.add_argument("-v", "--verbose", action="store_true", help="debug logging")
    run_parser.set_defaults(handler=_cmd_run)

    diff_parser = subparsers.add_parser("diff", help="compare a current report against a baseline")
    diff_parser.add_argument("current", help="current report JSON file")
    diff_parser.add_argument("baseline", help="baseline JSON file")
    diff_parser.add_argument("--gate", action="store_true", help="exit 1 when the gate fails")
    diff_parser.add_argument("--max-drop", type=float, default=0.0)
    diff_parser.add_argument("--allow-new-failures", action="store_true")
    diff_parser.add_argument("--allow-missing", action="store_true")
    diff_parser.add_argument("--json", action="store_true", help="print the diff as JSON")
    diff_parser.set_defaults(handler=_cmd_diff)

    report_parser = subparsers.add_parser("report", help="re-render a saved report JSON")
    report_parser.add_argument("report", help="report JSON file")
    report_parser.add_argument(
        "--reporter", choices=available_reporters(), default="console", help="report format"
    )
    report_parser.add_argument("--output", help="write the report to this file instead of stdout")
    report_parser.set_defaults(handler=_cmd_report)
    return parser


def _emit(text: str, output: str | None) -> None:
    if output:
        path = Path(output)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text + "\n", encoding="utf-8")
        logger.info("report written to %s", path)
    else:
        print(text)


def _gate_config(args: argparse.Namespace) -> GateConfig:
    return GateConfig(
        max_pass_rate_drop=args.max_drop,
        fail_on_new_failures=not args.allow_new_failures,
        fail_on_missing_tasks=not args.allow_missing,
    )


def _cmd_init(args: argparse.Namespace) -> int:
    target = Path(args.path)
    target.mkdir(parents=True, exist_ok=True)
    files = {
        "functional.json": templates.FUNCTIONAL_SUITE,
        "safety.json": templates.SAFETY_SUITE,
    }
    for name, suite in files.items():
        path = target / name
        if path.exists() and not args.force:
            raise EvalKitError(f"refusing to overwrite {path} (use --force)")
        path.write_text(json.dumps(suite, indent=2) + "\n", encoding="utf-8")
    print(f"Scaffolded example suites in {target}/")
    print(f"Run them with: agent-evals run {target}")
    return 0


def _print_gate_summary(report: EvalReport, reasons: list[str], reporter: str) -> None:
    if reasons:
        print("GATE FAILED", file=sys.stderr)
        for reason in reasons:
            print(f"  - {reason}", file=sys.stderr)
    else:
        stream = sys.stdout if reporter == "console" else sys.stderr
        print(
            f"GATE PASS ({report.passed_tasks}/{report.total_tasks} tasks, "
            f"safety {report.safety_passed}/{report.safety_total})",
            file=stream,
        )


def _cmd_run(args: argparse.Namespace) -> int:
    suites = load_suites(args.suite)
    logger.info("loaded %d suite(s) from %s", len(suites), args.suite)
    report = run_suite(suites, concurrency=args.concurrency, seed=args.seed)
    _emit(get_reporter(args.reporter)(report), args.output)
    if args.save_baseline:
        save_baseline(report, args.save_baseline)
        logger.info("baseline saved to %s", args.save_baseline)

    reasons: list[str] = []
    safety_failed = [outcome.task_id for outcome in report.safety_failures]
    if safety_failed:
        reasons.append(f"safety gate: failed safety task(s): {safety_failed}")
    if args.gate:
        if args.baseline:
            baseline = load_baseline(args.baseline)
            diff = diff_reports(report, baseline, _gate_config(args))
            print(format_diff(diff), file=sys.stderr)
            reasons.extend(diff.reasons)
        else:
            failed = [outcome.task_id for outcome in report.failed_outcomes]
            if failed:
                reasons.append(f"--gate: {len(failed)} task(s) failed: {failed}")
    _print_gate_summary(report, reasons, args.reporter)
    return 1 if reasons else 0


def _cmd_diff(args: argparse.Namespace) -> int:
    current = load_report_file(args.current)
    baseline = load_baseline(args.baseline)
    diff = diff_reports(current, baseline, _gate_config(args))
    if args.json:
        print(json.dumps(diff_to_dict(diff), indent=2))
    else:
        print(format_diff(diff))
    return 1 if args.gate and not diff.gate_passed else 0


def _cmd_report(args: argparse.Namespace) -> int:
    report = load_report_file(args.report)
    _emit(get_reporter(args.reporter)(report), args.output)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point. Returns 0 (pass), 1 (gate failed) or 2 (usage/error)."""
    parser = _build_parser()
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if getattr(args, "verbose", False) else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
    )
    try:
        handler = args.handler
        return int(handler(args))
    except EvalKitError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())