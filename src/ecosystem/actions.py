"""What a user or an agent can ask for. The command line and the MCP server both call these functions, so they answer the same."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import psutil

from . import analysis, audit, benchmarks, checks, e2e, harness, issues, reliability, studios as st
from .core import Core, engine_room, free_mb
from .util import ROOT, WORKSPACE, EcoError, now, read_json, write_json

SUITES = ("static", "unit", "smoke", "mcp", "contract", "integration", "e2e", "reliability", "regression")
RUNS = WORKSPACE / "jobs"


def check_studio(key: str | None) -> None:
    if key:
        st.get(key)


# --- running tests -----------------------------------------------------------------------------------------------------

def run_tests(suite: str, studio: str | None = None, slow: bool = False, test_ids: list[str] | None = None) -> dict[str, Any]:
    """Runs in this process and may take minutes."""
    if suite not in SUITES:
        raise EcoError("UNKNOWN_SUITE", f"'{suite}' 시험 묶음은 없다. 가능한 값: {', '.join(SUITES)}", 3)
    check_studio(studio)
    only = {studio} if studio else None
    if suite == "regression":
        return regression(studio, slow)
    if suite in ("static", "unit", "mcp"):
        r = harness.Recorder(suite)
        if suite == "static":
            a = checks.static(r, studio)
            if not studio:
                write_json(WORKSPACE / "audit.json", {"at": now(), **a})
        elif suite == "unit":
            harness.unit(r, only)
        else:
            checks.mcp(r, studio)
        return _finish(r)
    s = harness.Session(suite)
    analysis.save_registry(list(s.caps.values()))
    if suite == "smoke":
        harness.smoke(s, only)
    elif suite == "contract":
        harness.contracts(s, only)
    elif suite == "integration":
        harness.integration(s, slow, set(test_ids) if test_ids else only)
    elif suite == "e2e":
        e2e.run_all(s)
    else:
        reliability.run_all(s)
    return _finish(s)


def _finish(r: harness.Recorder) -> dict[str, Any]:
    d = r.finish()
    rows = [{"test_id": x["test_id"], "status": x["status"], "actual": x["actual"], "reason": x["failure_reason"], "note": x["note"], "seconds": x["duration_seconds"], "provisional": x["provisional"]} for x in d["results"]]
    if not rows:
        raise EcoError("NOTHING_TO_TEST", "고른 조건에 맞는 시험이 없다. 성공으로 보지 않는다", 4)
    return {"run_id": d["run_id"], "summary": d["summary"], "results": rows, "report": str(harness.RUNS / d["run_id"] / "results.json")}


def regression(studio: str | None = None, slow: bool = False) -> dict[str, Any]:
    """Run again only what a change of the sources made doubtful."""
    plan = analysis.impact(studio)["rerun"]
    if not plan:
        return {"run_id": None, "summary": {"passed": 0, "failed": 0, "blocked": 0}, "results": [], "note": "마지막 시험 뒤로 바뀐 소스가 없다. 다시 돌릴 시험이 없다"}
    groups = {"audit": "static", "unit": "unit", "mcp": "mcp", "smoke": "smoke", "contract": "contract", "handoff": "contract", "pipeline": "integration", "reliability": "reliability", "e2e": "e2e"}
    wanted: dict[str, set[str]] = {}
    for x in plan:
        if x["test_id"].split(":")[0] in groups:
            wanted.setdefault(groups[x["test_id"].split(":")[0]], set()).update(x["because"])
    before, out = {t: r["status"] for t, r in harness.latest().items()}, {"summary": {"passed": 0, "failed": 0, "blocked": 0}, "results": [], "runs": []}
    for suite in [x for x in SUITES if x in wanted]:
        keys = [studio] if studio else sorted(wanted[suite]) if suite in ("static", "unit", "mcp", "smoke") else [None]
        for k in keys:
            try:
                r = run_tests(suite, k, slow)
            except EcoError as e:
                if e.code != "NOTHING_TO_TEST":
                    raise
                continue
            out["runs"].append(r["run_id"])
            out["results"] += r["results"]
            for a, n in r["summary"].items():
                out["summary"][a] += n
    out["changed"] = [{"test_id": x["test_id"], "before": before.get(x["test_id"]), "after": x["status"]} for x in out["results"] if before.get(x["test_id"]) != x["status"]]
    return out


def start_job(args: list[str]) -> dict[str, Any]:
    """The same command in its own process, for callers that cannot wait. Only one at a time: the tests share one Core home."""
    for f in RUNS.glob("*.json"):
        if read_json(f)["status"] == "running" and job_status(f.stem)["status"] == "running":
            raise EcoError("BUSY", f"시험 {f.stem}이 아직 실행 중이다", 4)
    job = f"{now().replace(':', '').replace('-', '')[:15]}-{args[-1].strip('-') if args else 'run'}"
    out = RUNS / f"{job}.out"
    RUNS.mkdir(parents=True, exist_ok=True)
    flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    with out.open("wb") as f:
        p = subprocess.Popen([sys.executable, "-X", "utf8", "-m", "ecosystem.cli", "--json", *args], cwd=ROOT, stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT, creationflags=flags, start_new_session=os.name != "nt")
    write_json(RUNS / f"{job}.json", {"job_id": job, "command": args, "pid": p.pid, "started": psutil.Process(p.pid).create_time(), "started_at": now(), "status": "running"})
    return {"job_id": job, "status": "running", "command": args}


def job_status(job_id: str) -> dict[str, Any]:
    f = RUNS / f"{Path(job_id).name}.json"
    if not f.is_file():
        raise EcoError("UNKNOWN_JOB", f"'{job_id}' 작업은 없다", 3)
    d = read_json(f)
    if d["status"] == "running":
        try:
            alive = psutil.Process(d["pid"]).create_time() == d["started"] and psutil.Process(d["pid"]).status() != psutil.STATUS_ZOMBIE
        except psutil.Error:
            alive = False
        if not alive:
            text = f.with_suffix(".out").read_text(encoding="utf-8", errors="replace")
            try:
                d |= {"status": "finished", "result": json.loads(text)}
            except ValueError:
                d |= {"status": "crashed", "output": text[-2000:]}               # no answer is not a success
            write_json(f, d)
    return {k: v for k, v in d.items() if k not in ("pid", "started")}


def results(status: str | None = None, prefix: str | None = None) -> list[dict[str, Any]]:
    return [r for t, r in sorted(harness.latest().items()) if (not status or r["status"] == status) and (not prefix or t.startswith(prefix))]


# --- health ------------------------------------------------------------------------------------------------------------

def doctor(deep: bool = True) -> dict[str, Any]:
    """Real answers of the studios' own health checks, not only 'a process exists'. Costs nothing."""
    rows, tools = [], analysis.tools()
    inv = {x["studio"]: x for x in st.inventory()}
    health: dict[str, Any] = {}
    connected: dict[str, Any] = {}
    if deep:
        c = Core()
        connected = c.connect()
        health = c.health([st.studios()[k].core_id or "" for k, v in connected.items() if v["ok"] and k in st.studios()])
        connected["core"] = {"ok": True, "status": "Available", "reason": ""}
    for k, x in inv.items():
        core_id = st.studios()[k].core_id or ""
        h, c_ = health.get(core_id, {}), connected.get(k, {})
        if x["state"] in ("Missing", "Not Implemented"):
            state, why = "Offline" if x["state"] == "Missing" else "Blocked", x["found_by"] if x["state"] == "Missing" else "아직 구현되지 않았다"
        elif not deep:
            state, why = "Unknown", "깊은 검사를 하지 않았다"
        elif k == "core":
            state, why = "Healthy", ""
        elif not c_.get("ok"):
            state, why = "Development" if x["activity"]["active"] else "Unconfigured", c_.get("reason", "")
        else:
            state = {"Available": "Healthy", "Degraded": "Degraded", "Offline": "Offline", "Incompatible": "Incompatible", "NotConfigured": "Unconfigured"}.get(h.get("status", ""), "Unknown")
            why = "" if state == "Healthy" else h.get("message", "")[-400:]
        rows.append({"studio": k, "title": x["title"], "status": state, "reason": why, "root": x["root"], "found_by": x["found_by"], "active_now": x.get("activity", {}).get("active"), "environment": x.get("environment"), "mcp": x.get("mcp"), "branch": x.get("git", {}).get("branch"), "uncommitted_files": x.get("git", {}).get("uncommitted_files")})
    keys = {n: bool(os.environ.get(n)) for n in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "ELEVENLABS_API_KEY", "TRIPO_API_KEY")}
    problems = [f"{r['title']}: {r['status']}. {r['reason']}" for r in rows if r["status"] not in ("Healthy",)] + ([engine_room()] if engine_room() else [])
    return {"ok": not problems, "studios": rows, "tools": tools, "credentials_present": keys, "resources": {"free_disk_mb": free_mb(), "free_memory_mb": psutil.virtual_memory().available // 2**20, "cpu_threads": os.cpu_count()}, "problems": problems}


def audit_studio(studio: str | None = None) -> dict[str, Any]:
    check_studio(studio)
    return audit.run_audit(studio)


def issue(issue_id: str) -> dict[str, Any]:
    return issues.get(issue_id)


def benchmark(suite: str) -> dict[str, Any]:
    r = harness.Recorder("benchmark")
    benchmarks.run(r, suite)
    return _finish(r)


def compare(a: str, b: str) -> dict[str, Any]:
    """Two recorded runs, test by test. Benchmarks can only be compared once they were measured."""
    docs = []
    for x in (a, b):
        f = harness.RUNS / Path(x).name / "results.json"
        if not f.is_file():
            raise EcoError("UNKNOWN_RUN", f"'{x}' 실행 기록은 없다", 3)
        docs.append({r["test_id"]: r for r in read_json(f)["results"]})
    both = sorted(set(docs[0]) & set(docs[1]))
    if not both:
        raise EcoError("NOT_COMPARABLE", "두 실행에 같은 시험이 없다", 4)
    if any(docs[0][t]["status"] == "blocked" or docs[1][t]["status"] == "blocked" for t in both if t.startswith("benchmark:")):
        raise EcoError("NOT_MEASURED", "막힌 benchmark는 측정값이 없어서 비교할 수 없다", 4)
    return {"a": a, "b": b, "tests": [{"test_id": t, "a": docs[0][t]["status"], "b": docs[1][t]["status"], "seconds_a": docs[0][t]["duration_seconds"], "seconds_b": docs[1][t]["duration_seconds"], "same_sources": docs[0][t]["sources"] == docs[1][t]["sources"]} for t in both]}


