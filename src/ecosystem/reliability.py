"""Controlled failures in our own Core home, with real studios. Nothing here touches the user's projects or the studios' folders."""
from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path
from typing import Any

import psutil

from .harness import FIXTURES, Session, _job_evidence
from .util import WORKSPACE, read_json, write_json

LEVEL = {"level_name": "Eco_Fault", "map_type": "dungeon", "seed": 11, "theme": "dark_fantasy"}


def run_all(s: Session) -> None:
    for name, need, title, expected, f in TESTS:
        ok, why = s.usable(need) if need != "core" else (True, "")
        if not ok:
            s.add(f"reliability:{name}", 7, title, "blocked", studios=["core", need], reason=why, code="STUDIO_NOT_USABLE", expected=expected)
            continue
        start = time.monotonic()
        try:
            good, actual, ev = f(s)
        except Exception as e:  # noqa: BLE001  the test itself broke: that is a failed test, not a passed one
            good, actual, ev = False, f"시험이 멈췄다: {type(e).__name__}: {e}"[:600], {}
        s.add(f"reliability:{name}", 7, title, "passed" if good else "failed", studios=["core"] + ([need] if need != "core" else []), reason="" if good else actual, code="" if good else "FAULT_NOT_HANDLED", expected=expected, actual=actual, evidence=ev, seconds=time.monotonic() - start)


