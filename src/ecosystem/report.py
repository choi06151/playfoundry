"""Reports from recorded results: JSON, Markdown, HTML and JUnit. A report never contains a number that no test produced."""
from __future__ import annotations

import html
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path
from typing import Any

from . import analysis, benchmarks, issues, studios as st
from .harness import latest
from .util import REPORTS, WORKSPACE, now, read_json, write_json, write_text

LEVELS = {0: "정적 감사", 1: "단위 시험", 2: "Smoke, MCP", 3: "계약", 4: "Studio 연결", 5: "End-to-End", 6: "게임 제작 Benchmark", 7: "장애 대응", 8: "회귀"}
WORD = {"passed": "통과", "failed": "실패", "blocked": "막힘"}


def collect() -> dict[str, Any]:
    audit = WORKSPACE / "audit.json"
    tests = latest()
    return {"generated_at": now(), "inventory": st.inventory(), "readiness": analysis.readiness(), "capabilities": analysis.capability_matrix(), "compatibility": analysis.compatibility(), "issues": issues.all_issues(), "tests": sorted(tests.values(), key=lambda r: (r["level"], r["test_id"])),
            "benchmarks": benchmarks.listing(), "tokens": analysis.tokens(), "bottlenecks": analysis.bottlenecks(), "audit": read_json(audit) if audit.is_file() else None}


def _table(head: list[str], rows: list[list[Any]]) -> str:
    def cell(x: Any) -> str:
        return ("" if x is None else str(x)).replace("|", "\\|").replace("\n", " ")
    return "\n".join(["| " + " | ".join(head) + " |", "|" + "---|" * len(head), *("| " + " | ".join(cell(c) for c in r) + " |" for r in rows)])


def _short(text: str, n: int = 160) -> str:
    t = " ".join(text.split())
    return t if len(t) <= n else t[:n - 1] + "…"


def sections(d: dict[str, Any]) -> list[tuple[str, str, list[str], list[list[Any]]]]:
    """(title, sentence, columns, rows): the same content for Markdown and HTML."""
    r = d["readiness"]
    counts = defaultdict(lambda: defaultdict(int))
    for t in d["tests"]:
        counts[t["level"]][t["status"]] += 1
    caps = defaultdict(lambda: defaultdict(int))
    for c in d["capabilities"]:
        caps[c["studio"]][c["verification"]] += 1
    kinds = ["Verified", "Contract Verified", "Needs Human Review", "Failed", "Implemented but Untested", "Not Implemented"]
    open_ = [i for i in d["issues"] if i["status"] != "Verified"]
    title = {k: s.title for k, s in st.studios().items()}
    return [
        ("준비 점수", f"{r['score']}점 / 100점. {r['note']}. 이전 소스에서 나온 잠정 결과 {r['provisional_results']}개.", ["항목", "배점", "달성", "점수", "근거"], [[c["category"], c["weight"], f"{c['share']:.0%}", c["points"], c["basis"]] for c in r["categories"]]),
        ("Hard Fail", "점수와 별개로 해결해야 한다.", ["내용"], [[x] for x in r["hard_fails"]]),
        ("시험 결과", "막힘은 조건이 안 돼서 실행하지 못한 것이며 성공이 아니다.", ["단계", "내용", "통과", "실패", "막힘"], [[k, LEVELS[k], v["passed"], v["failed"], v["blocked"]] for k, v in sorted(counts.items())]),
        ("Studio", "", ["Studio", "상태", "소스 파일", "커밋된 파일", "브랜치", "지금 개발 중"], [[x["title"], x["state"], x.get("source_files"), x.get("git", {}).get("tracked_files"), x.get("git", {}).get("branch"), "예" if x.get("activity", {}).get("active") else "아니오"] for x in d["inventory"]]),
        ("기능", "Verified는 스모크 시험이나 Studio 연결 시험에서 실제로 실행해 결과를 확인한 것, Contract Verified는 Studio의 계약 시험에서 실행된 것이다.", ["Studio", *kinds], [[title[k], *(v[x] for x in kinds)] for k, v in sorted(caps.items())]),
        ("Studio 사이의 연결", "", ["보내는 쪽", "받는 쪽", "판정", "근거"], [[x["from"], x["to"], x["state"], _short(x["note"])] for x in d["compatibility"]["pairs"]]),
        ("해결할 문제", f"{len(open_)}개. 자세한 내용은 `ecosystem issues show <ID>`.", ["ID", "심각도", "문제", "상태"], [[i["issue_id"], i["severity"], i["title"], i["status"]] for i in open_]),
        ("실패하거나 막힌 시험", "", ["시험", "결과", "이유"], [[t["test_id"], WORD[t["status"]], _short(t["failure_reason"])] for t in d["tests"] if t["status"] != "passed"]),
        ("Benchmark", "게임 제작 Benchmark는 아직 실행하지 않았다. 측정값이 없다.", ["게임", "결과", "막는 조건"], [[b["title"], b["last_result"], _short("; ".join(b["blockers"]), 400)] for b in d["benchmarks"]["suites"]]),
        ("Studio 개발에 쓴 토큰", d["tokens"]["note"] + f". 최근 {d['tokens']['days']}일.", ["폴더", "응답", "출력", "cache 쓰기", "cache 읽기", "입력"], [[k, f"{v['answers']:,}", f"{v['output']:,}", f"{v['cache_write']:,}", f"{v['cache_read']:,}", f"{v['input']:,}"] for k, v in d["tokens"]["studios"].items()]),
        ("설치된 도구", "", ["도구", "버전"], [[k, v or "없음"] for k, v in d["compatibility"]["tools"].items()]),
    ]


