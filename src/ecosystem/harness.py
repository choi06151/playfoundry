"""Runs integration tests through a separate Core home and keeps the evidence.

Every result says what really ran: status passed | failed | blocked, the job ids, the state of the sources (fingerprint) and whether
anything was simulated. 'blocked' means that the test could not run; it is never counted as a success."""
from __future__ import annotations


import hashlib
import json
import os
import platform
import re
import shutil
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import yaml

from . import artifacts, studios as st
from .core import Core, engine_room, free_mb
from .util import ROOT, WORKSPACE, EcoError, locked, now, read_json, run, tail, write_json, write_text

CASES, PIPELINES, FIXTURES, RUNS = ROOT / "Tests/Cases", ROOT / "Tests/Pipelines", ROOT / "Tests/Fixtures", WORKSPACE / "runs"
MISSING = object()


def dig(value: Any, path: str) -> Any:
    for part in filter(None, path.split(".")):
        try:
            value = value[int(part)] if isinstance(value, list) else value[part]
        except (KeyError, IndexError, ValueError, TypeError):
            return MISSING
    return value


def fill(value: Any) -> Any:
    """{$fixture: file, pick: path, set: {path: value}} -> content of the file."""
    if isinstance(value, dict) and "$fixture" in value:
        doc = read_json(FIXTURES / value["$fixture"])
        for path, v in (value.get("set") or {}).items():
            at = doc
            *parents, last = path.split(".")
            for p in parents:
                at = at.setdefault(p, {})
            at[last] = v
        return dig(doc, value.get("pick", ""))
    if isinstance(value, dict):
        return {k: fill(v) for k, v in value.items()}
    return [fill(v) for v in value] if isinstance(value, list) else value


def minimal(schema: dict[str, Any]) -> dict[str, Any]:
    """The smallest input a schema allows: required fields only, with the first allowed value."""
    out = {}
    for k in schema.get("required", []):
        p = schema.get("properties", {}).get(k, {})
        out[k] = p["default"] if "default" in p else p["enum"][0] if p.get("enum") else {"string": "test", "integer": p.get("minimum", 1), "number": p.get("minimum", 1), "boolean": False, "array": [], "object": {}}.get(p.get("type"), "test")
    return out


class Recorder:
    """Collects results. Used directly by checks that do not need Core."""

    def __init__(self, label: str):
        self.id = f"{time.strftime('%Y%m%d-%H%M%S')}-{os.getpid():x}-{label}"        # two runs may start in the same second
        self.started, self.results = now(), []
        self.sources: dict[str, str] = {}
        self.studio_info: dict[str, Any] = {}

    def add(self, test_id: str, level: int, title: str, status: str, *, studios: list[str], reason: str = "", evidence: Any = None, seconds: float = 0, code: str = "", expected: str = "", actual: str = "", mock: bool = False) -> dict[str, Any]:
        for k in studios:
            if k not in self.sources and (root := st.studios()[k].root):
                self.sources[k] = st.fingerprint(root)
        r = {"test_id": test_id, "test_version": "1", "level": level, "title": title, "status": status, "studios": studios, "is_mock": mock, "failure_code": code, "failure_reason": reason if status != "passed" else "", "note": reason if status == "passed" else "",
             "expected": expected, "actual": actual, "duration_seconds": round(seconds, 1), "sources": {k: self.sources[k] for k in studios if k in self.sources}, "checked_at": now(), "evidence": evidence or {}}
        self.results.append(r)
        return r

    def finish(self, keep: bool = True) -> dict[str, Any]:
        """Compare the tested sources with the studios as they are now: a result for an older state is provisional."""
        current = {k: st.fingerprint(s.root) for k, s in st.studios().items() if s.root}
        for r in self.results:
            r["provisional"] = any(current.get(k) != fp for k, fp in r["sources"].items())
        root = st.studios()["core"].root
        doc = {"run_id": self.id, "started_at": self.started, "finished_at": now(), "environment": {"os": platform.platform(), "python": platform.python_version(), "free_disk_mb": free_mb()},
               "core": {"commit": st.git_state(root)["commit"], "fingerprint": current.get("core")} if root else None, "studios": self.studio_info, "summary": summary(self.results), "results": self.results}
        write_json(RUNS / self.id / "results.json", doc)
        if keep:
            merge_latest(doc)
        return doc


