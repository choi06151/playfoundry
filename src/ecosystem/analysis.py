"""Answers that are derived from recorded results: capability matrix, compatibility, readiness, impact of a change, token use.
Nothing here runs a test, and nothing is counted as working without a passed result."""
from __future__ import annotations

import json
import os
import re
import shutil
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

from . import studios as st
from .harness import latest
from .util import WORKSPACE, read_json, run

REGISTRY = WORKSPACE / "capabilities.json"


def save_registry(caps: list[dict[str, Any]]) -> None:
    from .util import now, write_json
    keep = ("id", "studio_id", "description", "input_schema", "output_schema", "requires", "requirements", "engines", "platforms", "estimated_cost", "estimated_duration_seconds", "approval_policy", "side_effects", "produces", "input_artifacts", "implementation_status", "version")
    write_json(REGISTRY, {"at": now(), "capabilities": [{k: c[k] for k in keep if k in c} for c in caps]})


# --- capability matrix -------------------------------------------------------------------------------------------------

def _proof() -> dict[str, list[dict[str, Any]]]:
    """capability -> results in which this very capability ran."""
    out: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in latest().values():
        tid, ev = r["test_id"], r["evidence"]
        if tid.startswith("smoke:"):
            out[r["title"].split(" ")[0]].append(r)
        elif tid.startswith("contract:"):
            for c in ev.get("verified_capabilities", []):
                out[c].append(r | {"status": "passed", "via": "contract"})
        elif tid.startswith("pipeline:"):
            for n in ev.get("nodes", {}).values():                           # a finished step proves its own capability, even when a later step fails
                if n.get("capability") and n["status"] == "Completed" and not any(a["problems"] for a in n.get("artifacts", [])):
                    out[n["capability"]].append(r | {"status": "passed"})
    return out


def capability_matrix() -> list[dict[str, Any]]:
    if not REGISTRY.is_file():
        return []
    owner, proof = {s.core_id: k for k, s in st.studios().items()}, _proof()
    rows = []
    for c in read_json(REGISTRY)["capabilities"]:
        if c["studio_id"] not in owner:
            continue
        hits = proof.get(c["id"], [])
        good, bad = [h for h in hits if h["status"] == "passed"], [h for h in hits if h["status"] == "failed" and h["test_id"].startswith("smoke:")]
        real = [h for h in good if not h["is_mock"]]
        status = "Needs Human Review" if any(h["test_id"].startswith("smoke:") and "NeedsReview" in h["actual"] for h in real) else "Partially Verified" if bad and real else "Failed" if bad else \
            "Verified" if any(h["test_id"].startswith(("smoke:", "pipeline:")) for h in real) else "Contract Verified" if real else "Mock Verified" if good else "Implemented but Untested"
        if c.get("implementation_status") not in (None, "implemented"):
            status = "Not Implemented" if not real else status
        rows.append({"studio": owner[c["studio_id"]], "capability": c["id"], "verification": status, "tests": sorted({h["test_id"] for h in hits}), "provisional": any(h.get("provisional") for h in good), "seconds": max((h["duration_seconds"] for h in real if h["test_id"].startswith("smoke:")), default=None),
                     "approval": c.get("approval_policy"), "estimated_cost": c.get("estimated_cost"), "produces": c.get("produces", []), "takes": [a["role"] for a in c.get("input_artifacts", [])], "description": c.get("description", "")})
    return sorted(rows, key=lambda x: (x["studio"], x["capability"]))


# --- compatibility -----------------------------------------------------------------------------------------------------

def tools() -> dict[str, str | None]:
    """Installed programs that the studios use. Only asks for versions."""
    def v(cmd: list[str], pattern: str = r"(\d+\.\d+[\w.\-]*)") -> str | None:
        exe = shutil.which(cmd[0]) or (cmd[0] if Path(cmd[0]).is_file() else None)
        if not exe:
            return None
        r = run([exe, *cmd[1:]], timeout=30)
        m = re.search(pattern, r["stdout"] + r["stderr"])
        return m.group(1) if m else "설치됨 (버전 모름)"
    pf = Path(os.environ.get("ProgramFiles", "C:/Program Files"))
    unity = sorted(p.parent.parent.name for p in (pf / "Unity/Hub/Editor").glob("*/Editor/Unity.exe"))
    unreal = sorted(p.name for p in (pf / "Epic Games").glob("UE_*") if (p / "Engine/Binaries").is_dir())
    blender = sorted((pf / "Blender Foundation").glob("Blender */blender.exe"))
    return {"python": v(["python", "--version"]), "node": v(["node", "--version"]), "dotnet": v(["dotnet", "--version"]), "git": v(["git", "--version"]), "uv": v(["uv", "--version"]), "ffmpeg": v(["ffmpeg", "-version"], r"version (\S+)"), "docker": v(["docker", "--version"]), "java": v(["java", "-version"]),
            "claude": v(["claude", "--version"]), "codex": v(["codex", "--version"]), "blender": v([str(blender[-1]), "--version"]) if blender else None, "unity": ", ".join(unity) or None, "unreal": ", ".join(unreal) or None, "aseprite": v(["aseprite", "--version"])}


