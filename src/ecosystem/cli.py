"""ecosystem: command line. Exit codes: 0 good, 1 a check failed, 2 wrong input, 3 not found, 4 blocked."""
from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from . import actions, analysis, benchmarks, issues, launcher, repair, report, setup, studios as st
from .util import EcoError


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="ecosystem", description="AI Game Studio 생태계의 상태 확인, 통합 시험, 보고서")
    p.add_argument("--json", action="store_true", help="JSON으로 출력")
    g = p.add_subparsers(dest="group", required=True, metavar="명령")
    w = g.add_parser("setup", help="이 컴퓨터에 모든 Studio를 받고 설치한다. 다시 실행해도 된다")
    w.add_argument("--check", action="store_true", help="아무것도 바꾸지 않고 빠진 것만 본다")
    w.add_argument("--source", help="저장소들이 있는 주소나 폴더. 없으면 이 저장소의 origin 옆")
    w.add_argument("--only", nargs="+", metavar="STUDIO", help="일부만 (Core는 항상 포함)")
    w.add_argument("--install-tools", action="store_true", help="빠진 프로그램을 묻지 않고 winget으로 설치")
    w.add_argument("--update", action="store_true", help="이미 있는 Studio의 새 버전을 받고 다시 설치")
    w.add_argument("--voice", action="store_true", help="음성과 소리 검색 모델도 받는다 (약 560 MB)")
    d = g.add_parser("doctor", help="환경과 모든 Studio의 실제 상태 (약 1분)")
    d.add_argument("--quick", action="store_true", help="Studio를 실행하지 않고 파일만 본다")
    g.add_parser("discover", help="Studio를 찾고 구현 상태를 본다")
    s = g.add_parser("studios", help="Studio 목록과 상태")
    s.add_argument("action", choices=["list", "health", "capabilities"])
    a = g.add_parser("audit", help="정적 감사")
    a.add_argument("what", nargs="?", choices=["all", "agents", "skills", "mcp"], default="all")
    a.add_argument("--studio")
    c = g.add_parser("contracts", help="Studio 사이의 계약 시험")
    c.add_argument("action", choices=["validate"])
    c.add_argument("--studio")
    t = g.add_parser("test", help="시험 실행")
    t.add_argument("suite", nargs="?", choices=actions.SUITES)
    t.add_argument("--studio")
    t.add_argument("--slow", action="store_true", help="게임 엔진과 Blender를 쓰는 오래 걸리는 시험도 실행")
    t.add_argument("--only", nargs="+", metavar="PIPELINE", help="integration에서 이 pipeline만")
    t.add_argument("--id", help="저장된 결과에서 이 시험이 속한 묶음을 다시 실행")
    r = g.add_parser("results", help="가장 최근 시험 결과")
    r.add_argument("--status", choices=["passed", "failed", "blocked"])
    r.add_argument("--prefix", help="예: pipeline:")
    b = g.add_parser("benchmark", help="게임 제작 비교")
    b.add_argument("action", choices=["list", "run", "compare"])
    b.add_argument("--suite")
    b.add_argument("--runs", nargs=2, metavar=("RUN_A", "RUN_B"))
    n = g.add_parser("analyze", help="토큰, 병목, 변경 영향")
    n.add_argument("what", choices=["tokens", "bottlenecks", "impact", "compatibility"])
    n.add_argument("--studio")
    n.add_argument("--days", type=int, default=14)
    i = g.add_parser("issues", help="통합 문제")
    i.add_argument("action", choices=["list", "show"])
    i.add_argument("issue_id", nargs="?")
    i.add_argument("--all", action="store_true", help="해결된 것도 보여준다")
    f = g.add_parser("repair", help="수정 제안을 사본에서 시험 (원본은 바꾸지 않는다)")
    f.add_argument("action", choices=["list", "try"])
    f.add_argument("issue_id", nargs="?")
    g.add_parser("readiness", help="준비 점수와 근거")
    v = g.add_parser("release", help="검증한 버전 조합 기록")
    v.add_argument("action", choices=["validate"])
    v.add_argument("--version", required=True)
    o = g.add_parser("report", help="보고서")
    o.add_argument("action", choices=["generate"])
    for name, text in (("start", "Core(필요하면 Orchestrator도) 시작"), ("stop", "이 도구가 시작한 것만 종료"), ("restart", "종료하고 다시 시작")):
        x = g.add_parser(name, help=text)
        x.add_argument("services", nargs="*", help="core, orchestrator")
        if name != "stop":
            x.add_argument("--open", action="store_true", help="Core 대시보드를 브라우저로 연다")
    g.add_parser("services", help="실행 중인 서비스")
    g.add_parser("mcp", help="MCP 서버 (stdio)")
    return p