class Session(Recorder):
    """One test run through Core: connected studios, collected results."""

    def __init__(self, label: str, only: set[str] | None = None, check_health: bool = True, core: Core | None = None):
        if free_mb() < st.config()["limits"]["min_free_disk_mb"]:
            raise EcoError("DISK_LOW", f"디스크 여유가 {free_mb()} MB라서 시험을 시작하지 않는다", 4)
        super().__init__(label)
        self.core = core or Core()
        self.connected = self.core.connect(only)
        self.sources = {k: v["fingerprint"] for k, v in self.core.snapshots.items()}
        self.studio_info = {k: {**c, "fingerprint": self.sources.get(k), "isolated_copy": not self.core.snapshots.get(k, {}).get("live", False)} for k, c in self.connected.items()}
        self.health = self.core.health([st.studios()[k].core_id for k, c in self.connected.items() if c["ok"] and k in st.studios()]) if check_health else {}
        self.caps = {c["id"]: c for c in self.core.capabilities()}
        self._project: str | None = None

    @property
    def project(self) -> str:
        self._project = self._project or self.core.project(f"Ecosystem {self.id}")
        return self._project

    def usable(self, key: str) -> tuple[bool, str]:
        s = st.studios()[key]
        c = self.connected.get(key, {"ok": False, "status": "Missing", "reason": "연결 대상이 아니다"})
        if not c["ok"]:
            return False, f"{s.title}: {c['status']}. {c['reason']}"
        h = self.health.get(s.core_id or "", {})
        return h.get("status") in ("Available", "Degraded"), f"{s.title}: {h.get('status')}. {h.get('message', '')[-300:]}"


def summary(results: list[dict[str, Any]]) -> dict[str, int]:
    out = {"passed": 0, "failed": 0, "blocked": 0}
    for r in results:
        out[r["status"]] += 1
    return out


def merge_latest(doc: dict[str, Any]) -> None:
    """The newest result for each test, whichever run it came from."""
    f = WORKSPACE / "latest.json"
    with locked(f):                                                          # runs of different studios may end at the same time
        latest = read_json(f) if f.is_file() else {}
        latest |= {r["test_id"]: r | {"run_id": doc["run_id"]} for r in doc["results"]}
        write_json(f, latest)


def latest() -> dict[str, dict[str, Any]]:
    """Results of tests that still exist. A test that was renamed or removed leaves no old result behind."""
    f = WORKSPACE / "latest.json"
    if not f.is_file():
        return {}
    known = {"smoke": {c["id"] for c in _cases("smoke")}, "handoff": {h["id"] for h in _cases("handoffs")}, "pipeline": {p["id"] for p in pipelines(True)}}
    return {t: r for t, r in read_json(f).items() if (kind := t.split(":", 1)[0]) not in known or t.split(":", 1)[1] in known[kind]}


def _cases(name: str) -> list[dict[str, Any]]:
    return yaml.safe_load((CASES / f"{name}.yaml").read_text(encoding="utf-8"))


# --- level 2: smoke ------------------------------------------------------------------------------------------------

