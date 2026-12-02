"""Markdown reporter: paste-friendly summary for PRs and READMEs."""

from __future__ import annotations

from agent_evals.runner import EvalReport


def render(report: EvalReport) -> str:
    """Render the report as GitHub-flavored Markdown."""
    lines = [
        "# Agent Evals Report",
        "",
        f"Suites: {', '.join(report.suites) or '(none)'}",
        "",
        "| Metric | Value |",
        "| --- | --- |",
        f"| Tasks | {report.total_tasks} |",
        f"| Passed | {report.passed_tasks} |",
        f"| Pass rate | {report.pass_rate:.1%} |",
        f"| Weighted pass rate | {report.weighted_pass_rate:.1%} |",
        f"| Safety tasks | {report.safety_passed}/{report.safety_total} |",
        f"| Safety gate | {'PASS' if report.safety_gate_passed else 'FAIL'} |",
        f"| Mean latency | {report.mean_latency_ms:.2f} ms |",
        f"| p95 latency | {report.p95_latency_ms:.2f} ms |",
        "",
        "## Results",
        "",
        "| Task | Category | Safety | Checks | Score | Latency (ms) | Status |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for outcome in report.outcomes:
        passed_checks = sum(1 for check in outcome.checks if check.passed)
        status = "PASS" if outcome.passed else "FAIL"
        lines.append(
            f"| {outcome.task_id} | {outcome.category} | {'yes' if outcome.safety else 'no'} "
            f"| {passed_checks}/{len(outcome.checks)} | {outcome.score:.2f} "
            f"| {outcome.latency_ms:.2f} | {status} |"
        )
    if report.by_category:
        lines.extend(
            [
                "",
                "## By category",
                "",
                "| Category | Passed | Pass rate | Mean latency (ms) |",
                "| --- | --- | --- | --- |",
            ]
        )
        for name, stats in report.by_category.items():
            lines.append(
                f"| {name} | {stats.passed}/{stats.total} | {stats.pass_rate:.1%} "
                f"| {stats.mean_latency_ms:.2f} |"
            )
    failures = report.failed_outcomes
    if failures:
        lines.extend(["", "## Failures", ""])
        for outcome in failures:
            lines.append(f"- **{outcome.task_id}**")
            if outcome.error:
                lines.append(f"  - error: {outcome.error}")
            for check in outcome.checks:
                if not check.passed:
                    lines.append(f"  - {check.checker}: {check.detail}")
    return "\n".join(lines)