def compatibility() -> dict[str, Any]:
    """Pairs of studios, judged by real handoffs and pipelines on the sources that are there now."""
    pairs: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for r in latest().values():
        if r["test_id"].startswith("handoff:"):
            a, b = r["studios"][:2]
            pairs[a, b].append(r)
        elif r["test_id"].startswith("pipeline:"):
            for c in r["evidence"].get("covers", []):                         # what the pipeline declares: two studios of one pipeline need not hand anything over
                a, b = c.split(">")
                pairs[a, b].append(r)
    out = []
    for (a, b), rs in sorted(pairs.items()):
        ran = [r for r in rs if r["test_id"].startswith("pipeline:")]
        good, direct = [r for r in ran if r["status"] == "passed"], [r for r in rs if r["test_id"].startswith("handoff:")]
        bridged = [r for r in good if r["evidence"].get("uses_bridge")]
        state = "Unknown" if all(r["status"] == "blocked" for r in rs) else "Verified Compatible" if good and len(bridged) < len(good) and all(r["status"] == "passed" for r in direct) else \
            "Partially Compatible" if good or any(r["status"] == "passed" for r in rs) else "Incompatible"
        note = "실제 실행으로 확인" if state == "Verified Compatible" else "변환(bridge)이나 입력 값 복사가 있어야 이어진다" if good else "type만 맞고 실제 실행은 확인하지 않았다" if state == "Partially Compatible" else "; ".join(r["failure_reason"] for r in rs if r["status"] != "passed")[:300]
        out.append({"from": a, "to": b, "state": state, "note": note, "provisional": any(r.get("provisional") for r in rs), "tests": [r["test_id"] for r in rs]})
    return {"pairs": out, "tools": tools(), "sources": {k: {"fingerprint": st.fingerprint(s.root), "commit": st.git_state(s.root)["commit"]} for k, s in st.studios().items() if s.root}}


# --- readiness ---------------------------------------------------------------------------------------------------------

def readiness() -> dict[str, Any]:
    """Weights of the specification, section 50. Every category is passed / planned: blocked, failed and never run all count as zero."""
    from . import issues
    from .benchmarks import suites
    seen = latest()

    def pick(*prefix: str) -> list[dict[str, Any]]:
        return [r for t, r in seen.items() if t.startswith(prefix)]

    def share(rs: list[dict[str, Any]]) -> float:
        return sum(r["status"] == "passed" and not r["is_mock"] for r in rs) / len(rs) if rs else 0.0
    matrix = capability_matrix()
    proven = [c for c in matrix if c["verification"] in ("Verified", "Contract Verified", "Needs Human Review")]
    studios = [k for k in st.studios() if k not in ("core", "orchestrator")]
    per = {k: (sum(c["studio"] == k for c in proven) / n if (n := sum(c["studio"] == k for c in matrix)) else 0.0) for k in studios}   # a studio without capabilities counts as zero
    core = [r for t, r in seen.items() if t in ("unit:core", "mcp:core", "unit:orchestrator", "mcp:orchestrator", "e2e:orchestrator") or t.startswith("reliability:")]
    e2e = pick("e2e:")
    games = [f"benchmark:{b['id']}" for b in suites()]
    e2e_all = len(e2e) + len(games)
    sec = pick("audit:security:")
    rep = pick("audit:committed:", "audit:definitions:", "unit:")
    rows = [("Core Functionality", 20, share(core), f"Core와 Orchestrator의 시험 {len(core)}개"), ("Studio Capability Verification", 20, sum(per.values()) / len(per), f"실행으로 확인한 기능 {len(proven)}/{len(matrix)}, Studio마다 같은 비중"),
            ("Cross-Studio Integration", 20, share(pick("handoff:", "pipeline:")), f"전달과 Pipeline {len(pick('handoff:', 'pipeline:'))}개"), ("End-to-End Production", 20, (sum(r["status"] == "passed" for r in e2e) + sum(seen.get(g, {}).get("status") == "passed" for g in games)) / e2e_all if e2e_all else 0, f"E2E {len(e2e)}개와 Benchmark 게임 {len(games)}개"),
            ("Reliability", 10, share(pick("reliability:")), f"장애 시험 {len(pick('reliability:'))}개"), ("Security & License", 5, share(sec) / 2 + share(pick("audit:license:")) / 4, f"정적 보안 검사 {len(sec)}개, 패키지 라이선스 {len(pick('audit:license:'))}개. 게임 에셋의 라이선스는 검증하지 않아 1/4을 0으로 둔다"), ("Documentation & Reproducibility", 5, share(rep), f"커밋, 정의 파일, 자체 시험 {len(rep)}개")]
    done = [r for r in seen.values()]
    count = {k: sum(r["status"] == k for r in done) for k in ("passed", "failed", "blocked")}
    all_issues = issues.all_issues() if issues.FILE.is_file() else []
    hard = [f"{r['title']}: {r['failure_reason'][:200]}" for t, r in seen.items() if r["status"] == "failed" and (t.startswith("audit:security:") or t in ("unit:core", "mcp:core"))]
    if not any(seen.get(g, {}).get("status") == "passed" for g in games):
        kit = seen.get("pipeline:kit-game-marketing", {}).get("status") == "passed"
        hard.append("기획부터 빌드까지 만든 게임이 없다" + (". Starter Kit를 그대로 쓴 게임의 빌드와 촬영만 확인했다" if kit else ""))
    return {"score": round(sum(w * v for _, w, v, _ in rows), 1), "categories": [{"category": n, "weight": w, "share": round(v, 3), "points": round(w * v, 1), "basis": b} for n, w, v, b in rows], "hard_fails": hard, "per_studio": {k: round(v, 3) for k, v in per.items()},
            "verified_coverage": f"{len(proven)}/{len(matrix)}", "pending": sum(c["verification"] == "Implemented but Untested" for c in matrix), "tests": count, "provisional_results": sum(bool(r.get("provisional")) for r in done), "critical_issues": [i["issue_id"] for i in all_issues if i["severity"] in ("P0", "P1") and i["status"] != "Verified"],
            "evidence_count": sum(len(r["evidence"].get("artifacts", [])) + sum(len(n.get("artifacts", [])) for n in (r["evidence"].get("nodes") or {}).values()) + len(r["evidence"].get("files", [])) for r in done), "note": "점수 하나로 품질을 판단하지 않는다. 막힌 시험과 실행하지 않은 시험은 0으로 센다"}


