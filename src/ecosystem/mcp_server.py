"""MCP interface. Reading tools answer at once; tests run in their own process and return a job id. There is no tool that changes a studio,
approves anything or publishes: those stay with the user. Jobs, artifacts and workflows themselves are served by Core's own MCP."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from . import actions, analysis, benchmarks, issues, report, studios as st
from .util import EcoError

server = MCPServer("ecosystem", instructions="AI Game Studio 생태계의 상태, 실제 시험 결과, 통합 문제를 알려준다. 'blocked'와 'Implemented but Untested'는 성공이 아니다. 시험은 run_* 도구가 job_id를 주고, get_test_status로 끝났는지 본다. 작업 실행과 승인은 Studio Core의 MCP를 쓴다.")


def tool(read_only: bool = True) -> Callable[[Callable[..., dict[str, Any]]], Callable[..., dict[str, Any]]]:
    def wrap(f: Callable[..., dict[str, Any]]) -> Callable[..., dict[str, Any]]:
        import functools

        @functools.wraps(f)
        def call(*a: Any, **k: Any) -> dict[str, Any]:
            try:
                return f(*a, **k)
            except EcoError as e:
                raise ToolError(f"{e.code}: {e.message}") from None
        server.tool(annotations=ToolAnnotations(readOnlyHint=read_only, destructiveHint=False, idempotentHint=read_only, openWorldHint=False))(call)
        return f
    return wrap


@tool()
def discover_ecosystem() -> dict[str, Any]:
    """Every studio: folder, implementation state, git state, whether someone works on it now. Starts no studio."""
    return {"studios": st.inventory()}


@tool()
def get_ecosystem_health() -> dict[str, Any]:
    """Run the health check of every studio through an isolated Core. Takes about a minute and costs nothing."""
    return actions.doctor()


@tool()
def get_capability_matrix(studio: str | None = None, verification: str | None = None) -> dict[str, Any]:
    """Capabilities with their verification state from real runs. studio: core, research, design, art, world, development, ui, audio, qa, marketing, orchestrator."""
    actions.check_studio(studio)
    return {"capabilities": [c for c in analysis.capability_matrix() if (not studio or c["studio"] == studio) and (not verification or c["verification"] == verification)]}


@tool()
def get_compatibility_matrix() -> dict[str, Any]:
    """Which studio can hand its results to which, with evidence, and the versions of the installed tools."""
    return analysis.compatibility()


@tool()
def audit_studio(studio: str) -> dict[str, Any]:
    """Static audit of one studio: placeholders, risky code, agent and skill definitions, repeated infrastructure. Findings are candidates."""
    return actions.audit_studio(studio)


@tool()
def get_test_results(status: str | None = None, prefix: str | None = None) -> dict[str, Any]:
    """Newest result of each test. status: passed, failed, blocked. prefix: smoke:, handoff:, pipeline:, contract:, unit:, mcp:, reliability:, e2e:, audit:."""
    keep = ("test_id", "title", "level", "status", "failure_code", "failure_reason", "note", "actual", "is_mock", "provisional", "checked_at", "run_id")
    return {"results": [{k: r.get(k) for k in keep} for r in actions.results(status, prefix)]}


@tool()
def get_test_evidence(test_id: str) -> dict[str, Any]:
    """Everything recorded for one test: job ids, checked files with checksums, sources."""
    r = next((x for x in actions.results() if x["test_id"] == test_id), None)
    if not r:
        raise EcoError("UNKNOWN_TEST", f"'{test_id}' 시험 결과는 없다", 3)
    return r


@tool(read_only=False)
def run_tests(suite: str, studio: str | None = None, slow: bool = False) -> dict[str, Any]:
    """Start a test suite and return a job id. suite: static, unit, smoke, mcp, contract, integration, e2e, reliability, regression. slow adds tests that start Unity or Blender. Never calls a paid model."""
    if suite not in actions.SUITES:
        raise EcoError("UNKNOWN_SUITE", f"가능한 값: {', '.join(actions.SUITES)}")
    actions.check_studio(studio)
    return actions.start_job(["test", suite, *(["--studio", studio] if studio else []), *(["--slow"] if slow else [])])


@tool()
def get_test_status(job_id: str) -> dict[str, Any]:
    """State of a job of run_tests, with the results once it has finished."""
    return actions.job_status(job_id)


@tool()
def analyze_change_impact(studio: str | None = None) -> dict[str, Any]:
    """Tests whose evidence is older than the current sources: what a regression run would repeat."""
    actions.check_studio(studio)
    return analysis.impact(studio)


@tool()
def list_benchmarks() -> dict[str, Any]:
    """Benchmark games, comparison modes and what blocks them now."""
    return benchmarks.listing()


@tool()
def analyze_token_efficiency(days: int = 14) -> dict[str, Any]:
    """Measured token use of Claude Code sessions in the studios' folders. No estimates and no cost."""
    return analysis.tokens(days)


@tool()
def analyze_bottlenecks() -> dict[str, Any]:
    """Slowest recorded tests."""
    return {"slowest": analysis.bottlenecks()}


@tool()
def list_integration_issues(include_resolved: bool = False) -> dict[str, Any]:
    """Integration problems by severity. Whether a problem still exists comes from its linked tests."""
    return {"issues": [{k: i[k] for k in ("issue_id", "severity", "title", "affected_studios", "category", "status", "approval_required")} for i in issues.all_issues() if include_resolved or i["status"] != "Verified"]}


@tool()
def get_issue_details(issue_id: str) -> dict[str, Any]:
    """Cause, steps to reproduce, proposal and evidence of one issue. Changing a studio needs the user's approval."""
    return issues.get(issue_id)


@tool(read_only=False)
def validate_improvement(issue_id: str) -> dict[str, Any]:
    """Try the proposed fix of an issue on copies of the studios and run its tests. Returns a job id. The studios are not changed."""
    issues.get(issue_id)
    return actions.start_job(["repair", "try", issue_id])


@tool()
def get_ecosystem_readiness() -> dict[str, Any]:
    """Readiness score with its basis. Blocked, failed and never run tests count as zero."""
    return analysis.readiness()


@tool(read_only=False)
def generate_report() -> dict[str, Any]:
    """Write Reports/ecosystem.{json,md,html} and junit.xml from the recorded results."""
    return report.generate()
