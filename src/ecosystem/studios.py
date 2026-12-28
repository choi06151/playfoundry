"""Where the studios are and what state they are in. Everything here only reads the studios' folders."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from .util import ROOT, WORKSPACE, EcoError, read_json, run

SNAPSHOTS = WORKSPACE / "snapshots"
# Results, engine projects and logs of a studio. They are not its implementation and may be large.
DATA_DIRS = {"Output", "Projects", "Logs", "logs", "Workspace", "workspace", "Reports", "Preview", "Prototypes", "Library", "Models"}


@dataclass
class Studio:
    key: str
    title: str
    root: Path | None
    found_by: str
    cfg: dict[str, Any] = field(default_factory=dict)

    @property
    def core_id(self) -> str | None:
        return self.cfg.get("core_id")

    @property
    def python(self) -> Path | None:
        p = self.root / (".venv/Scripts/python.exe" if os.name == "nt" else ".venv/bin/python") if self.root else None
        return p if p and p.is_file() else None

    @property
    def manifest(self) -> dict[str, Any] | None:
        f = self.root / "STUDIO_MANIFEST.json" if self.root else None
        try:
            return read_json(f) if f and f.is_file() else None
        except ValueError:
            return None


def config() -> dict[str, Any]:
    c = yaml.safe_load((ROOT / "Config/ecosystem.yaml").read_text(encoding="utf-8"))
    local = ROOT / "Config/ecosystem.local.yaml"
    if local.is_file():
        user = yaml.safe_load(local.read_text(encoding="utf-8")) or {}
        for k, v in (user.get("studios") or {}).items():
            c["studios"].setdefault(k, {}).update(v)
        c["limits"].update(user.get("limits") or {})
        c["projects_root"] = user.get("projects_root", c["projects_root"])
    return c


def _discover(folder: str, base: Path) -> list[Path]:
    """Only the folders directly below projects_root are looked at, never the whole disk."""
    own = ROOT.resolve()
    return [d for d in sorted(base.iterdir()) if d.is_dir() and d.resolve() != own and re.search(folder, d.name)] if base.is_dir() else []


def studios() -> dict[str, Studio]:
    c = config()
    base = (ROOT / c["projects_root"]).resolve()
    out: dict[str, Studio] = {}
    registry: dict[str, str] = {}
    for key, s in c["studios"].items():                                      # 'core' is first, so its registry is known for the others
        root, by = None, "not found"
        if v := os.environ.get(s.get("env", "")):
            root, by = Path(v), f"env {s['env']}"
        elif v := s.get("root_path"):
            root, by = (ROOT / v).resolve(), "local config"
        elif v := registry.get(s.get("core_id", "")):
            root, by = Path(v), "Core config/studios.yaml"
        elif s.get("folder"):
            hits = _discover(s["folder"], base)
            if len(hits) == 1:
                root, by = hits[0], "discovered"
            elif hits:
                by = f"ambiguous: {', '.join(h.name for h in hits)}"
        if root and not root.is_dir():
            root, by = None, f"{by}: folder is missing"
        out[key] = Studio(key, s["title"], root, by, s)
        if key == "core" and root and (f := root / "config/studios.yaml").is_file():
            registry = {x["id"]: x["root_path"] for x in (yaml.safe_load(f.read_text(encoding="utf-8")) or {}).get("studios", []) if x.get("root_path")}
    return out


def get(key: str) -> Studio:
    all_ = studios()
    s = all_.get(key) or next((x for x in all_.values() if x.core_id == key), None)
    if not s:
        raise EcoError("UNKNOWN_STUDIO", f"'{key}' studio는 없다. 가능한 값: {', '.join(all_)}", 3)
    return s


# --- source set ----------------------------------------------------------------------------------------------------

def source_files(root: Path) -> list[str]:
    """Files that make up the implementation: known to git or new, not ignored, not in a data folder."""
    r = run(["git", "-c", "core.quotepath=off", "-C", str(root), "ls-files", "-co", "--exclude-standard", "-z"])
    if r["exit_code"] != 0:
        return []
    return sorted(f for f in r["stdout"].split("\0") if f and f.split("/")[0] not in DATA_DIRS and (root / f).is_file())


def fingerprint(root: Path, files: list[str] | None = None) -> str:
    """Identity of a source state. Most studios have no commit of their work yet, so a commit hash would identify nothing."""
    h = hashlib.sha256()
    for f in files if files is not None else source_files(root):
        try:
            h.update(f.encode() + b"\0" + hashlib.sha256((root / f).read_bytes()).digest())
        except OSError:
            continue
    return h.hexdigest()[:12]


def git_bash() -> str:
    """Git's bash. Plain 'bash' may start WSL on Windows."""
    git = Path(shutil.which("git") or "git").resolve()
    return next((str(d / "bin/bash.exe") for d in git.parents if (d / "bin/bash.exe").is_file()), "bash")