def dispatch(a: argparse.Namespace) -> tuple[Any, int]:
    g = a.group
    if g == "setup":
        ask = (lambda q: input(q).strip().lower() == "y") if sys.stdin.isatty() and not a.json else None
        d = setup.setup(a.check, a.source, a.only, a.install_tools, a.update, ["voice"] if a.voice else [], ask)
        if not (a.json or a.check):                                          # the steps were printed while they ran
            return {"폴더": d["folder"], "결과": "설치가 끝났다" if d["ok"] else "실패한 단계가 있다. 고친 뒤 다시 실행하면 이어서 한다", "남은 일": d["todo"]}, 0 if d["ok"] else 1
        return d, 0 if d["ok"] else 1
    if g == "doctor":
        d = actions.doctor(not a.quick)
        return d, 0 if d["ok"] else 1
    if g == "discover" or (g == "studios" and a.action == "list"):
        return st.inventory(), 0
    if g == "studios":
        if a.action == "capabilities":
            return analysis.capability_matrix(), 0
        d = actions.doctor()["studios"]
        return d, 0 if all(x["status"] == "Healthy" for x in d) else 1
    if g == "audit":
        if a.what == "mcp":
            return _tested(actions.run_tests("mcp", a.studio))
        d = actions.audit_studio(a.studio)
        return (d[a.what] if a.what in ("agents", "skills") else d), 0
    if g == "contracts":
        return _tested(actions.run_tests("contract", a.studio))
    if g == "test":
        if a.id:
            kind = a.id.split(":")[0]
            suite = {"audit": "static", "unit": "unit", "mcp": "mcp", "smoke": "smoke", "contract": "contract", "handoff": "contract", "pipeline": "integration", "reliability": "reliability", "e2e": "e2e"}.get(kind)
            if not suite:
                raise EcoError("UNKNOWN_TEST", f"'{a.id}' 시험은 없다", 3)
            tail = a.id.split(":")[-1].split(".")[0]
            studio = tail if kind in ("audit", "unit", "mcp", "smoke", "contract") and tail in st.studios() else None
            return _tested(actions.run_tests(suite, studio, True, [tail] if kind == "pipeline" else None))
        if not a.suite:
            raise EcoError("MISSING_SUITE", "시험 묶음이나 --id가 필요하다")
        return _tested(actions.run_tests(a.suite, a.studio, a.slow or bool(a.only), a.only))
    if g == "results":
        return actions.results(a.status, a.prefix), 0
    if g == "benchmark":
        if a.action == "list":
            return benchmarks.listing(), 0
        if a.action == "compare":
            if not a.runs:
                raise EcoError("MISSING_RUNS", "--runs RUN_A RUN_B가 필요하다")
            return actions.compare(*a.runs), 0
        if not a.suite:
            raise EcoError("MISSING_SUITE", "--suite가 필요하다")
        return _tested(actions.benchmark(a.suite))
    if g == "analyze":
        return {"tokens": lambda: analysis.tokens(a.days), "bottlenecks": analysis.bottlenecks, "impact": lambda: analysis.impact(a.studio), "compatibility": analysis.compatibility}[a.what](), 0
    if g == "issues":
        if a.action == "show":
            return issues.get(a.issue_id or ""), 0
        return [i for i in issues.all_issues() if a.all or i["status"] != "Verified"], 0
    if g == "repair":
        if a.action == "list":
            return repair.proposals(), 0
        d = repair.try_fix(a.issue_id or "")
        return d, 0 if d["works_on_copy"] else 1
    if g == "readiness":
        return analysis.readiness(), 0
    if g == "release":
        d = report.release(a.version)
        return d, 0 if d["verified"] else 1
    if g == "report":
        return report.generate(), 0
    if g == "services":
        return launcher.status(), 0
    if g == "restart":
        launcher.stop(a.services or None)
    return (launcher.stop(a.services or None) if g == "stop" else launcher.start(a.services or None, open_browser=a.open)), 0


def _tested(d: dict[str, Any]) -> tuple[dict[str, Any], int]:
    n = d["summary"]
    return d, 1 if n["failed"] else 4 if n["blocked"] else 0


def show(x: Any, depth: int = 0) -> None:
    """Plain text for people: one line for each entry of a list, name and value otherwise."""
    pad = "  " * depth
    if isinstance(x, list):
        for y in x:
            if isinstance(y, dict):
                flat = [str(v) for v in y.values() if isinstance(v, (str, int, float, bool)) and v != ""]
                print(pad + "  ".join(" ".join(v.split())[:110] for v in flat[:7]))
            else:
                print(pad + str(y))
    elif isinstance(x, dict):
        for k, v in x.items():
            if isinstance(v, (dict, list)) and v:
                print(f"{pad}{k}:")
                show(v, depth + 1)
            else:
                print(f"{pad}{k}: {v}")
    else:
        print(pad + str(x))


def main(argv: list[str] | None = None) -> int:
    for f in (sys.stdout, sys.stderr):
        f.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--json" in argv:                                                     # accepted anywhere
        argv = ["--json", *(x for x in argv if x != "--json")]
    a = parser().parse_args(argv)
    if a.group == "mcp":
        from . import mcp_server
        mcp_server.server.run("stdio")
        return 0
    try:
        out, code = dispatch(a)
    except EcoError as e:
        out, code = {"error": {"code": e.code, "message": e.message, **e.details}}, e.exit_code
    if a.json:
        print(json.dumps(out, ensure_ascii=False, indent=1, default=str))
    elif "error" in out:
        print(f"{out['error']['code']}: {out['error']['message']}", file=sys.stderr)
    else:
        show(out)
    return code


def entrypoint() -> None:
    sys.exit(main())


if __name__ == "__main__":
    entrypoint()