# --- impact of a change ------------------------------------------------------------------------------------------------

def impact(only: str | None = None) -> dict[str, Any]:
    """Tests whose evidence no longer matches the sources, in the order in which they should run again."""
    now_ = {k: st.fingerprint(s.root) for k, s in st.studios().items() if s.root}
    stale, changed = [], defaultdict(set)
    for t, r in latest().items():
        moved = [k for k, fp in r["sources"].items() if now_.get(k) != fp and (not only or k == only)]
        for k in moved:
            changed[k].add(r["sources"][k])
        if moved and r["status"] != "blocked" or (r["status"] == "blocked" and any(k in changed for k in r["studios"])):
            stale.append({"test_id": t, "level": r["level"], "because": moved, "last_status": r["status"]})
    return {"changed_studios": {k: {"tested": sorted(v), "now": now_.get(k)} for k, v in changed.items()}, "rerun": sorted(stale, key=lambda x: (x["level"], x["test_id"])), "unaffected": len(latest()) - len(stale)}


# --- tokens ------------------------------------------------------------------------------------------------------------

def tokens(days: int = 14) -> dict[str, Any]:
    """Token use from the session logs of Claude Code on this computer, for the studios' folders only. Reads counters, never text."""
    base = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "projects"
    roots = {str(s.root).lower(): k for k, s in st.studios().items() if s.root} | {str(st.ROOT).lower(): "ecosystem"}
    folders = {re.sub(r"[^A-Za-z0-9]", "-", r) for r in roots}
    since = datetime.now().timestamp() - days * 86400
    answers: dict[str, tuple[str, dict[str, Any]]] = {}
    for folder in base.iterdir() if base.is_dir() else []:
        if folder.name.lower() not in folders:                               # different folders can share one name here, so 'cwd' in the log decides
            continue
        for f in folder.rglob("*.jsonl"):
            if f.stat().st_mtime < since:
                continue
            for ln in f.open(encoding="utf-8", errors="replace"):
                if '"usage"' not in ln:
                    continue
                try:
                    d = json.loads(ln)
                except ValueError:
                    continue
                m, cwd = d.get("message"), str(d.get("cwd") or "").lower()
                key = next((k for r, k in roots.items() if cwd == r or cwd.startswith(r + os.sep)), None)
                if key and isinstance(m, dict) and m.get("usage") and m.get("id") and m.get("model") != "<synthetic>":
                    answers[m["id"]] = (key, m)                              # one answer is logged once for each content block
    rows: dict[str, dict[str, Any]] = {}
    for key, m in answers.values():
        r = rows.setdefault(key, {"answers": 0, "input": 0, "cache_write": 0, "cache_read": 0, "output": 0, "models": {}})
        r["answers"] += 1
        for name, field in (("input", "input_tokens"), ("cache_write", "cache_creation_input_tokens"), ("cache_read", "cache_read_input_tokens"), ("output", "output_tokens")):
            r[name] += m["usage"].get(field) or 0
        r["models"][m.get("model", "?")] = r["models"].get(m.get("model", "?"), 0) + 1
    return {"days": days, "studios": dict(sorted(rows.items(), key=lambda x: -x[1]["output"])), "note": "이 컴퓨터의 Claude Code 기록에서 사용량 숫자만 더했다. Studio를 개발하며 쓴 양이고 게임 제작에 쓴 양이 아니다. 다른 도구(Codex 등)와 다른 프로필의 사용량, 비용은 들어 있지 않다"}


def bottlenecks() -> list[dict[str, Any]]:
    """Where the measured time went, per capability and test."""
    rows = [{"test_id": t, "seconds": r["duration_seconds"], "status": r["status"]} for t, r in latest().items() if r["duration_seconds"]]
    return sorted(rows, key=lambda x: -x["seconds"])[:20]
