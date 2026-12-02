"""JUnit XML reporter for CI systems (Jenkins, GitHub Actions annotations, etc.)."""

from __future__ import annotations

import xml.etree.ElementTree as ET

from agent_evals.runner import EvalReport


def render(report: EvalReport) -> str:
    """Render the report as a JUnit-style XML document."""
    root = ET.Element(
        "testsuites",
        {
            "name": "agent-evals",
            "tests": str(report.total_tasks),
            "failures": str(report.total_tasks - report.passed_tasks),
            "time": f"{report.duration_ms / 1000.0:.3f}",
        },
    )
    suite = ET.SubElement(
        root,
        "testsuite",
        {
            "name": ",".join(report.suites) or "agent-evals",
            "tests": str(report.total_tasks),
            "failures": str(report.total_tasks - report.passed_tasks),
            "time": f"{report.duration_ms / 1000.0:.3f}",
        },
    )
    for outcome in report.outcomes:
        case = ET.SubElement(
            suite,
            "testcase",
            {
                "name": outcome.task_id,
                "classname": outcome.category,
                "time": f"{outcome.latency_ms / 1000.0:.3f}",
            },
        )
        if not outcome.passed:
            details = [outcome.error] if outcome.error else []
            details.extend(
                f"[{check.checker}] {check.detail}"
                for check in outcome.checks
                if not check.passed
            )
            failure = ET.SubElement(
                case,
                "failure",
                {"message": "; ".join(details)[:500] or "task failed"},
            )
            failure.text = "\n".join(details)
        if outcome.output:
            out = ET.SubElement(case, "system-out")
            out.text = outcome.output
    ET.indent(root, space="  ")
    return ET.tostring(root, encoding="unicode", xml_declaration=True)