"""Level 0 and MCP results, in the same record form as every other test."""
from __future__ import annotations

from collections import Counter

from . import audit, mcpcheck, studios as st
from .harness import Recorder

SERIOUS = {"possible-secret", "always-true-validator", "syntax-error", "shell-command", "eval-or-exec"}


def static(r: Recorder, only: str | None = None) -> dict:
    a = audit.run_audit(only)
    inv = {x["studio"]: x for x in st.inventory(only)}
    for x in a["studios"]:
        k, title = x["studio"], st.studios()[x["studio"]].title
        if inv[k]["state"] == "Not Implemented":
            r.add(f"audit:implemented:{k}", 0, f"{title} 구현 여부", "failed", studios=[k], code="NOT_IMPLEMENTED", reason="Git 저장소만 있고 파일이 없다")
            continue
        r.add(f"audit:implemented:{k}", 0, f"{title} 구현 여부", "passed", studios=[k], actual=f"소스 {inv[k]['source_files']}개")
        g = inv[k]["git"]
        r.add(f"audit:committed:{k}", 0, f"{title} 작업이 Git에 저장됨", "failed" if g["tracked_files"] == 0 else "passed", studios=[k], code="NOT_COMMITTED" if not g["tracked_files"] else "", evidence=g,
              reason=f"소스 {inv[k]['source_files']}개가 하나도 커밋되지 않았다. 되돌릴 수 없고 버전을 가리킬 수 없다" if not g["tracked_files"] else f"커밋되지 않은 파일 {g['uncommitted_files']}개" if g["uncommitted_files"] else "")
        bad = [f for f in x["findings"] if f["rule"] in SERIOUS]
        r.add(f"audit:security:{k}", 0, f"{title} 코드의 위험한 자리", "failed" if bad else "passed", studios=[k], code="RISKY_CODE" if bad else "", reason="; ".join(f"{f['rule']} {f['file']}:{f['line']}" for f in bad[:6]), evidence={"findings": bad[:40], "scanned_lines": x["code_lines"]})
        gaps = [f for f in x["findings"] if f["rule"] not in SERIOUS and f["confidence"] == "high"]
        r.add(f"audit:placeholder:{k}", 0, f"{title} 미완성 코드", "failed" if [f for f in gaps if f["rule"] in ("not-implemented",)] else "passed", studios=[k], code="PLACEHOLDER" if gaps else "", reason="; ".join(f"{f['rule']} {f['file']}:{f['line']}" for f in gaps[:6]), evidence={"counts": x["counts"], "findings": gaps[:40]})
        if packages := audit.licenses(st.studios()[k]):
            odd = [p for p in packages if p["problem"]]
            r.add(f"audit:license:{k}", 0, f"{title} Python 패키지 라이선스", "failed" if odd else "passed", studios=[k], code="LICENSE_UNCLEAR" if odd else "", reason="; ".join(f"{p['name']} {p['version']}: {p['problem']}" for p in odd[:8]), actual=f"패키지 {len(packages)}개", evidence={"packages": packages})
        broken = [y for y in a["skills"] if y["studio"] == k and y["problems"]] + [y for y in a["agents"] if y["studio"] == k and y["problems"]]
        n = Counter("skill" if "skill" in y else "agent" for y in [*a["skills"], *a["agents"]] if y["studio"] == k)
        if n:
            r.add(f"audit:definitions:{k}", 0, f"{title} Agent와 Skill 정의", "failed" if broken else "passed", studios=[k], code="BAD_DEFINITION" if broken else "", reason="; ".join(f"{y['file']}: {', '.join(y['problems'])}" for y in broken[:6]) or f"agent {n['agent']}개, skill {n['skill']}개. 정의 파일만 확인했다", evidence={"broken": broken})
    return a


def mcp(r: Recorder, only: str | None = None) -> None:
    for x in mcpcheck.check_all(only):
        s = st.studios()[x["studio"]]
        r.add(f"mcp:{s.key}", 2, f"{s.title} MCP 서버", x["status"], studios=[s.key], reason=x.get("reason", ""), code="" if x["status"] == "passed" else "MCP_PROBLEM" if x["status"] == "failed" else "NO_MCP", evidence=x, actual=f"도구 {len(x.get('tools', []))}개")
