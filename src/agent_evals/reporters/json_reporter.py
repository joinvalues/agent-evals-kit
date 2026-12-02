"""JSON reporter: the full machine-readable report."""

from __future__ import annotations

import json

from agent_evals.runner import EvalReport, report_to_dict


def render(report: EvalReport) -> str:
    """Render the report as pretty-printed JSON."""
    return json.dumps(report_to_dict(report), indent=2, default=str)