def _wait(s: Session, job_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
    s.core.work(300)
    return _job_evidence(s.core, job_id)


def _fixture_artifact(s: Session, name: str) -> dict[str, Any]:
    f = write_json(WORKSPACE / "probe" / f"{name}.json", {"title": "fault test", "name": name})
    return s.core.register(s.project, name, "data", f)


def damaged(s: Session):
    a = _fixture_artifact(s, "damaged")
    Path(a["file_path"]).write_text('{"title": "changed behind Core"}', encoding="utf-8")
    j = s.core.submit({"project_id": s.project, "capability_id": "bridge.extract", "input": {"path": "title"}, "input_artifacts": [{"artifact_id": a["artifact_id"], "role": "source"}]}, "damaged")
    if not j["job_id"]:
        return True, f"제출할 때 거절: {j['error'].get('code')}", {"error": j["error"]}
    r, ev = _wait(s, j["job_id"])
    return r["status"] == "Failed" and (r["error"] or {}).get("category") == "artifact", f"{r['status']}: {(r['error'] or {}).get('code')}", ev


def missing(s: Session):
    a = _fixture_artifact(s, "missing")
    Path(a["file_path"]).unlink()
    j = s.core.submit({"project_id": s.project, "capability_id": "bridge.extract", "input": {"path": "title"}, "input_artifacts": [{"artifact_id": a["artifact_id"], "role": "source"}]}, "missing")
    if not j["job_id"]:
        return True, f"제출할 때 거절: {j['error'].get('code')}", {"error": j["error"]}
    r, ev = _wait(s, j["job_id"])
    return r["status"] == "Failed" and (r["error"] or {}).get("category") == "artifact", f"{r['status']}: {(r['error'] or {}).get('code')}", ev


def duplicate(s: Session):
    spec = {"project_id": s.project, "capability_id": "design.search_mechanics", "input": {"query": "dash"}, "idempotency_key": f"{s.id}-once"}
    a, b = s.core.submit(spec, "dup1"), s.core.submit(spec, "dup2")
    return bool(a["job_id"]) and a["job_id"] == b["job_id"], f"두 번 제출해 작업 {len({a['job_id'], b['job_id']})}개", {"jobs": [a["job_id"], b["job_id"]]}


def wrong_input(s: Session):
    j = s.core.submit({"project_id": s.project, "capability_id": "world.generate_dungeon", "input": {"nonsense": 1}}, "wrong")
    return j["status"] == "Refused" and j["error"].get("category") == "validation", f"{j['status']}: {(j.get('error') or {}).get('code')}", {"error": j.get("error")}


def bad_spec(s: Session):
    spec = read_json(FIXTURES / "penguin_design.json")
    spec["systems"][0]["pillar"] = "no_such_pillar"
    del spec["vision"]["pitch"]
    j = s.core.submit({"project_id": s.project, "capability_id": "design.create_game_spec", "input": {"spec": spec}}, "badspec")
    r, ev = _wait(s, j["job_id"])
    return r["status"] == "Failed" and not r["artifacts"] and (r["error"] or {}).get("category") == "validation", f"{r['status']}: {(r['error'] or {}).get('code')}, 결과물 {len(r['artifacts'])}개", ev


def timeout(s: Session):
    j = s.core.submit({"project_id": s.project, "capability_id": "world.generate_dungeon", "input": {"level": LEVEL, "candidates": 5}, "timeout_seconds": 0.5, "max_attempts": 1}, "timeout")
    r, ev = _wait(s, j["job_id"])
    return r["status"] == "TimedOut" and not r["artifacts"], f"{r['status']}, 결과물 {len(r['artifacts'])}개", ev


def offline(s: Session):
    s.core.call("studio", "disable", "--id", "integration-bridge")
    try:
        a = _fixture_artifact(s, "offline")
        j = s.core.submit({"project_id": s.project, "capability_id": "bridge.extract", "input": {"path": "title"}, "input_artifacts": [{"artifact_id": a["artifact_id"], "role": "source"}]}, "offline")
        if not j["job_id"]:
            return True, f"제출할 때 거절: {j['error'].get('code')}", {"error": j["error"]}
        r, ev = _wait(s, j["job_id"])
        if r["status"] not in ("Failed", "Completed"):
            s.core.call("job", "cancel", "--id", j["job_id"], ok_only=False)
        return r["status"] != "Completed", f"꺼진 Studio의 작업 상태: {r['status']} ({(r['error'] or {}).get('code') or r.get('status_reason')})", ev
    finally:
        s.core.call("studio", "enable", "--id", "integration-bridge")


def approval(s: Session):
    """Work that calls a paid or subscribed AI must wait for a person. It is cancelled afterwards and never started."""
    j = s.core.submit({"project_id": s.project, "capability_id": "design.generate_game_ideas", "input": {"request": "펭귄을 날리는 게임"}}, "approval")
    s.core.work(120)
    state = s.core.call("job", "status", "--id", j["job_id"])
    s.core.call("job", "cancel", "--id", j["job_id"], ok_only=False)
    return state["status"] == "WaitingForApproval" and state["attempt_count"] == 0, f"{state['status']}, 실행 시도 {state['attempt_count']}회", {"job_id": j["job_id"]}


def crash(s: Session):
    """Kill the worker and everything it started in the middle of a job. The next worker has to finish the job exactly once."""
    env = {**os.environ, "GAMESTUDIO_HOME": str(s.core.home), "GAMESTUDIO_LEASE_SECONDS": "5", "GAMESTUDIO_HEARTBEAT_SECONDS": "1", "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"}
    j = s.core.submit({"project_id": s.project, "capability_id": "world.generate_dungeon", "input": {"level": LEVEL | {"level_name": "Eco_Crash"}, "candidates": 20}}, "crash")
    w = subprocess.Popen([str(s.core.studio.python), "-m", "gamestudio.cli", "worker", "run"], cwd=s.core.home, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    seen = ""
    try:
        end = time.monotonic() + 60
        while time.monotonic() < end and seen not in ("Running", "Completed", "Failed", "NeedsReview"):
            seen = s.core.call("job", "status", "--id", j["job_id"])["status"]
    finally:
        tree = psutil.Process(w.pid).children(recursive=True) if w.poll() is None else []
        w.kill()
        w.wait(10)
    _, left = psutil.wait_procs(tree, timeout=10)
    if seen != "Running":
        return False, f"작업이 끝나기 전에 멈추지 못했다 (상태 {seen})", {"job_id": j["job_id"]}
    time.sleep(6)                                                            # the lease of the dead worker has to run out
    r, ev = _wait(s, j["job_id"])
    versions = [a["version"] for a in r["artifacts"]]
    good = r["status"] in ("Completed", "NeedsReview") and r["times"]["attempt_count"] == 2 and set(versions) == {1} and not left
    return good, f"worker 종료 뒤 {r['status']}, 시도 {r['times']['attempt_count']}회, 결과물 {len(versions)}개, 중복 {sum(v > 1 for v in versions)}개, 남은 프로세스 {len(left)}개", ev


TESTS = [
    ("damaged-artifact", "core", "등록 뒤 바뀐 결과물 사용", "작업이 artifact 오류로 끝난다", damaged),
    ("missing-artifact", "core", "사라진 결과물 사용", "작업이 artifact 오류로 끝난다", missing),
    ("duplicate-submission", "design", "같은 작업을 두 번 제출", "작업이 하나만 생긴다", duplicate),
    ("wrong-input", "world", "schema에 맞지 않는 입력", "실행하기 전에 거절한다", wrong_input),
    ("broken-spec", "design", "깨진 게임 명세", "validation 오류이고 결과물이 없다", bad_spec),
    ("job-timeout", "world", "제한 시간을 넘긴 작업", "TimedOut이고 결과물이 없다", timeout),
    ("studio-offline", "core", "꺼진 Studio에 작업 요청", "완료로 표시하지 않는다", offline),
    ("approval-gate", "design", "승인 없이 AI 호출 작업 실행", "사람을 기다리고 시작하지 않는다", approval),
    ("worker-crash", "world", "실제 작업 중 worker 강제 종료", "다음 worker가 한 번만 끝낸다", crash),
]