def markdown(d: dict[str, Any]) -> str:
    out = [f"# 생태계 검증 보고서\n\n만든 시각 {d['generated_at']}. 모든 값은 `Workspace/latest.json`의 실제 실행 결과에서 나왔다.\n"]
    for title, text, head, rows in sections(d):
        out.append(f"## {title}\n\n" + (text + "\n\n" if text else "") + (_table(head, rows) if rows else "없음") + "\n")
    return "\n".join(out)


def page(d: dict[str, Any]) -> str:
    e = html.escape
    body = []
    for title, text, head, rows in sections(d):
        def td(x: Any) -> str:
            v = "" if x is None else str(x)
            cls = {"통과": "ok", "실패": "bad", "막힘": "wait", "Verified Compatible": "ok", "Incompatible": "bad", "P0": "bad", "P1": "bad"}.get(v, "")
            return f'<td class="{cls}">{e(v)}</td>'
        table = f'<div class="t"><table><thead><tr>{"".join(f"<th>{e(h)}</th>" for h in head)}</tr></thead><tbody>{"".join("<tr>" + "".join(td(c) for c in r) + "</tr>" for r in rows)}</tbody></table></div>' if rows else "<p>없음</p>"
        body.append(f"<section><h2>{e(title)}</h2>{f'<p>{e(text)}</p>' if text else ''}{table}</section>")
    return f"""<!DOCTYPE html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>생태계 검증 보고서</title><style>
:root{{color-scheme:light dark;--fg:light-dark(#1c2126,#e4e7ea);--bg:light-dark(#fff,#15181b);--line:light-dark(#d9dee3,#33393f);--dim:light-dark(#5b6670,#9aa4ad);--ok:light-dark(#176b3a,#6fcf97);--bad:light-dark(#a3271f,#f28b82);--wait:light-dark(#7a5200,#e6b45c)}}
body{{font:15px/1.6 "Pretendard","Malgun Gothic",system-ui,sans-serif;color:var(--fg);background:var(--bg);max-width:1100px;margin:0 auto;padding:32px 20px}}h1{{font-size:26px;margin:0}}h2{{font-size:18px;margin:36px 0 6px}}p{{color:var(--dim);margin:0 0 10px;max-width:75ch}}
.t{{overflow-x:auto}}table{{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}}th,td{{text-align:left;vertical-align:top;padding:6px 14px 6px 0;border-bottom:1px solid var(--line);overflow-wrap:break-word;min-width:4.5em}}th{{font-weight:600;color:var(--dim);white-space:nowrap}}.ok{{color:var(--ok)}}.bad{{color:var(--bad)}}.wait{{color:var(--wait)}}
</style><h1>생태계 검증 보고서</h1><p>만든 시각 {e(d['generated_at'])}</p>{''.join(body)}</html>"""


