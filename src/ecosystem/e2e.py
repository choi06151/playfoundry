"""Level 5: a request in words -> Master Orchestrator -> Core -> studios -> files.

The orchestrator runs unchanged, from a copy. It talks to a Core server with a home of its own on a local port that we start and stop."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

import psutil
import yaml

from . import artifacts, studios as st
from .harness import FIXTURES, Session
from .util import WORKSPACE, run, tail, write_json

PORT = 8717
REQUEST = "펭귄을 새총처럼 당겨서 멀리 날려 보내는 모바일 물리 캐주얼 게임의 프로토타입을 만들어줘. UI와 사운드도."


def _alive() -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/api/v1/health", timeout=2) as r:
            return json.load(r).get("status") == "ok"
    except (OSError, ValueError):
        return False


def orchestrator(s: Session) -> None:
    title, tid = "자연어 요청 -> Orchestrator -> Core -> Studio들 -> 파일", "e2e:orchestrator"
    g = st.studios()["orchestrator"]
    used = ["core", "orchestrator", "design", "ui", "audio", "development"]
    if not g.root or not (g.root / "gamemaster/cli.py").is_file():
        s.add(tid, 5, title, "blocked", studios=["orchestrator"], reason="Orchestrator에 실행할 코드가 없다", code="STUDIO_NOT_USABLE")
        return
    snap = st.snapshot(g)
    s.sources["orchestrator"] = snap["fingerprint"]
    root, home = Path(snap["path"]), WORKSPACE / "e2e-home"
    entries = [e for e in yaml.safe_load((s.core.home / "config/studios.yaml").read_text(encoding="utf-8"))["studios"] if e["id"] != "integration-bridge"]
    cfg = write_json(home / "orchestrator.json", {"core_root": str(s.core.studio.root), "core_home": str(home), "port": PORT, "studios": entries, "expected_studios": {}, "limits": {"max_repair_rounds": 1, "run_timeout_seconds": 900}})
    write_json(home / "config/studios.yaml", {"studios": entries})
    (home / "config/core.yaml").write_text(f"port: {PORT}\nworker_capacity: 3\n", encoding="utf-8")
    env = {"GAMEMASTER_CONFIG": str(cfg), "PYTHONPATH": str(root), "GAMESTUDIO_HOME": str(home)}

    def gm(*args: str, timeout: float = 900) -> dict[str, Any]:
        r = run([sys.executable, "-m", "gamemaster.cli", *args], cwd=root, env=env, timeout=timeout)
        try:
            data = json.loads(r["stdout"])
        except ValueError:
            data = {"error": {"code": "NOT_JSON", "message": tail(r["stdout"] + r["stderr"])}}
        return {"exit_code": r["exit_code"], "data": data}
    if _alive():
        s.add(tid, 5, title, "blocked", studios=used, reason=f"포트 {PORT}에 이미 다른 Core 서버가 있다", code="PORT_IN_USE")
        return
    start = time.monotonic()
    server = subprocess.Popen([str(s.core.studio.python), "-m", "gamestudio.cli", "server", "start"], cwd=home, env={**os.environ, **env, "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"}, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        while not _alive() and time.monotonic() - start < 90 and server.poll() is None:
            time.sleep(0.5)
        found = gm("studios", "health", timeout=240)
        plan = gm("plan", "--request", REQUEST, "--spec", str(FIXTURES / "penguin_design.json"))
        rec = gm("workflow", "execute", "--plan", plan["data"].get("plan_id", "none"))["data"]
    finally:
        for c in psutil.Process(server.pid).children(recursive=True) if server.poll() is None else []:
            c.kill()
        server.kill()
        server.wait(10)
    seconds = time.monotonic() - start
    write_json(WORKSPACE / "runs" / s.id / "orchestrator.json", {"health": found, "plan": plan, "record": rec})
    tasks: dict[str, str] = rec.get("tasks") or {}
    done = [t for t, v in tasks.items() if v == "Completed"]
    waiting = {t: v for t, v in tasks.items() if v != "Completed"} | {t: "skipped" for t in rec.get("skipped") or []}
    files = _files(rec, home)
    checks = [artifacts.check_file(f) for f in files]
    broken = [f"{f.name}: {p}" for f, c in zip(files, checks) for p in c["problems"]]
    verdict = (rec.get("quality") or {}).get("verdict")
    problems = ([f"{plan['data'].get('error') or rec.get('error')}"] if not tasks else []) + [f"{t}: {json.dumps(v, ensure_ascii=False)[:300]}" for t, v in (rec.get("failures") or {}).items()] + broken
    if tasks and len(rec.get("studios_used") or []) < 3:
        problems.append(f"연결된 Studio가 {rec.get('studios_used')}뿐이다")
    ev = {"request": REQUEST, "tasks": tasks, "studios_used": rec.get("studios_used"), "verdict": verdict, "not_done": waiting, "files": [{"file": f.name, **c} for f, c in zip(files, checks)][:60], "contains_mock": rec.get("contains_mock")}
    s.add(tid, 5, title, "failed" if problems or not done else "passed", studios=used, reason="; ".join(problems)[:1500] or (f"게임 빌드까지는 가지 않았다. Orchestrator의 판정은 {verdict}이다. 남은 작업: {', '.join(f'{k}({v})' for k, v in waiting.items())}" if waiting else ""), code="WORKFLOW_FAILED" if problems else "", evidence=ev, seconds=seconds, mock=bool(rec.get("contains_mock")),
          expected="승인이 필요 없는 작업이 모두 끝나고 실제 파일이 남는다", actual=f"완료 {len(done)}개, 남음 {len(waiting)}개, 파일 {len(files)}개, 판정 {verdict}")


def _files(rec: dict[str, Any], home: Path) -> list[Path]:
    """Files that Core stored for this run. The record only names artifact ids, so ask for the ones below this project."""
    pid = rec.get("project_id")
    base = home / "workspace/projects" / str(pid)
    return [f for f in base.rglob("*") if f.is_file() and f.suffix.lower() in {".json", ".png", ".wav", ".ogg", ".glb", ".zip"}] if pid and base.is_dir() else []


def production(s: Session) -> None:
    """A finished game: what stands between here and there, checked now and not assumed."""
    missing = [s.usable(k)[1] for k in ("qa",) if not s.usable(k)[0]]
    cap = s.caps.get("development.build_prototype") or {}
    if cap.get("approval_policy") not in (None, "never"):
        missing.append(f"development.build_prototype은 사용자 승인이 필요하다 (승인 정책 {cap['approval_policy']}, Studio 추정 비용 {cap.get('estimated_cost') or '표시 없음'})")
    s.add("e2e:game-production", 5, "요청 -> 실제 게임 빌드 -> QA -> 마케팅", "blocked", studios=["development", "marketing"], code="NEEDS_USER_OR_STUDIO", reason="; ".join(missing) or "실행하는 시험이 아직 없다", expected="실행되는 빌드, QA 결과, 스토어 자료")


def run_all(s: Session) -> None:
    orchestrator(s)
    production(s)