def git_state(root: Path) -> dict[str, Any]:
    def g(*a: str) -> str:
        r = run(["git", "-c", "core.quotepath=off", "-C", str(root), *a])
        return r["stdout"].strip() if r["exit_code"] == 0 else ""
    dirty = [x for x in g("status", "--porcelain", "-uall").splitlines() if x]
    return {"branch": g("branch", "--show-current"), "commit": g("rev-parse", "HEAD")[:12], "commits": int(g("rev-list", "--count", "HEAD") or 0), "tracked_files": len(g("ls-files").splitlines()), "uncommitted_files": len(dirty)}


@lru_cache
def _processes() -> list[tuple[str, str]]:
    import psutil
    rows = []
    for p in psutil.process_iter(["name", "cmdline", "cwd"]):
        text = " ".join(p.info["cmdline"] or []) + " " + (p.info["cwd"] or "")
        rows.append((p.info["name"] or "", text.replace("\\", "/")))
    return rows


def activity(root: Path, files: list[str], minutes: float) -> dict[str, Any]:
    """Is somebody working here right now? Recently changed sources, or a program that runs in or on this folder."""
    newest = max(((root / f).stat().st_mtime for f in files if (root / f).exists()), default=0)
    path = root.as_posix()
    procs = sorted({n for n, t in _processes() if path + "/" in t or t.rstrip("/").endswith(path)})
    age = (time.time() - newest) / 60 if newest else None
    return {"active": bool(procs) or (age is not None and age < minutes), "minutes_since_change": round(age, 1) if age is not None else None, "processes": procs}


def inventory(only: str | None = None) -> list[dict[str, Any]]:
    minutes = config()["limits"]["active_minutes"]
    _processes.cache_clear()
    _processes()

    def one(s: Studio) -> dict[str, Any]:
        row: dict[str, Any] = {"studio": s.key, "title": s.title, "root": str(s.root) if s.root else None, "found_by": s.found_by}
        if not s.root:
            return row | {"state": "Missing"}
        files = source_files(s.root)
        m = s.manifest or {}
        caps = m.get("capabilities")
        core_format = isinstance(caps, list) and bool(m.get("studio_id"))
        row |= {"git": git_state(s.root), "source_files": len(files), "fingerprint": fingerprint(s.root, files) if files else None, "activity": activity(s.root, files, minutes),
                "docs": [f for f in ("README.md", "AGENTS.md", "CLAUDE.md", "STUDIO_MANIFEST.json") if (s.root / f).is_file()],
                "manifest": {"present": bool(m), "core_format": core_format, "capabilities": len(caps) if isinstance(caps, list) else 0},
                "agents": len(list((s.root / ".claude/agents").glob("*.md"))), "skills": len([*(s.root / ".claude/skills").glob("*/SKILL.md"), *(s.root / "skills").glob("*/SKILL.md")]),
                "schemas": len([f for f in files if f.endswith(".json") and "schema" in f.lower() and not f.startswith(("Tests", "tests"))]),
                "test_files": len([f for f in files if re.search(r"(^|/)tests?/", f, re.I) and f.endswith((".py", ".cs", ".js", ".mjs", ".ts"))]),
                "mcp": mcp_command(s) is not None, "environment": bool(s.python) or s.key == "world"}
        code = [f for f in files if f.endswith((".py", ".cs", ".ts", ".js", ".mjs"))]
        row["state"] = "Not Implemented" if not files else "In Development" if not code or not (m or s.key in ("core", "orchestrator")) else "Implemented"
        return {"studio": s.key, "title": s.title, "state": row["state"], **row}
    with ThreadPoolExecutor(11) as pool:
        return list(pool.map(one, [s for s in studios().values() if not only or s.key == only]))