def _job_evidence(core: Core, job_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
    r = core.result(job_id) | {"times": core.call("job", "status", "--id", job_id)}
    checks = [artifacts.check_artifact(a) for a in r.get("artifacts", [])]
    return r, {"job_id": job_id, "job_status": r["status"], "error": r.get("error"), "warnings": r.get("warnings", [])[:5], "artifacts": checks, "usage": r.get("usage")}


def smoke(s: Session, only: set[str] | None = None) -> None:
    owner = {x.core_id: k for k, x in st.studios().items()}
    waiting = []
    for c in _cases("smoke"):
        key = c["id"].split(".")[0]
        if only and key not in only:
            continue
        tid, title = f"smoke:{c['id']}", f"{c['capability']} 실제 실행"
        ok, why = s.usable(key)
        if not ok:
            s.add(tid, 2, title, "blocked", studios=[key], reason=why, code="STUDIO_NOT_USABLE")
            continue
        cap = s.caps.get(c["capability"])
        if not cap:
            s.add(tid, 2, title, "failed", studios=[key], reason=f"{c['capability']}가 등록되어 있지 않다", code="CAPABILITY_MISSING")
            continue
        assert owner[cap["studio_id"]] == key
        data = minimal(cap["input_schema"]) if (c["input"] or {}).get("$minimal") else fill(c["input"])
        job = s.core.submit({"project_id": s.project, "capability_id": c["capability"], "input": data}, "smoke-" + c["id"])
        if job["status"] == "Refused":
            s.add(tid, 2, title, "failed", studios=[key], reason=f"{job['error'].get('code')}: {job['error'].get('message')}", code="SUBMIT_REFUSED", evidence={"input": data, "error": job["error"]})
            continue
        waiting.append((c, tid, title, key, data, job["job_id"]))
    if waiting:
        s.core.work(600)
    found = _collect(s.core, [w[-1] for w in waiting])
    for c, tid, title, key, data, job_id in waiting:
        r, ev = found[job_id]
        types = {a["type"] for a in ev["artifacts"]}
        problems = []
        if r["status"] not in c.get("accept", ["Completed"]):
            problems.append(f"상태 {r['status']}: {(r.get('error') or {}).get('message') or r.get('status_reason')}")
        else:
            problems += [f"{t} 결과물이 없다" for t in c.get("types", []) if t not in types] + [p for a in ev["artifacts"] for p in a["problems"]]
            if (v := dig(r["output"], c.get("output", ""))) in (MISSING, None, [], {}):
                problems.append(f"출력 {c.get('output', '')}이 비어 있다")
        s.add(tid, 2, title, "failed" if problems else "passed", studios=[key], reason="; ".join(problems), code="JOB_FAILED" if problems else "", mock=bool(r.get("is_mock")), evidence={"input": data, **ev}, seconds=_seconds(r), actual=f"{r['status']}, 결과물 {len(ev['artifacts'])}개")


def _seconds(r: dict[str, Any]) -> float:
    return r.get("times", {}).get("duration_seconds") or 0


def _collect(core: Core, job_ids: list[str]) -> dict[str, tuple[dict[str, Any], dict[str, Any]]]:
    """Every call starts Core's program, so they run side by side."""
    with ThreadPoolExecutor(6) as pool:
        return dict(zip(job_ids, pool.map(lambda j: _job_evidence(core, j), job_ids)))


# --- level 4: pipelines ----------------------------------------------------------------------------------------------

def pipelines(slow: bool = False) -> list[dict[str, Any]]:
    all_ = [yaml.safe_load(f.read_text(encoding="utf-8")) for f in sorted(PIPELINES.glob("*.yaml"))]
    return [p for p in all_ if slow or not p.get("slow")]


def integration(s: Session, slow: bool = False, only: set[str] | None = None, replace: dict[str, tuple[str, str]] | None = None) -> None:
    waiting = []
    for p in pipelines(slow):
        if only and not only & {p["id"], *p["studios"]}:
            continue
        tid = f"pipeline:{p['id']}"
        bad = [why for k in p["studios"] for ok, why in [s.usable(k)] if not ok]
        if not bad and p.get("engine") and (short := engine_room()):
            s.add(tid, 4, p["title"], "blocked", studios=p["studios"], reason=short, code="RESOURCES_LOW")
            continue
        if bad:
            s.add(tid, 4, p["title"], "blocked", studios=p["studios"], reason="; ".join(bad), code="STUDIO_NOT_USABLE")
            continue
        p = json.loads(json.dumps(p).replace("@RUN@", s.id[:15].replace("-", "_")))       # a new project for each run
        if p["id"] in (replace or {}):
            old, new = replace[p["id"]]  # type: ignore[index]
            p = json.loads(json.dumps(p).replace(json.dumps(old), json.dumps(new)))
        wf = fill(p["workflow"])
        wf["name"] += "-" + hashlib.sha256(json.dumps(wf, sort_keys=True).encode()).hexdigest()[:8]     # Core keeps one definition for each name and version
        r = s.core.call("workflow", "run", "--spec", s.core._spec(f"wf-{p['id']}", wf), "--project", s.project, ok_only=False)
        if r["exit_code"] != 0:
            s.add(tid, 4, p["title"], "failed", studios=p["studios"], reason=json.dumps(r["data"] or r["stderr"], ensure_ascii=False)[:1500], code="WORKFLOW_REFUSED")
            continue
        waiting.append((p, tid, r["data"]["run_id"]))
    if waiting:
        s.core.work(max(p.get("timeout", 1500) for p, _, _ in waiting))
    for p, tid, run_id in waiting:
        _judge(s, p, tid, run_id)
        s.core.call("workflow", "cancel", "--id", run_id, ok_only=False)      # refused when it has ended; otherwise the next worker would go on with it
        for key, folders in p.get("cleanup", {}).items():
            snap = s.core.snapshots.get(key, {})
            for f in folders if snap and not snap.get("live") else []:       # only inside our own copy
                shutil.rmtree(Path(snap["path"]) / f, ignore_errors=True)


def _judge(s: Session, p: dict[str, Any], tid: str, run_id: str) -> None:
    state, res = s.core.call("workflow", "status", "--id", run_id), s.core.call("workflow", "result", "--id", run_id)
    nodes, seconds, ev = res["nodes"], 0.0, {"workflow_run_id": run_id, "workflow_status": state["status"], "nodes": {}, "checks": []}
    full: dict[str, dict[str, Any]] = {}
    capability = {n["id"]: n.get("capability_id") for n in p["workflow"]["nodes"]}
    problems, mock = [], False
    found = _collect(s.core, [n["job_id"] for n in state["nodes"] if n.get("job_id")])
    for n in state["nodes"]:
        nid, job_id = n["node_id"], n.get("job_id")
        if job_id:
            full[nid], e = found[job_id]
            seconds += _seconds(full[nid])
            mock |= bool(full[nid].get("is_mock"))
        else:
            full[nid], e = nodes.get(nid) or {}, {"artifacts": []}
        status = e.get("job_status") or n["status"]                          # a node stays 'Running' while its job waits for a person
        ev["nodes"][nid] = {"status": status, "capability": capability.get(nid), **e}
        if status == "NeedsReview":
            answer = dig(full[nid], "output.studio_result.message")
            problems.append(f"{nid}: 사람의 검토를 기다린다. {answer if answer is not MISSING else full[nid].get('status_reason') or ''}"[:500])
        elif status != "Completed":
            err = full[nid].get("error") or n.get("error") or {}
            problems.append(f"{nid}: {status} {err.get('code', '')} {err.get('message', '') or n.get('status_reason') or n.get('reason') or ''}".strip()[:700])
        problems += [f"{nid}: {x}" for a in e["artifacts"] for x in a["problems"]]
    for c in p.get("checks", []) if state["status"] == "Completed" else []:
        why = _check(c, full)
        ev["checks"].append({"why": c["why"], "ok": not why, "problem": why})
        problems += [f"{c['why']} -> 아니다: {why}"] if why else []
    if state["status"] != "Completed" and not problems:
        problems.append(f"workflow가 {state['status']}로 끝났다")
    s.add(tid, 4, p["title"], "failed" if problems else "passed", studios=p["studios"], reason="; ".join(problems) or p.get("note", ""), code="" if not problems else "NEEDS_REVIEW" if any(n["status"] == "NeedsReview" for n in ev["nodes"].values()) else "PIPELINE_FAILED", evidence=ev | {"covers": p["covers"], "uses_bridge": "bridge." in json.dumps(p["workflow"])}, seconds=seconds, mock=mock,
          expected="; ".join(c["why"] for c in p.get("checks", [])), actual=f"workflow {state['status']}, 단계 {len(state['nodes'])}개")


def _check(c: dict[str, Any], nodes: dict[str, dict[str, Any]]) -> str:
    """'' when the condition holds. Looks into the files, because a finished job does not prove that data arrived."""
    r = nodes[c["node"]]
    if kind := c.get("artifact"):
        hits = [a for a in r.get("artifacts", []) if a["artifact_type"] == kind]
        if not hits:
            return f"{kind} 결과물이 없다"
        want = [str(x) for x in c.get("contains", [])]
        if f := c.get("contains_from"):
            v = dig(nodes[f["node"]], f["path"])
            if v in (MISSING, None, ""):
                return f"{f['node']}.{f['path']} 값이 없다"
            want.append(str(v))
        text = ""
        for a in hits:
            root = Path(a["file_path"])
            for x in [root] if root.is_file() else sorted(q for q in root.rglob("*") if q.is_file()):
                if x.suffix.lower() in {".json", ".md", ".txt", ".uxml", ".html", ".csv"}:
                    text += x.read_text(encoding="utf-8", errors="replace")
        lost = [w for w in want if w not in text and json.dumps(w)[1:-1] not in text]
        return f"{kind} 안에 {', '.join(lost)}가 없다" if lost else ""
    v, op = dig(r, c["path"]), c.get("op", "eq")
    if v is MISSING:
        return f"{c['path']}가 없다"
    ok = {"eq": lambda: v == c["value"], "in": lambda: v in c["value"], "nonempty": lambda: bool(v)}[op]()
    return "" if ok else f"{c['path']} = {json.dumps(v, ensure_ascii=False)[:200]}"


# --- level 3: contracts ------------------------------------------------------------------------------------------------

def handoffs(s: Session) -> None:
    """Can the next studio take what this studio registers? Answered by the registry, for each handoff of the specification."""
    from jsonschema import Draft202012Validator
    owner = {x.core_id: k for k, x in st.studios().items()}
    for h in _cases("handoffs"):
        def out(status: str, code: str = "", reason: str = "", **ev: Any) -> None:
            s.add(f"handoff:{h['id']}", 3, f"결과물 전달 {h['id']}", status, studios=[h["from"], h["to"]], reason=reason, code=code, expected=f"{h['to']}가 {', '.join(h['types'])}를 받는다", evidence=ev | {"handoff": h})  # noqa: B023
        gone = [why for k in (h["from"], h["to"]) if not s.connected.get(k, {}).get("ok") for why in [s.usable(k)[1]]]
        if gone:
            out("blocked", "STUDIO_NOT_USABLE", "; ".join(gone))
            continue
        made = {t for c in s.caps.values() if owner.get(c["studio_id"]) == h["from"] for t in c["produces"]}
        types = [t for t in h["types"] if t in made]
        if not types:
            out("failed", "NOT_PRODUCED", f"{h['from']}의 어떤 기능도 {', '.join(h['types'])}를 만들지 않는다")
            continue
        if not h["capability"]:
            takers = [f"{c['id']}({a['role']})" for c in s.caps.values() if owner.get(c["studio_id"]) == h["to"] for a in c["input_artifacts"] if set(a["artifact_types"]) & set(types)]
            out("passed" if takers else "failed", "" if takers else "NO_CONSUMER", f"받는 기능: {', '.join(takers)}" if takers else f"{h['to']}에 {', '.join(types)} 결과물을 받는 기능이 없다", produced=types)
            continue
        cap = s.caps.get(h["capability"])
        role = next((a for a in (cap or {}).get("input_artifacts", []) if a["role"] == h["role"]), None)
        if not cap or not role:
            out("failed", "NO_ROLE", f"{h['capability']}에 {h['role']} 역할이 없다")
        elif role["artifact_types"] and not set(types) & set(role["artifact_types"]):
            out("failed", "TYPE_MISMATCH", f"{h['from']}는 {', '.join(types)}로 등록하는데 {h['capability']}의 {h['role']}는 {', '.join(role['artifact_types'])}만 받는다", produced=types, accepted=role["artifact_types"])
        elif errors := [e.message for e in Draft202012Validator(cap["input_schema"]).iter_errors(h.get("input", {}))]:
            out("failed", "CONTENT_NOT_CONSUMED", f"type은 맞지만 결과물만으로는 {h['capability']}를 시작할 수 없다. 내용을 입력 값으로 다시 넣어야 한다", schema_errors=[e[:200] for e in errors[:3]])
        elif h.get("ignored_when_warned"):                                   # the manifest accepts it; run it once and see whether the file is used
            f = write_json(WORKSPACE / "probe/asset.json", {"probe": "integration test"})
            a = s.core.register(s.project, "probe-asset", types[0], f)
            job = s.core.submit({"project_id": s.project, "capability_id": cap["id"], "input": h["input"], "input_artifacts": [{"artifact_id": a["artifact_id"], "role": h["role"]}]}, "probe")
            s.core.work(300)
            r, ev = _job_evidence(s.core, job["job_id"])
            ignored = any(h["ignored_when_warned"] in w for w in r.get("warnings", []))
            out("failed" if ignored or r["status"] != "Completed" else "passed", "CONTENT_NOT_CONSUMED" if ignored else "" if r["status"] == "Completed" else "JOB_FAILED",
                f"작업은 성공하지만 {h['to']}는 받은 파일을 열지 않는다. JSON 한 줄짜리 파일을 {types[0]}로 넘겨도 통과한다" if ignored else str(r.get("error") or ""), **ev)
        else:
            loose = "" if role["artifact_types"] else "받는 쪽이 type을 제한하지 않아 잘못된 결과물도 통과한다. 실제 사용은 확인되지 않았다"
            out("passed", reason=loose, produced=types, accepted=role["artifact_types"])


def studio_contract(s: Session, key: str) -> None:
    """Core's own contract test (templates/studio/test_contract.py, unchanged) on the snapshot of a studio that brings contract_cases.json.

    One process, in the order of the file: later cases use what earlier ones made, and engine cases share one Unity project."""
    snap = s.core.snapshots.get(key)
    studio, core = st.studios()[key], s.core.studio
    tid = f"contract:{key}"
    if not snap or snap.get("live"):
        return
    root = Path(snap["path"])
    if not (root / "contract_cases.json").is_file():
        s.add(tid, 3, f"{studio.title} 계약 시험", "blocked", studios=[key], reason="Studio에 contract_cases.json이 없어 Core의 계약 시험을 돌릴 수 없다", code="NO_CONTRACT_CASES")
        return
    if studio.cfg.get("contract_engine") and (short := engine_room()):       # some of its cases start Unity
        s.add(tid, 3, f"{studio.title} 계약 시험", "blocked", studios=[key], reason=short, code="RESOURCES_LOW")
        return
    test = core.root / "templates/studio/test_contract.py"
    folder = RUNS / s.id / tid.replace(":", "-")
    folder.mkdir(parents=True, exist_ok=True)
    options = s.core.options(studio, root)
    if setup := studio.cfg.get("contract_setup"):                            # some cases use a project that the studio's own script prepares first
        if name := setup.get("folder_env"):                                  # the script fills a folder that the cases then use
            options["env"][name] = str(folder / "workspace")
        code = f"import runpy,sys,pathlib; print(runpy.run_path(sys.argv[1])[{setup['call']!r}](pathlib.Path(sys.argv[2])))"
        made = run([str(studio.python), "-c", code, str(root / setup["script"]), str(folder)], cwd=root, env=options["env"], timeout=300)
        if made["exit_code"] != 0:
            s.add(tid, 3, f"{studio.title} 계약 시험", "failed", studios=[key], reason=f"준비 실패: {tail(made['stderr'], 500)}", code="SETUP_FAILED")
            return
        if "env" in setup:                                                   # the script prints what the cases need
            options["env"][setup["env"]] = made["stdout"].strip().splitlines()[-1]
    env = {**os.environ, "STUDIO_ROOT": str(root), "STUDIO_OPTIONS": json.dumps(options), "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUTF8": "1", "AUDIOSTUDIO_WORKERS": "2"}
    base = [str(core.python), "-m", "pytest", "-p", "no:cacheprovider", "--tb=line", "--rootdir", str(test.parent)]
    listed = run([*base, "--collect-only", str(test)], cwd=core.root, env=env, timeout=60)
    ids = [ln.strip().split("::", 1)[1] for ln in listed["stdout"].splitlines() if "::" in ln]
    start = time.monotonic()
    if ids:
        out = run([*base, "--basetemp", str(folder / "tmp"), "--junitxml", str(folder / "part.xml"), str(test)], cwd=core.root, env=env, timeout=1800)
        write_text(folder / "pytest.log", out["stdout"] + out["stderr"])
    cases = {c["name"]: c for c in read_json(root / "contract_cases.json")["cases"]}
    counts, failures, skipped, proven = {"passed": 0, "failed": 0, "skipped": 0}, [], [], set()
    for f in folder.glob("part*.xml"):
        for c in ET.parse(f).iter("testcase"):
            bad, skip = c.find("failure") if c.find("failure") is not None else c.find("error"), c.find("skipped")
            counts["failed" if bad is not None else "skipped" if skip is not None else "passed"] += 1
            if bad is not None:
                failures.append({"case": c.get("name"), "message": (bad.get("message") or "")[:600]})
            elif skip is None and (m := re.match(r"test_case\[(.*)\]$", c.get("name", ""))) and "error_code" not in (case := cases.get(m.group(1), {"expect": {"error_code": ""}})).get("expect", {}):
                proven.add(case["capability_id"])
            elif skip is not None:
                skipped.append(f"{c.get('name')}: {(skip.get('message') or '')[:120]}")
    for d in folder.glob("tmp*"):
        shutil.rmtree(d, ignore_errors=True)
    done = sum(counts.values())
    problems = ([f"{len(ids) - done}개가 결과 없이 끝났다"] if done != len(ids) or not ids else []) + [f"{x['case']}: {x['message'][:160]}" for x in failures[:6]]
    s.add(tid, 3, f"{studio.title} 계약 시험", "failed" if problems else "passed", studios=[key], reason="; ".join(problems) or (f"{counts['skipped']}개는 승인이 필요해 실행하지 않았다" if counts["skipped"] else ""), code="CONTRACT_BROKEN" if problems else "",
          evidence={"counts": counts, "failures": failures, "skipped": skipped, "verified_capabilities": sorted(proven), "collect_error": tail(listed["stdout"] + listed["stderr"]) if not ids else ""}, seconds=time.monotonic() - start, actual=f"통과 {counts['passed']}, 실패 {counts['failed']}, 건너뜀 {counts['skipped']}")


def unity_environment(s: Session) -> None:
    """Core starts programs with a reduced environment. Unity's package manager stops without ALLUSERSPROFILE (measured with an empty project)."""
    if os.name != "nt":
        return
    r = run([str(s.core.studio.python), "-c", "from gamestudio.core.security.process import clean_env; print('ALLUSERSPROFILE' in {k.upper() for k in clean_env()})"], cwd=s.core.home, env=s.core.env)
    ok = r["stdout"].strip() == "True"
    s.add("contract:core-unity-environment", 3, "Core가 Unity에 필요한 환경 변수를 넘김", "passed" if ok else "failed", studios=["core"], code="" if ok else "ENVIRONMENT_INCOMPLETE", expected="ALLUSERSPROFILE이 있다", actual=r["stdout"].strip() or tail(r["stderr"]),
          reason="" if ok else "Core가 외부 프로그램에 ALLUSERSPROFILE을 넘기지 않는다. Unity Package Manager가 바로 멈춰서 Core를 거친 Unity 작업이 모두 실패한다")


def contracts(s: Session, only: set[str] | None = None) -> None:
    if not only or "core" in only:
        unity_environment(s)
    if not only:
        handoffs(s)
    keys = [k for k, x in st.studios().items() if x.cfg.get("isolation") == "snapshot" and (not only or k in only)]
    with ThreadPoolExecutor(2) as pool:                                      # other agents build on this computer: do not take all of it
        list(pool.map(lambda k: studio_contract(s, k), keys))


# --- level 1: the studios' own tests, on a copy ------------------------------------------------------------------------

NOT_HERE = "not unity and not engine and not agent and not llm and not blender"        # engines have their own tests; models cost money


def unit(r: Recorder, only: set[str] | None = None) -> None:
    """Tests named in the configuration. They run in a snapshot with the studio's environment, so caches, databases and results stay out of the studio."""
    def one(s: st.Studio) -> None:
        tid, title = f"unit:{s.key}", f"{s.title} 자체 시험"
        if not s.root or not st.source_files(s.root) or (s.cfg.get("unit") and not s.python):
            r.add(tid, 1, title, "blocked", studios=[s.key], reason="소스나 실행 환경이 없다", code="STUDIO_NOT_USABLE")
            return
        snap = st.snapshot(s)
        root, folder = Path(snap["path"]), RUNS / r.id
        r.sources[s.key] = snap["fingerprint"]
        folder.mkdir(parents=True, exist_ok=True)
        env = {"PYTHONPATH": str(root / s.cfg.get("src", "src"))} | ({s.cfg["home_env"]: str(root)} if s.cfg.get("home_env") else {})
        env |= {k: v.replace("{temp}", Path(tempfile.gettempdir()).as_posix()) for k, v in s.cfg.get("unit_env", {}).items()}
        limit, report, counts, failures = s.cfg.get("unit_timeout", 420), folder / f"unit-{s.key}.xml", {"passed": 0, "failed": 0, "skipped": 0}, []
        if script := s.cfg.get("unit_script"):                               # the studio's own runner, which prints 'exit 0, passed 12: ...' for each group
            argv = [st.git_bash(), script]
            out = run(argv, cwd=root, timeout=limit)
            for code, n in re.findall(r"^exit (\d+), passed (\d+)", out["stdout"], re.M):
                counts["passed"] += int(n)
                counts["failed"] += code != "0"
            failures = [{"case": "run.sh", "message": tail(out["stdout"], 1200)}] if out["exit_code"] else []
        elif folder_ := s.cfg.get("unittest"):
            argv = [sys.executable, "-m", "unittest", "discover", "-s", folder_]
            out = run(argv, cwd=root, env={"PYTHONPATH": str(root)}, timeout=limit)
            ran, bad, skip = (int(m.group(1)) if (m := re.search(p, out["stderr"])) else 0 for p in (r"Ran (\d+) test", r"(?:failures|errors)=(\d+)", r"skipped=(\d+)"))
            counts = {"passed": ran - bad - skip, "failed": bad, "skipped": skip}
            failures = [{"case": x, "message": ""} for x in re.findall(r"^(?:FAIL|ERROR): (.*)$", out["stderr"], re.M)]
        else:
            extra = ["-n", "4"] if (s.python.parent.parent / "Lib/site-packages/xdist").is_dir() else []  # type: ignore[union-attr]
            argv = [str(s.python), "-m", "pytest", "-p", "no:cacheprovider", "--tb=short", "-m", NOT_HERE, *extra, "--junitxml", str(report), *s.cfg["unit"]]
            out = run(argv, cwd=root, env=env, timeout=limit)
            for c in ET.parse(report).iter("testcase") if report.is_file() else []:
                bad_ = c.find("failure") if c.find("failure") is not None else c.find("error")
                counts["failed" if bad_ is not None else "skipped" if c.find("skipped") is not None else "passed"] += 1
                if bad_ is not None:
                    failures.append({"case": f"{c.get('classname')}::{c.get('name')}", "message": (bad_.get("message") or "")[:500]})
        if stop := s.cfg.get("unit_cleanup"):
            run([str(s.python), *stop], cwd=root, env=env, timeout=60)
            for v in s.cfg.get("unit_env", {}).values():
                if v.startswith("{temp}/eco-"):
                    shutil.rmtree(v.replace("{temp}", tempfile.gettempdir()), ignore_errors=True)
        write_text(folder / f"unit-{s.key}.log", out["stdout"] + "\n" + out["stderr"])
        ok = out["exit_code"] == 0 and counts["passed"] > 0
        why = "" if ok else f"{limit}초 안에 끝나지 않았다" if out["timed_out"] else "; ".join(f"{f['case']}: {f['message'][:160]}" for f in failures[:4]) or tail(out["stdout"] + out["stderr"], 500)
        r.add(tid, 1, title, "passed" if ok else "failed", studios=[s.key], reason=why, code="" if ok else "TIMEOUT" if out["timed_out"] else "TESTS_FAILED", evidence={"counts": counts, "failures": failures[:30], "command": argv[1:], "excluded": NOT_HERE if s.cfg.get("unit") else ""}, seconds=out["seconds"], actual=f"통과 {counts['passed']}, 실패 {counts['failed']}, 건너뜀 {counts['skipped']}")
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(one, [s for s in st.studios().values() if {"unit", "unit_script", "unittest"} & set(s.cfg) and (not only or s.key in only)]))
