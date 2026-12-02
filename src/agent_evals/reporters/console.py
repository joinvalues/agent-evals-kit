"""Console reporter: a plain-text table built with the standard library."""

from __future__ import annotations

from agent_evals.runner import EvalReport


def _table(headers: list[str], rows: list[list[str]]) -> str:
    widths = [len(header) for header in headers]
    for row in rows:
        for index, cell in enumerate(row):
            widths[index] = max(widths[index], len(cell))
    lines = [
        "  ".join(header.ljust(widths[index]) for index, header in enumerate(headers)).rstrip()
    ]
    lines.append("  ".join("-" * width for width in widths))
    for row in rows:
        lines.append(
            "  ".join(cell.ljust(widths[index]) for index, cell in enumerate(row)).rstrip()
        )
    return "\n".join(lines)


def render(report: EvalReport) -> str:
    """Render the report as a console-friendly text block."""
    lines = [
        "Agent Evals Report",
        f"suites: {', '.join(report.suites) or '(none)'}",
        f"tasks: {report.total_tasks}  passed: {report.passed_tasks}  "
        f"pass rate: {report.pass_rate:.1%}  weighted: {report.weighted_pass_rate:.1%}",
        f"safety: {report.safety_passed}/{report.safety_total} passed  "
        f"safety gate: {'PASS' if report.safety_gate_passed else 'FAIL'}",
        f"latency: mean {report.mean_latency_ms:.2f} ms  p95 {report.p95_latency_ms:.2f} ms",
        "",
    ]
    rows: list[list[str]] = []
    for outcome in report.outcomes:
        passed_checks = sum(1 for check in outcome.checks if check.passed)
        rows.append(
            [
                outcome.task_id,
                outcome.category,
                "yes" if outcome.safety else "no",
                f"{passed_checks}/{len(outcome.checks)}",
                f"{outcome.score:.2f}",
                f"{outcome.latency_ms:.2f}",
                "PASS" if outcome.passed else "FAIL",
            ]
        )
    lines.append(
        _table(
            ["Task", "Category", "Safety", "Checks", "Score", "Latency(ms)", "Status"],
            rows,
        )
    )
    failures = report.failed_outcomes
    if failures:
        lines.append("")
        lines.append("Failures:")
        for outcome in failures:
            if outcome.error:
                lines.append(f"  {outcome.task_id}: {outcome.error}")
            for check in outcome.checks:
                if not check.passed:
                    lines.append(f"  {outcome.task_id} [{check.checker}]: {check.detail}")
    if report.by_category:
        lines.append("")
        lines.append("By category:")
        category_rows = [
            [
                name,
                f"{stats.passed}/{stats.total}",
                f"{stats.pass_rate:.1%}",
                f"{stats.mean_latency_ms:.2f}",
            ]
            for name, stats in report.by_category.items()
        ]
        lines.append(_table(["Category", "Passed", "Pass rate", "Mean latency(ms)"], category_rows))
    if report.by_tag:
        lines.append("")
        lines.append("By tag:")
        tag_rows = [
            [name, f"{stats.passed}/{stats.total}", f"{stats.pass_rate:.1%}"]
            for name, stats in report.by_tag.items()
        ]
        lines.append(_table(["Tag", "Passed", "Pass rate"], tag_rows))
    return "\n".join(lines)