def mcp_command(s: Studio) -> list[str] | None:
    """The command the studio itself publishes for its MCP server, started with its existing environment."""
    if not s.root:
        return None
    m = s.manifest or {}
    if s.key == "core":
        return [str(s.python), "-m", "gamestudio.cli", "mcp", "serve"] if s.python else None
    if s.key == "world":
        exe = next(iter(sorted((s.root / "src/WorldStudio.Cli/bin").glob("*/*/worldstudio.exe"), key=lambda p: -p.stat().st_mtime)), None)
        return [str(exe), "mcp", "--mode", "readonly", "--root", str(s.root)] if exe else None
    spec: dict[str, Any] | None = None
    if (f := s.root / ".mcp.json").is_file():
        try:
            spec = next(iter(read_json(f).get("mcpServers", {}).values()), None)
        except ValueError:
            spec = None
    spec = spec or (m.get("launch") or {}).get("mcp")
    args = [str(a) for a in (spec or {}).get("args", [])]
    scripts = s.root / ".venv/Scripts"
    if args[:1] == ["run"]:                                                  # 'uv run x mcp' may change the studio's environment; its installed program does not
        args = [a for a in args[1:] if not a.startswith("--")]
        exe = scripts / f"{args[0]}.exe"
        return [str(exe), *args[1:]] if exe.is_file() else None
    if spec and spec.get("command"):
        c = s.root / spec["command"]
        return [str(c if c.is_file() else spec["command"]), *args]
    if "mcp" in (m.get("protocols") or []):
        module = {"ui": "uistudio.cli"}.get(s.key)
        return [str(s.python), "-m", module, "mcp"] if module and s.python else None
    return None


# --- snapshot ------------------------------------------------------------------------------------------------------

def snapshot(s: Studio) -> dict[str, Any]:
    """Copy the sources to our own workspace. Tests run on this copy: its state is fixed and the studio's folder stays untouched."""
    assert s.root
    live = source_files(s.root)
    if not live:
        raise EcoError("NOTHING_TO_SNAPSHOT", f"{s.title}: 구현된 파일이 없다", 4)
    size = sum((s.root / f).stat().st_size for f in live)
    if size > 300e6:
        raise EcoError("SNAPSHOT_TOO_LARGE", f"{s.title}: 소스가 {size / 1e6:.0f} MB라서 복사하지 않는다", 4)
    base = SNAPSHOTS / s.key
    tag = fingerprint(s.root, live)
    done = base / tag
    if not (done / ".complete").is_file():
        tmp = base / f"tmp-{os.getpid()}"
        shutil.rmtree(tmp, ignore_errors=True)
        for f in live:
            (tmp / f).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(s.root / f, tmp / f)
        tag = fingerprint(tmp, live)                                          # sources may change while they are copied: name the copy after what it holds
        done = base / tag
        (tmp / ".complete").write_text(json.dumps({"source": str(s.root), "files": len(live)}), encoding="utf-8")
        if done.exists():
            shutil.rmtree(tmp)
        else:
            tmp.rename(done)
    os.utime(done)
    for key, folder in s.cfg.get("reads", {}).items():                       # files that this studio reads from a sibling folder ('../X/Schemas'): a copy, so nothing leads back to the original
        other = studios()[key].root
        if other and (other / folder).is_dir():
            shutil.copytree(other / folder, base / other.name / folder, dirs_exist_ok=True)
    for old in sorted((d for d in base.iterdir() if re.fullmatch(r"[0-9a-f]{12}|tmp-\d+", d.name)), key=lambda d: -d.stat().st_mtime)[2:]:  # our own copies: the newest, and one that another run may still use
        if time.time() - old.stat().st_mtime > 3600:                         # a long run may still be inside it
            shutil.rmtree(old, ignore_errors=True)
    return {"studio": s.key, "path": str(done), "fingerprint": tag, "files": len(live), "mb": round(size / 1e6, 1)}
