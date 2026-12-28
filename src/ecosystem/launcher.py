"""Starts what is needed and stops only what it started. MCP servers of the studios are stdio programs: their client starts them on demand."""
from __future__ import annotations

import os
import subprocess
import sys
import time
import urllib.request
from typing import Any

import psutil

from . import studios as st
from .util import WORKSPACE, EcoError, now, read_json, write_json

STATE = WORKSPACE / "services.json"
_BREAK = "import ctypes,sys,time\nk=ctypes.windll.kernel32\nk.FreeConsole()\nok=k.AttachConsole(int(sys.argv[1]))\nk.SetConsoleCtrlHandler(None,True)\nok=ok and k.GenerateConsoleCtrlEvent(1,int(sys.argv[1]))\ntime.sleep(1)\nsys.exit(0 if ok else 1)"


def _services() -> dict[str, dict[str, Any]]:
    """The way in which each project is started by its own documentation."""
    core, orch = st.studios()["core"], st.studios()["orchestrator"]
    out: dict[str, dict[str, Any]] = {}
    if core.root and core.python:
        out["core"] = {"argv": [str(core.python), "-m", "gamestudio.cli", "server", "start"], "cwd": core.root, "env": {}, "port": int(os.environ.get("GAMESTUDIO_PORT", 8710)), "what": "Studio Core: 대시보드, REST, MCP, worker"}
        if orch.root and (f := orch.root / "config/orchestrator.json").is_file():                     # the orchestrator works through a Core with a home of its own
            cfg = read_json(f)
            home = (orch.root / cfg["core_home"]).resolve()
            out["orchestrator"] = {"argv": [sys.executable, "-m", "gamemaster.cli", "server", "start"], "cwd": orch.root, "env": {"PYTHONPATH": str(orch.root)}, "port": cfg["port"], "what": f"Orchestrator용 Core ({home.name})", "detaches": True}
    return out


def _state() -> dict[str, Any]:
    return read_json(STATE) if STATE.is_file() else {}


def _up(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/v1/health", timeout=2) as r:
            return r.status == 200
    except OSError:
        return False


def _listener(port: int) -> int | None:
    return next((c.pid for c in psutil.net_connections("tcp") if c.laddr and c.laddr.port == port and c.status == psutil.CONN_LISTEN and c.pid), None)


def _alive(x: dict[str, Any]) -> bool:
    try:
        return psutil.Process(x["pid"]).create_time() == x["started"]
    except psutil.Error:
        return False


def status() -> list[dict[str, Any]]:
    known = _state()
    return [{"service": n, "what": s["what"], "port": s["port"], "answers": _up(s["port"]), "started_by_us": n in known and _alive(known[n])} for n, s in _services().items()]


def start(names: list[str] | None = None, wait: float = 90, open_browser: bool = False) -> dict[str, Any]:
    services, state, out = _services(), _state(), []
    for n in names or ["core"]:
        if n not in services:
            raise EcoError("UNKNOWN_SERVICE", f"'{n}' 서비스는 없다. 가능한 값: {', '.join(services)}", 3)
        s = services[n]
        if _up(s["port"]):
            out.append({"service": n, "result": "already running", "port": s["port"]})
            continue
        if pid := _listener(s["port"]):
            raise EcoError("PORT_IN_USE", f"포트 {s['port']}를 다른 프로그램(pid {pid})이 쓰고 있다", 4)
        flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        argv = s["argv"] + (["--open"] if open_browser and n == "core" else [])
        # Core prints a link with the operator token, so its output is not kept. It writes its own log files.
        p = subprocess.Popen(argv, cwd=s["cwd"], env={**os.environ, "PYTHONUTF8": "1", **s["env"]}, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags, start_new_session=os.name != "nt")
        end = time.monotonic() + wait
        while not _up(s["port"]):
            if time.monotonic() > end or (p.poll() not in (None, 0)):
                _stop_tree(p.pid)
                raise EcoError("START_FAILED", f"{n}이 {wait:.0f}초 안에 응답하지 않았다. 기록은 그 서비스의 logs 폴더에 있다", 1)
            time.sleep(0.5)
        pid = _listener(s["port"]) if s.get("detaches") else p.pid
        state[n] = {"pid": pid, "started": psutil.Process(pid).create_time(), "at": now()}
        write_json(STATE, state)
        out.append({"service": n, "result": "started", "port": s["port"], "pid": pid})
    return {"services": out}


def _stop_tree(pid: int) -> str:
    """Ask first, so that Core can finish its writes; force only when it does not end."""
    try:
        p = psutil.Process(pid)
    except psutil.Error:
        return "already stopped"
    tree = [p, *p.children(recursive=True)]
    if os.name == "nt":
        subprocess.run([sys.executable, "-c", _BREAK, str(pid)], creationflags=subprocess.CREATE_NO_WINDOW, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        p.terminate()
    _, left = psutil.wait_procs(tree, timeout=20)
    for x in left:
        try:
            x.kill()
        except psutil.Error:
            pass
    return "forced" if left else "stopped"


def stop(names: list[str] | None = None) -> dict[str, Any]:
    state, out = _state(), []
    for n in names or list(state):
        x = state.pop(n, None)
        if not x or not _alive(x):
            out.append({"service": n, "result": "우리가 시작한 프로세스가 없다" if not x else "이미 끝났다"})
            continue
        out.append({"service": n, "result": _stop_tree(x["pid"])})
    write_json(STATE, state)
    return {"services": out}