def junit(d: dict[str, Any]) -> str:
    root = ET.Element("testsuites", name="ecosystem")
    for level in sorted({t["level"] for t in d["tests"]}):
        rows = [t for t in d["tests"] if t["level"] == level]
        suite = ET.SubElement(root, "testsuite", name=f"level {level}: {LEVELS[level]}", tests=str(len(rows)), failures=str(sum(t["status"] == "failed" for t in rows)), skipped=str(sum(t["status"] == "blocked" for t in rows)))
        for t in rows:
            case = ET.SubElement(suite, "testcase", classname=f"level{level}", name=t["test_id"], time=str(t["duration_seconds"]))
            if t["status"] != "passed":
                ET.SubElement(case, "failure" if t["status"] == "failed" else "skipped", message=t["failure_code"]).text = "".join(c for c in t["failure_reason"] if c.isprintable() or c == "\n")
    return ET.tostring(root, encoding="unicode", xml_declaration=True)


def generate() -> dict[str, Any]:
    d = collect()
    files = [write_json(REPORTS / "ecosystem.json", {k: v for k, v in d.items() if k != "audit"}), write_text(REPORTS / "ecosystem.md", markdown(d)), write_text(REPORTS / "ecosystem.html", page(d)), write_text(REPORTS / "junit.xml", junit(d))]
    if d["audit"]:
        files.append(write_json(REPORTS / "audit.json", d["audit"]))
    return {"files": [str(f) for f in files], "score": d["readiness"]["score"], "tests": d["readiness"]["tests"], "open_issues": sum(i["status"] != "Verified" for i in d["issues"])}


def release(version: str) -> dict[str, Any]:
    """The combination that was tested. 'verified' only when nothing it depends on failed, is provisional or lacks a commit."""
    from .util import EcoError
    import re
    if not re.fullmatch(r"\d+\.\d+\.\d+(-[\w.]+)?", version):
        raise EcoError("BAD_VERSION", "버전은 1.2.3 또는 1.2.3-rc.1 형식이다")
    ready, tests = analysis.readiness(), latest()
    rows, why = {}, []
    for k, s in st.studios().items():
        if not s.root or not st.source_files(s.root):
            why.append(f"{s.title}: 구현되지 않았다")
            continue
        g, fp = st.git_state(s.root), st.fingerprint(s.root)
        rows[k] = {"commit": g["commit"], "clean": g["uncommitted_files"] == 0, "fingerprint": fp, "tested_fingerprints": sorted({r["sources"][k] for r in tests.values() if k in r["sources"]})}
        if g["uncommitted_files"]:
            why.append(f"{s.title}: 커밋되지 않은 파일 {g['uncommitted_files']}개. 이 상태를 다시 만들 수 없다")
    by = {name: {s: sum(r["status"] == s for t, r in tests.items() if t.startswith(p)) for s in ("passed", "failed", "blocked")} for name, p in {"contract_tests": ("contract:", "handoff:"), "integration_tests": "pipeline:", "end_to_end_tests": "e2e:", "reliability_tests": "reliability:", "benchmarks": "benchmark:"}.items()}
    why += [f"{n}: 실패 {v['failed']}개, 막힘 {v['blocked']}개" for n, v in by.items() if v["failed"] or v["blocked"]]
    f: Path = st.ROOT / "Release" / f"{version}.json"
    if f.exists():
        raise EcoError("RELEASE_EXISTS", f"{version} 기록이 이미 있다. 기록은 고치지 않는다")
    doc = {"ecosystem_release": {"version": version, "created_at": now(), "verified": not why, "not_verified_because": why, "studios": rows, "validation": by, "readiness": ready["score"], "known_issues": ready["critical_issues"], "rollback": "Studio별 commit으로 되돌린다. clean이 false인 Studio는 되돌릴 commit이 없다"}}
    write_json(f, doc)
    return doc["ecosystem_release"] | {"file": str(f)}
