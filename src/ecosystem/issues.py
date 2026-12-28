"""Integration issues. Improvements/issues.yaml holds what a person or agent found out (cause, proposal); whether the problem still exists
is not written there but comes from the newest result of the linked tests."""
from __future__ import annotations

from typing import Any

import yaml

from .harness import latest
from .util import ROOT, EcoError

FILE = ROOT / "Improvements/issues.yaml"
FIELDS = ("issue_id", "title", "affected_studios", "category", "severity", "reproduction_steps", "expected_behavior", "actual_behavior", "root_cause", "proposed_fix", "estimated_effort", "regression_risk", "approval_required", "status")
STATUS = {"Open", "Investigating", "Planned", "Waiting for Approval", "Fixing", "Testing", "Verified", "Deferred", "Blocked"}
SEVERITY = {"P0", "P1", "P2", "P3", "P4"}


def load() -> list[dict[str, Any]]:
    rows = yaml.safe_load(FILE.read_text(encoding="utf-8")) or []
    bad = [f"{r.get('issue_id')}: {k}" for r in rows for k in FIELDS if k not in r] + [f"{r['issue_id']}: 상태나 심각도 값" for r in rows if r.get("status") not in STATUS or r.get("severity") not in SEVERITY]
    if bad or len({r["issue_id"] for r in rows}) != len(rows):
        raise EcoError("BAD_ISSUES", f"Improvements/issues.yaml이 잘못됐다: {bad or '같은 issue_id가 있다'}")
    return rows


def all_issues() -> list[dict[str, Any]]:
    seen, out, linked = latest(), [], set()
    for i in load():
        tests = i.get("tests", [])
        linked |= set(tests)
        results = {t: seen.get(t, {}).get("status", "실행하지 않음") for t in tests}
        if tests and all(v == "passed" for v in results.values()):
            i |= {"status": "Verified", "status_reason": "연결된 시험이 모두 통과했다"}
        elif i["status"] == "Verified":                                      # it was closed and its test fails again
            i |= {"status": "Open", "status_reason": "다시 나타났다"}
        evidence = [{"test_id": t, "status": v, **({k: seen[t].get(k) for k in ("failure_code", "failure_reason", "run_id", "checked_at", "provisional")} if t in seen else {})} for t, v in results.items()]
        out.append(i | {"source": "curated", "evidence": evidence})
    for t, r in sorted(seen.items()):
        if r["status"] == "failed" and t not in linked:
            out.append({"issue_id": f"AUTO-{t}", "title": f"{r['title']} 실패", "affected_studios": r["studios"], "category": "untriaged", "severity": "P1" if r["level"] >= 4 else "P2", "reproduction_steps": f"ecosystem test --id {t}", "expected_behavior": r["expected"], "actual_behavior": r["failure_reason"][:600],
                        "root_cause": "아직 조사하지 않았다", "proposed_fix": "", "estimated_effort": "모름", "regression_risk": "모름", "approval_required": True, "status": "Open", "source": "automatic", "tests": [t], "evidence": [{"test_id": t, "status": "failed", "failure_code": r["failure_code"], "run_id": r["run_id"], "provisional": r.get("provisional")}]})
    return sorted(out, key=lambda x: (x["status"] == "Verified", x["severity"], x["issue_id"]))


def get(issue_id: str) -> dict[str, Any]:
    for i in all_issues():
        if i["issue_id"].lower() == issue_id.lower():
            return i
    raise EcoError("UNKNOWN_ISSUE", f"'{issue_id}' 이슈는 없다", 3)
