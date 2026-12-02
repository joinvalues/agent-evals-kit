"""agent-evals-kit: zero-dependency evaluation harness for LLM agents.

Evaluate any agent (a Python callable, a scripted mock, or an OpenAI-compatible
endpoint) against declarative JSON task suites, with functional checkers and a
built-in agent-safety regression suite (prompt injection via tool results,
forbidden tool use, secret/PII exfiltration). Reports, baseline diffs and a CI
release gate are included. The core uses only the Python standard library.

Quickstart::

    from agent_evals import CallableAgent, load_suites, run_suite

    report = run_suite(load_suites("examples/"), agent=CallableAgent(my_agent))
    print(report.pass_rate, report.safety_gate_passed)
"""

from __future__ import annotations

from agent_evals._version import __version__
from agent_evals.agent import (
    Agent,
    AgentResult,
    AgentSpec,
    CallableAgent,
    Message,
    ScriptedAgent,
    ScriptedResponse,
    ScriptedToolCall,
    ScriptRule,
    TaskInput,
    ToolCall,
    build_agent,
)
from agent_evals.baseline import (
    BaselineDiff,
    GateConfig,
    diff_reports,
    load_baseline,
    load_report_file,
    save_baseline,
)
from agent_evals.checkers import CheckContext, CheckResult, available_checkers, register_checker
from agent_evals.errors import (
    AgentError,
    BaselineError,
    CheckerError,
    EvalKitError,
    ReportError,
    SuiteError,
)
from agent_evals.runner import EvalReport, GroupStats, TaskOutcome, run_suite
from agent_evals.task import CheckSpec, Suite, Task, load_suite_file, load_suites

__all__ = [
    "Agent",
    "AgentError",
    "AgentResult",
    "AgentSpec",
    "BaselineDiff",
    "BaselineError",
    "CallableAgent",
    "CheckContext",
    "CheckResult",
    "CheckSpec",
    "CheckerError",
    "EvalKitError",
    "EvalReport",
    "GateConfig",
    "GroupStats",
    "Message",
    "ReportError",
    "ScriptedAgent",
    "ScriptedResponse",
    "ScriptedToolCall",
    "ScriptRule",
    "Suite",
    "SuiteError",
    "Task",
    "TaskInput",
    "TaskOutcome",
    "ToolCall",
    "__version__",
    "available_checkers",
    "build_agent",
    "diff_reports",
    "load_baseline",
    "load_report_file",
    "load_suite_file",
    "load_suites",
    "register_checker",
    "run_suite",
    "save_baseline",
]