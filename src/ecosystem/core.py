"""Studio Core, used through its own command line. We keep a separate Core home, so the user's Core database, projects and
registrations are never touched. Jobs, artifacts, workflows, retries and approvals are Core's work and are not repeated here."""
from __future__ import annotations

import json
import os
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import psutil
import yaml

from . import studios as st
from .util import ROOT, WORKSPACE, EcoError, run, tail, write_json, write_text

BRIDGE = ROOT / "Integration/Bridge"
END = {"Completed", "Failed", "TimedOut", "Cancelled", "NeedsReview", "WaitingForApproval", "Interrupted"}


def free_mb() -> int:
    return shutil.disk_usage(ROOT).free // 2**20


def engine_room() -> str:
    """'' when a game engine can be started without pushing other work out of memory or off the disk."""
    limits, memory = st.config()["limits"], psutil.virtual_memory().available // 2**20
    return f"디스크 여유 {free_mb()} MB, 필요 {limits['engine_free_disk_mb']} MB" if free_mb() < limits["engine_free_disk_mb"] else f"여유 메모리 {memory} MB, 필요 {limits['engine_free_memory_mb']} MB" if memory < limits["engine_free_memory_mb"] else ""


class Core:
    def __init__(self, home: Path | None = None):
        s = st.studios()["core"]
        if not s.python:
            raise EcoError("CORE_NOT_AVAILABLE", "Studio Core의 실행 환경(.venv)을 찾지 못했다", 4)
        self.studio, self.home = s, home or WORKSPACE / "core-home"
        self.home.mkdir(parents=True, exist_ok=True)
        self.snapshots: dict[str, dict[str, Any]] = {}
        self.env = {"GAMESTUDIO_HOME": str(self.home)}

    def snapshot(self, s: st.Studio) -> dict[str, Any]:
        return st.snapshot(s)

    def call(self, *args: str, timeout: float = 120, ok_only: bool = True) -> Any:
        r = run([str(self.studio.python), "-m", "gamestudio.cli", "--json", *args], cwd=self.home, env=self.env, timeout=timeout)
        try:
            data = json.loads(r["stdout"]) if r["stdout"].strip() else None
        except ValueError:
            data = {"raw": tail(r["stdout"])}
        if r["exit_code"] != 0 and ok_only:
            raise EcoError("CORE_CALL_FAILED", f"gamestudio {' '.join(args[:2])}: {tail(r['stderr'] or r['stdout'], 600)}", 1, response=data)
        return data if ok_only else {"exit_code": r["exit_code"], "data": data, "stderr": tail(r["stderr"])}

    # --- setup ------------------------------------------------------------------------------------------------------

    def options(self, s: st.Studio, root: Path) -> dict[str, Any]:
        """Run the copied sources with the studio's own installed environment."""
        env = {"PYTHONPATH": str(root / s.cfg.get("src", "src")), "PYTHONDONTWRITEBYTECODE": "1"}
        if h := s.cfg.get("home_env"):
            env[h] = str(root)
        for key, name in s.cfg.get("calls", {}).items():                     # a studio that runs another studio's commands gets the copy of it, never the original folder
            other = st.get(key)
            if other.root and other.python and st.source_files(other.root):
                env |= {f"{name}_ROOT": self.snapshot(other)["path"], f"{name}_PYTHON": str(other.python)}
        return {"executables": {"python": str(s.python)}, "env": env}

    def connect(self, only: set[str] | None = None) -> dict[str, dict[str, Any]]:
        """Take snapshots and register every studio that can be registered. Returns the result for each studio."""
        entries, out = [], {}
        for s in st.studios().values():
            if s.key == "core" or not s.core_id or (only and s.key not in only):
                continue
            if not s.root or not st.source_files(s.root):
                out[s.key] = {"ok": False, "status": "Not Implemented", "reason": "구현된 파일이 없다"}
                continue
            if s.cfg.get("adapter"):
                self.snapshots[s.key] = {"fingerprint": st.fingerprint(s.root), "path": str(s.root), "live": True}
                entries.append({"id": s.core_id, "adapter": s.cfg["adapter"], "root_path": s.root.as_posix()})
                continue
            m = s.manifest
            if not (m and m.get("studio_id") and isinstance(m.get("capabilities"), list)):
                out[s.key] = {"ok": False, "status": "Not Ready", "reason": "Core 형식의 STUDIO_MANIFEST.json이 아직 없다"}
                continue
            if not s.python:
                out[s.key] = {"ok": False, "status": "Not Ready", "reason": "실행 환경(.venv)이 없다"}
                continue
            snap = self.snapshots[s.key] = self.snapshot(s)
            entries.append({"id": m["studio_id"], "root_path": Path(snap["path"]).as_posix(), "options": self.options(s, Path(snap["path"]))})
        if (BRIDGE / "STUDIO_MANIFEST.json").is_file():
            import sys
            entries.append({"id": "integration-bridge", "root_path": BRIDGE.as_posix(), "options": {"executables": {"python": sys.executable}}})
        write_text(self.home / "config/studios.yaml", "# 통합 시험이 만든 파일. 사용자의 Core 설정이 아니다.\n" + yaml.safe_dump({"studios": entries}, allow_unicode=True, sort_keys=False))
        by_id = {s.core_id: s.key for s in st.studios().values() if s.core_id}
        for r in self.call("studio", "sync", timeout=300):
            out[by_id.get(r["studio_id"], r["studio_id"])] = {"ok": r["ok"], "status": r.get("status", "Rejected"), "reason": (r.get("error") or {}).get("message", "")}
        return out

    def health(self, studio_ids: list[str]) -> dict[str, dict[str, Any]]:
        """Each studio's own doctor, side by side: one after the other takes more than half a minute."""
        def one(sid: str) -> dict[str, Any]:
            r = self.call("studio", "health", "--id", sid, timeout=180, ok_only=False)
            d = r["data"][0] if isinstance(r["data"], list) and r["data"] else r["data"]
            return d if isinstance(d, dict) and "status" in d else {"status": "Unknown", "message": str(_error(r))[:300]}
        with ThreadPoolExecutor(4) as pool:
            return dict(zip(studio_ids, pool.map(one, studio_ids)))

    def capabilities(self) -> list[dict[str, Any]]:
        return self.call("capability", "search")

    def project(self, name: str) -> str:
        return self.call("project", "create", "--name", name)["project_id"]

    # --- work -------------------------------------------------------------------------------------------------------

    def _spec(self, name: str, data: Any) -> str:
        return str(write_json(self.home / "requests" / f"{name}.json", data))

    def submit(self, spec: dict[str, Any], tag: str = "job") -> dict[str, Any]:
        """A refused submission is a result, too."""
        r = self.call("job", "submit", "--spec", self._spec(tag, spec), ok_only=False)
        if r["exit_code"] != 0 and not (isinstance(r["data"], dict) and r["data"].get("job_id")):
            return {"job_id": None, "status": "Refused", "error": _error(r)}
        return r["data"]

    def work(self, timeout: float = 900) -> None:
        """One worker until nothing is left to do. A worker of an earlier run that is still alive would take our jobs."""
        lock = self.home / "worker.pid"
        if lock.is_file() and (pid := int(lock.read_text() or 0)) != os.getpid() and psutil.pid_exists(pid):
            raise EcoError("HARNESS_BUSY", f"다른 통합 시험(pid {pid})이 실행 중이다", 4)
        lock.write_text(str(os.getpid()))
        try:
            self.call("worker", "run", "--until-idle", "--capacity", "3", timeout=timeout, ok_only=False)
        finally:
            lock.unlink(missing_ok=True)

    def result(self, job_id: str) -> dict[str, Any]:
        return self.call("job", "result", "--id", job_id)

    def register(self, project_id: str, name: str, kind: str, file: Path) -> dict[str, Any]:
        r = self.call("artifact", "register", *_register_args(self, project_id, name, kind, file), ok_only=False)
        if r["exit_code"] != 0:
            raise EcoError("REGISTER_FAILED", str(_error(r)), 1)
        return r["data"]


def _register_args(core: Core, project_id: str, name: str, kind: str, file: Path) -> list[str]:
    """Core only accepts files inside its own folders, so fixtures are copied there first."""
    dst = core.home / "workspace/projects" / project_id / "fixtures" / file.name
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(file, dst)
    return ["--spec", core._spec("artifact", {"project_id": project_id, "name": name, "artifact_type": kind, "file_path": str(dst)})]


def _error(r: dict[str, Any]) -> dict[str, Any]:
    d = r["data"]
    e = d.get("error", d) if isinstance(d, dict) else None
    if not e:
        try:
            e = json.loads(r["stderr"].splitlines()[-1])
            e = e.get("error", e)
        except (ValueError, IndexError, AttributeError):
            e = {"code": "UNKNOWN", "message": r["stderr"]}
    return e
