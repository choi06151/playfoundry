"""Paths, errors, process and JSON helpers."""
from __future__ import annotations

import json
import os
import subprocess
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(os.environ.get("ECOSYSTEM_HOME") or Path(__file__).resolve().parents[2])
WORKSPACE, REPORTS = ROOT / "Workspace", ROOT / "Reports"


class EcoError(Exception):
    """An expected problem. exit_code: 1 a check failed, 2 bad input, 3 not found, 4 blocked."""

    def __init__(self, code: str, message: str, exit_code: int = 2, **details: Any):
        super().__init__(message)
        self.code, self.message, self.exit_code, self.details = code, message, exit_code, details


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def read_json(path: Path | str) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def write_text(path: Path | str, text: str) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    os.replace(tmp, p)
    return p


def write_json(path: Path | str, data: Any) -> Path:
    return write_text(path, json.dumps(data, ensure_ascii=False, indent=1, default=str) + "\n")


@contextmanager
def locked(path: Path | str, seconds: float = 20):
    """One process at a time. A lock that a dead process left behind is ignored after the waiting time."""
    lock, end = Path(f"{path}.lock"), time.monotonic() + seconds
    lock.parent.mkdir(parents=True, exist_ok=True)
    while True:
        try:
            os.close(os.open(lock, os.O_CREAT | os.O_EXCL))
            break
        except OSError:
            if time.monotonic() > end:
                break
            time.sleep(0.05)
    try:
        yield
    finally:
        lock.unlink(missing_ok=True)


def run(argv: list[str], cwd: Path | str | None = None, env: dict[str, str] | None = None, timeout: float = 60) -> dict[str, Any]:
    """Never raises for a program that fails: the caller records what happened. The whole process tree ends at the timeout."""
    import psutil
    start = time.monotonic()
    try:
        p = subprocess.Popen([str(a) for a in argv], cwd=cwd, env={**os.environ, "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1", **(env or {})}, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except OSError as e:
        return {"exit_code": None, "stdout": "", "stderr": str(e), "seconds": 0.0, "timed_out": False}
    timed_out = False
    try:
        out, err = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        try:
            for c in psutil.Process(p.pid).children(recursive=True):
                c.kill()
        except psutil.Error:
            pass
        p.kill()
        out, err = p.communicate()
    return {"exit_code": p.returncode, "stdout": out.decode("utf-8", "replace"), "stderr": err.decode("utf-8", "replace"), "seconds": round(time.monotonic() - start, 2), "timed_out": timed_out}


def tail(text: str, n: int = 800) -> str:
    return text.strip()[-n:]
