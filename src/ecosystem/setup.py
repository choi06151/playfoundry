"""Install all studios on a computer: programs, repositories, environments, Core registration. Safe to run again.

Existing folders, configuration and databases are never changed: what does not fit is reported as something for the person to decide."""
from __future__ import annotations

import os
import re
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable

import yaml

from . import analysis, studios as st
from .util import ROOT, WORKSPACE, EcoError, read_json, run, tail, write_json, write_text

STATE = WORKSPACE / "setup.json"
HUB = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Unity Hub/Unity Hub.exe"


def plan() -> dict[str, Any]:
    return yaml.safe_load((ROOT / "Config/install.yaml").read_text(encoding="utf-8"))


def base() -> Path:
    return (ROOT / st.config()["projects_root"]).resolve()


def say(text: str) -> None:
    print(text, file=sys.stderr, flush=True)                                 # stdout stays free for --json


def git(folder: Path, *args: str, timeout: float = 60) -> dict[str, Any]:
    return run(["git", "-C", str(folder), *args], timeout=timeout)


# --- programs ---------------------------------------------------------------------------------------------------------

def _version(text: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", text)[:3])


def tools() -> list[dict[str, Any]]:
    found, out = analysis.tools(), []
    if found.get("dotnet"):                                                  # 'dotnet --version' names the newest SDK, but a project may need an older one that is installed beside it
        found["dotnet"] = ", ".join(x.split()[0] for x in run(["dotnet", "--list-sdks"])["stdout"].splitlines() if x.strip()) or None
    for name, t in plan()["tools"].items():
        have = found.get(name)
        if not have:
            state = "missing"
        elif want := t.get("exact"):
            state = "ok" if want in have.split(", ") else "wrong version"
        elif want := t.get("major"):
            state = "ok" if any(v.startswith(f"{want}.") for v in have.split(", ")) else "wrong version"
        else:
            state = "ok" if not t.get("min") or not _version(have) or _version(have) >= _version(t["min"]) else "too old"
        out.append({"tool": name, "state": state, "found": have, "wanted": t.get("exact") or (f"{t['major']}.x" if t.get("major") else None) or (f"{t['min']} 이상" if t.get("min") else "아무 버전"), "need": t["need"], "why": t["why"]})
    return out


def install_command(name: str) -> list[list[str]]:
    t = plan()["tools"][name]
    winget = [["winget", "install", "-e", "--id", t["winget"], "--accept-source-agreements", "--accept-package-agreements"]]
    if name != "unity":
        return winget
    modules = [x for m in t["modules"] for x in ("--module", m)]
    return ([] if HUB.is_file() else winget) + [[str(HUB), "--", "--headless", "install", "--version", t["exact"], "--changeset", t["changeset"], *modules]]


def _refresh_path() -> None:
    """A program that was installed a moment ago is only on the PATH of new windows."""
    if os.name != "nt":
        return
    import winreg
    parts = [os.environ.get("PATH", "")]
    for root, key in ((winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"), (winreg.HKEY_CURRENT_USER, "Environment")):
        try:
            with winreg.OpenKey(root, key) as k:
                parts.append(os.path.expandvars(winreg.QueryValueEx(k, "Path")[0]))
        except OSError:
            pass
    os.environ["PATH"] = os.pathsep.join(dict.fromkeys(p for x in parts for p in x.split(os.pathsep) if p))


def install_tools(names: list[str]) -> list[dict[str, Any]]:
    out = []
    for name in names:
        problem = ""
        for cmd in install_command(name):
            say(f"  설치 중: {name}")
            r = run(cmd, timeout=7200)
            if r["exit_code"] != 0:
                problem = tail(r["stderr"] or r["stdout"], 400)
                break
        out.append({"step": f"프로그램 {name}", "status": "failed" if problem else "done", "detail": problem})
    _refresh_path()
    return out


# --- repositories -----------------------------------------------------------------------------------------------------

def source_of(given: str | None) -> str | None:
    """Where the repositories are: next to the one that this copy came from, unless given."""
    if given:
        return given.rstrip("/\\")
    r = git(ROOT, "remote", "get-url", "origin")
    url = r["stdout"].strip()
    return re.split(r"[/\\][^/\\]+$", url)[0] if r["exit_code"] == 0 and re.search(r"[/\\]", url) else None


def fetch(key: str, source: str | None, update: bool) -> dict[str, Any]:
    s = plan()["studios"][key]
    folder = base() / s["folder"]
    step = f"{s['folder']}: 받기"
    if folder.is_dir() and any(folder.iterdir()):
        if not update:
            return {"step": step, "status": "kept", "detail": "이미 있어서 그대로 둔다"}
        if not git(folder, "remote")["stdout"].strip():
            return {"step": step, "status": "kept", "detail": "원격 저장소가 없어 새 버전을 받을 곳이 없다"}
        if s.get("records"):                                                  # tools write these; the new version brings its own
            git(folder, "checkout", "--", *s["records"])
        r = git(folder, "pull", "--ff-only", timeout=1800)                    # git keeps the user's changes, and refuses if the new version touches the same files
        if r["exit_code"] == 0:
            return {"step": step, "status": "done", "detail": tail(r["stdout"], 300)}
        if "would be overwritten" in r["stderr"]:
            return {"step": step, "status": "kept", "detail": "새 버전이 직접 고친 파일을 바꾸려 해서 받지 않았다", "todo": f"{s['folder']}: 고친 파일을 다른 곳에 복사하고 되돌린 뒤 다시 --update\n{tail(r['stderr'], 600)}"}
        return {"step": step, "status": "failed", "detail": tail(r["stderr"], 300)}
    if not source:
        return {"step": step, "status": "failed", "detail": "저장소 주소를 모른다. 이 저장소에 origin이 없으면 --source <주소>가 필요하다"}
    local = Path(source) / s["folder"]                                       # another folder of this computer or a drive works, too
    url = str(local) if local.is_dir() else str(Path(source) / s["repo"]) if Path(source).is_dir() else f"{source}/{s['repo']}.git"
    r = run(["git", "clone", "-c", "core.longpaths=true", url, str(folder)], timeout=3600)
    if r["exit_code"] != 0:
        return {"step": step, "status": "failed", "detail": tail(r["stderr"], 400), "todo": "인터넷 연결과 주소를 확인한다. 비공개 저장소라면 먼저 'gh auth login'으로 로그인한다"}
    return {"step": step, "status": "done", "detail": url}


# --- environments -----------------------------------------------------------------------------------------------------

def _python(folder: Path) -> Path:
    return folder / (".venv/Scripts/python.exe" if os.name == "nt" else ".venv/bin/python")


def environment(key: str) -> dict[str, Any] | None:
    folder = base() / plan()["studios"][key]["folder"]
    if not (folder / "uv.lock").is_file():
        return None
    new = not _python(folder).is_file()
    r = run(["uv", "sync", "--frozen", "--inexact"], cwd=folder, env={"VIRTUAL_ENV": ""}, timeout=1800)         # inexact: packages that the user added stay
    return {"step": f"{folder.name}: Python 환경", "status": "failed" if r["exit_code"] != 0 else "done" if new else "kept", "detail": tail(r["stderr"], 500) if r["exit_code"] != 0 else f"{r['seconds']:.0f}초"}


def extra_step(x: dict[str, Any], state: dict[str, Any], missing: set[str]) -> dict[str, Any]:
    folder = base() / plan()["studios"][x["studio"]]["folder"]
    name = f"{folder.name}: {x['name']}"
    head = git(folder, "rev-parse", "HEAD")["stdout"].strip()
    if head and state.get(name) == head:
        return {"step": name, "status": "kept", "detail": "이미 끝났다"}
    if x.get("needs") in missing:
        return {"step": name, "status": "blocked", "detail": f"{x['needs']}이(가) 없다", "todo": f"{x['needs']}을(를) 설치하고 다시 실행한다"}
    env: dict[str, str] = {"VIRTUAL_ENV": ""}
    if d := x.get("own_data"):
        where = Path(os.environ.get(d["env"]) or Path(d["default"]).expanduser())
        if x.get("ascii_home") and not str(where).isascii():                  # PostgreSQL cannot live below a Korean user name
            where = Path(where.drive + "/argl-home")
            conf = folder / ".env"
            if not conf.is_file():
                write_text(conf, f"# setup이 만들었다. 사용자 폴더 이름이 영문이 아니어서 DB를 여기에 둔다\n{d['env']}={where.as_posix()}\n")
        if where.is_dir() and f"{name}: started" not in state:                # somebody's data: a migration is their decision
            return {"step": name, "status": "kept", "detail": f"{where}에 이미 자료가 있어 건드리지 않았다"}
        state[f"{name}: started"] = str(where)
        write_json(STATE, state)
    cmd = [str(_python(folder)) if c == "{python}" else c for c in x["run"]]
    cmd[0] = shutil.which(cmd[0]) or cmd[0]                                  # npm is npm.cmd
    r = run(cmd, cwd=folder / x.get("cwd", ""), env=env, timeout=x.get("timeout", 1800))
    if r["exit_code"] != 0:
        return {"step": name, "status": "failed", "detail": tail(r["stderr"] or r["stdout"], 500)}
    state[name] = head
    write_json(STATE, state)
    return {"step": name, "status": "done", "detail": f"{r['seconds']:.0f}초"}


# --- Core -------------------------------------------------------------------------------------------------------------

def register(keys: list[str]) -> dict[str, Any]:
    """Core reads its studios from config/studios.yaml, which belongs to this computer. An existing file is the user's."""
    p, cfg = plan()["studios"], st.config()["studios"]
    core = base() / p["core"]["folder"]
    f, step = core / "config/studios.yaml", "Core에 스튜디오 등록"
    entries = []
    for k in keys:
        folder = base() / p[k]["folder"]
        if k == "core" or not cfg[k].get("core_id") or not (cfg[k].get("adapter") or (folder / "STUDIO_MANIFEST.json").is_file()):
            continue
        entries.append({"id": cfg[k]["core_id"], **({"adapter": cfg[k]["adapter"]} if cfg[k].get("adapter") else {}), "root_path": folder.as_posix(), **({"options": p[k]["core_options"]} if p[k].get("core_options") else {})})
    entries = [e for e in entries if e["id"] != "orchestrator"]              # it uses Core, Core does not call it
    if f.is_file():
        there = {e["id"]: Path(e.get("root_path", "")) for e in (yaml.safe_load(f.read_text(encoding="utf-8")) or {}).get("studios") or []}
        new, gone = [e for e in entries if e["id"] not in there], [i for i, r in there.items() if not r.is_dir()]
        if not new and not gone:
            return {"step": step, "status": "kept", "detail": f"{len(there)}개가 이미 등록되어 있다"}
        text = yaml.safe_dump(new, allow_unicode=True, sort_keys=False)
        return {"step": step, "status": "kept", "detail": f"{f}은 사용자 설정이라 고치지 않았다. 빠진 스튜디오: {', '.join(e['id'] for e in new) or '없음'}. 폴더가 없는 항목: {', '.join(gone) or '없음'}",
                "todo": f"{f}에 아래를 더하고 Core 폴더에서 '.venv\\Scripts\\gamestudio studio sync'를 실행한다\n{text}" if new else f"{f}에서 폴더가 없는 항목의 root_path를 고친다"}
    write_text(f, "# setup이 만든 이 컴퓨터의 스튜디오 목록. 바꾼 뒤에는: gamestudio studio sync\n" + yaml.safe_dump({"studios": entries}, allow_unicode=True, sort_keys=False))
    r = run([str(_python(core)), "-m", "gamestudio.cli", "--json", "studio", "sync"], cwd=core, timeout=600)
    try:
        import json
        rows = json.loads(r["stdout"])
        bad = [f"{x['studio_id']}: {(x.get('error') or {}).get('message', '')}" for x in rows if not x["ok"]]
    except (ValueError, TypeError, KeyError):
        bad = [tail(r["stderr"] or r["stdout"], 400)]
    return {"step": step, "status": "failed" if bad else "done", "detail": "; ".join(bad) or f"{len(entries)}개 등록"}


# --- what only a person can do ----------------------------------------------------------------------------------------

def sign_ins(have: dict[str, str]) -> list[str]:
    out = []
    if have.get("claude") == "ok":
        exe = shutil.which("claude")
        if exe and '"loggedIn": true' not in run([exe, "auth", "status"], timeout=60)["stdout"]:
            out.append("Claude 로그인: 'claude'를 한 번 실행하고 로그인한다. 기획과 코드 작성 에이전트가 쓴다")
    if have.get("unity") == "ok":
        places = [Path(os.environ.get("LOCALAPPDATA", "")) / "Unity/licenses", Path(os.environ.get("ProgramData", "C:/ProgramData")) / "Unity"]
        if not any(p.is_dir() and (any(p.glob("*.xml")) or any(p.glob("*.ulf"))) for p in places):
            out.append("Unity 라이선스: Unity Hub를 열어 로그인하고 라이선스를 활성화한다")
    return out


# --- all of it --------------------------------------------------------------------------------------------------------

def setup(check: bool = False, source: str | None = None, only: list[str] | None = None, tools_too: bool = False, update: bool = False, extras: list[str] | None = None, ask: Callable[[str], bool] | None = None) -> dict[str, Any]:
    p = plan()
    if bad := set(only or []) - set(p["studios"]):
        raise EcoError("UNKNOWN_STUDIO", f"없는 스튜디오: {', '.join(sorted(bad))}. 가능한 값: {', '.join(p['studios'])}", 3)
    keys = [k for k in p["studios"] if not only or k in only or k == "core"]                  # nothing works without Core
    steps: list[dict[str, Any]] = []

    def add(r: dict[str, Any] | None) -> None:
        if r:
            steps.append(r)
            say(f"[{ {'done': '됨', 'kept': '유지', 'failed': '실패', 'blocked': '막힘'}[r['status']] }] {r['step']}  {' '.join(str(r['detail']).split())[:200]}")

    rows = tools()
    lacking = [t for t in rows if t["state"] != "ok"]
    if not check:
        for t in lacking:
            say(f"필요한 프로그램: {t['tool']} ({t['wanted']}, 지금 {t['found'] or '없음'}): {t['why']}")
        if lacking and (tools_too or (ask and ask(f"빠진 프로그램 {len(lacking)}개를 지금 설치할까요? 관리자 확인 창이 뜰 수 있습니다. (y/n) "))):
            for r in install_tools([t["tool"] for t in lacking]):
                add(r)
            rows = tools()
            lacking = [t for t in rows if t["state"] != "ok"]
    have, missing = {t["tool"]: t["state"] for t in rows}, {t["tool"] for t in lacking}
    todo = [f"{t['tool']} {t['wanted']} 설치 ({t['why']}): {' 그 다음 '.join(' '.join(c) for c in install_command(t['tool']))}" for t in lacking]
    out: dict[str, Any] = {"folder": str(base()), "tools": rows}
    if check:
        there = {k: (base() / p["studios"][k]["folder"]) for k in keys}
        return out | {"ok": not lacking and all(d.is_dir() for d in there.values()), "source": source_of(source), "studios": [{"studio": k, "folder": d.name, "present": d.is_dir(), "environment": _python(d).is_file() or not (d / "uv.lock").is_file()} for k, d in there.items()], "todo": todo + sign_ins(have)}
    if stop := [t["tool"] for t in lacking if t["need"] == "required"]:
        raise EcoError("TOOLS_MISSING", f"먼저 필요한 프로그램: {', '.join(stop)}. '.\\setup.ps1 --install-tools'로 설치하거나 직접 설치한다", 4, todo=todo)

    where, state = source_of(source), read_json(STATE) if STATE.is_file() else {}
    with ThreadPoolExecutor(3) as pool:
        for r in pool.map(lambda k: fetch(k, where, update), keys):
            add(r)
    keys = [k for k in keys if (base() / p["studios"][k]["folder"]).is_dir()]
    with ThreadPoolExecutor(3) as pool:
        for r in pool.map(environment, keys):
            add(r)
    for x in p["steps"]:                                                     # one after the other: later ones of a studio need the earlier ones
        if x["studio"] in keys and (not x.get("extra") or x["extra"] in (extras or [])):
            add(extra_step(x, state, missing))
    if "core" in keys and _python(base() / p["studios"]["core"]["folder"]).is_file():
        add(register(keys))
    failed = [r for r in steps if r["status"] == "failed"]
    todo += [r["todo"] for r in steps if r.get("todo")] + sign_ins(have)
    if not failed:
        todo += ["확인: .\\ecosystem.ps1 doctor (약 1분)", "첫 게임 만들기: README.md의 2번. 명령을 붙여 넣으면 된다", "시장 자료는 비어 있다. 모으려면: 시장조사용 파이프라인의 Docs/Guides/install-and-run.md 3번"]
    return out | {"ok": not failed, "steps": steps, "todo": todo}
