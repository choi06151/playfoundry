"""Try a proposed fix on copies of the studios and run the linked tests. The studios themselves are never written.
The result is kept apart from the normal results: a fix that works on a copy does not solve the issue yet."""
from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import yaml

from . import harness, issues, studios as st
from .core import Core
from .util import ROOT, WORKSPACE, EcoError, now, run, tail, write_json

FILE = ROOT / "Improvements/Proposals/repairs.yaml"
AREA = WORKSPACE / "repairs"


def proposals() -> list[dict[str, Any]]:
    return yaml.safe_load(FILE.read_text(encoding="utf-8"))


def apply(folder: Path, edits: list[dict[str, Any]]) -> None:
    for e in edits:
        f = folder / e["file"]
        text = f.read_text(encoding="utf-8")
        if text.count(e["find"]) != e["count"]:
            raise EcoError("PROPOSAL_OUTDATED", f"{e['studio']}/{e['file']}: 바꿀 자리가 {text.count(e['find'])}개다 (예상 {e['count']}개). 스튜디오가 바뀌었으니 제안을 다시 확인한다", 4)
        f.write_text(text.replace(e["find"], e["replace"]), encoding="utf-8", newline="")


def try_fix(issue_id: str) -> dict[str, Any]:
    p = next((x for x in proposals() if x["issue_id"].lower() == issue_id.lower()), None)
    issue = issues.get(issue_id)
    if not p:
        raise EcoError("NO_PROPOSAL", f"{issue_id}에는 시험할 수정 제안이 없다", 3)
    area = AREA / p["issue_id"]
    shutil.rmtree(area, ignore_errors=True)
    changed = {}
    for key in dict.fromkeys(e["studio"] for e in p["edits"]):
        snap = st.snapshot(st.get(key))
        changed[key] = area / key
        shutil.copytree(snap["path"], changed[key], ignore=lambda d, names: [n for n in names if n in ("Library", "Temp", "Projects")])   # exact names: Core has a package 'projects'
        apply(changed[key], [e for e in p["edits"] if e["studio"] == key])
    unit = _unit(changed, p.get("unit"))
    s = harness.Session(f"repair-{p['issue_id']}", core=_Patched(changed, area / "core-home"))
    tests = issue.get("tests", [])
    if any(t.startswith("contract:core") for t in tests):
        harness.unity_environment(s)
    if any(t.startswith("handoff:") for t in tests):
        harness.handoffs(s)
    names = {t.split(":", 1)[1] for t in tests if t.startswith("pipeline:")}
    if names:
        harness.integration(s, True, names, {x["id"]: (x["find"], x["replace"]) for x in p.get("pipelines", [])})
    d = s.finish(keep=False)
    before = harness.latest()
    linked = [{"test_id": r["test_id"], "before": before.get(r["test_id"], {}).get("status"), "after": r["status"], "reason": r["failure_reason"][:400]} for r in d["results"] if r["test_id"] in tests]
    worse = [r["test_id"] for r in d["results"] if before.get(r["test_id"], {}).get("status") == "passed" and r["status"] == "failed"]
    ok = bool(linked) and all(x["after"] == "passed" for x in linked) and not worse and unit["ok"]
    out = {"issue_id": p["issue_id"], "works_on_copy": ok, "linked_tests": linked, "newly_broken": worse, "studio_tests": unit, "edits": p["edits"], "run_id": d["run_id"], "at": now(), "applied_to_studio": False, "next": "원본에 적용하려면 사용자 승인이 필요하다"}
    write_json(ROOT / "Improvements/Experiments" / f"{p['issue_id']}.json", out)
    for x in (*changed.values(), *(area / st.get(o).root.name for k in changed for o in st.get(k).cfg.get("reads", {}))):   # type: ignore[union-attr]  # the evidence in core-home stays
        shutil.rmtree(x, ignore_errors=True)
    return out


def _unit(changed: dict[str, Path], spec: list[str] | None) -> dict[str, Any]:
    if not spec:
        return {"ok": True, "ran": False}
    key, *paths = spec
    s = st.get(key)
    env = {"PYTHONPATH": str(changed[key] / s.cfg["src"])} | ({s.cfg["home_env"]: str(changed[key])} if s.cfg.get("home_env") else {})
    for other, folder in s.cfg.get("reads", {}).items():                     # files of a sibling, next to the copy
        src = st.get(other).root
        shutil.copytree(src / folder, changed[key].parent / src.name / folder, dirs_exist_ok=True)  # type: ignore[operator, union-attr]
    parallel = ["-n", "4"] if (s.python.parent.parent / "Lib/site-packages/xdist").is_dir() else []  # type: ignore[union-attr]
    r = run([str(s.python), "-m", "pytest", "-q", *parallel, "-p", "no:cacheprovider", "--tb=line", "-m", harness.NOT_HERE, *paths], cwd=changed[key], env=env, timeout=900)
    return {"ok": r["exit_code"] == 0, "ran": True, "studio": key, "paths": paths, "timed_out": r["timed_out"], "summary": tail(r["stdout"], 200 if r["exit_code"] == 0 else 1200)}


class _Patched(Core):
    """Core with changed copies in place of the snapshots, and with a home of its own."""

    def __init__(self, changed: dict[str, Path], home: Path):
        super().__init__(home)
        self.changed = changed
        if "core" in changed:
            self.env["PYTHONPATH"] = str(changed["core"] / "src")

    def snapshot(self, s: st.Studio) -> dict[str, Any]:
        if s.key in self.changed:
            return {"studio": s.key, "path": str(self.changed[s.key]), "fingerprint": st.fingerprint(self.changed[s.key], sorted(f.relative_to(self.changed[s.key]).as_posix() for f in self.changed[s.key].rglob("*") if f.is_file()))}
        return super().snapshot(s)
