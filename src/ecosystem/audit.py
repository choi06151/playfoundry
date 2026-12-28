"""Static audit of the studios. It reads source files only and never starts studio code.

Findings of a static scan are candidates: `confidence` says how sure the rule is. Whether a feature works is decided by the tests."""
from __future__ import annotations

import ast
import re
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import yaml

from . import studios as st

SECRET = re.compile(r"""(sk-ant-[\w-]{20,}|sk-[A-Za-z0-9]{32,}|AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{36}|xox[bp]-[\w-]{20,}|-----BEGIN (?:RSA |EC )?PRIVATE KEY-----|(?:api[_-]?key|secret|password|token)["']?\s*[:=]\s*["'][A-Za-z0-9+/_\-]{24,}["'])""", re.I)
ABSOLUTE = re.compile(r"""["'][A-Za-z]:[\\/]+Users[\\/]""")
TEXT = {".py", ".cs", ".js", ".mjs", ".ts", ".json", ".yaml", ".yml", ".toml", ".md", ".sh", ".ps1", ".env", ".cfg", ".ini"}
INFRA = {"job manager": r"class \w*Job(?:Manager|Store|Runner|Service)|def (?:start_job|create_job|submit_job)\b", "artifact registry": r"class \w*Artifact(?:Registry|Store|Service)|def register_artifact\b", "workflow engine": r"class \w*Workflow(?:Engine|Service|Runner)",
         "database": r"sqlite3\.connect|create_engine\(|psycopg", "MCP server": r"MCPServer\(|FastMCP\(|\"tools/call\"", "agent provider": r"claude_cli|ClaudeCli|class \w*Provider\b", "budget": r"class \w*Budget|budget_usd|max_usd",
         "dashboard": r"StaticFiles\(|class \w*Dashboard", "event log": r"events\.jsonl|class \w*Event(?:Bus|Log|Sink)"}


def _is_test(f: str) -> bool:
    return bool(re.search(r"(^|/)(tests?|fixtures|examples|templates)/|(^|/)test_|conftest", f, re.I))


def _python(f: str, text: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    try:
        tree = ast.parse(text)
    except SyntaxError as e:
        return [{"rule": "syntax-error", "file": f, "line": e.lineno or 0, "text": str(e.msg), "confidence": "high"}]
    parents = {c: p for p in ast.walk(tree) for c in ast.iter_child_nodes(p)}
    for n in ast.walk(tree):
        def hit(rule: str, note: str, confidence: str, at: ast.AST = n) -> None:
            out.append({"rule": rule, "file": f, "line": at.lineno, "text": note, "confidence": confidence})  # type: ignore[attr-defined]
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            cls = parents.get(n)
            abstract = any("abstract" in ast.unparse(d) or "overload" in ast.unparse(d) for d in n.decorator_list) or (isinstance(cls, ast.ClassDef) and any(re.search("Protocol|ABC", ast.unparse(b)) for b in cls.bases))
            body = [b for b in n.body if not (isinstance(b, ast.Expr) and isinstance(b.value, ast.Constant))]
            if not abstract and all(isinstance(b, ast.Pass) for b in body) and not n.name.startswith("__"):
                hit("empty-function", f"{n.name}()의 본문이 비어 있다", "medium")
            if not abstract and len(body) == 1 and isinstance(body[0], ast.Return) and re.match(r"(validate|verify|check|is_valid)", n.name) and isinstance(body[0].value, ast.Constant) and body[0].value.value is True:
                hit("always-true-validator", f"{n.name}()가 항상 True를 돌려준다", "high")
        elif isinstance(n, ast.Raise) and n.exc and "NotImplementedError" in ast.unparse(n.exc):
            fn = parents.get(n)
            owner = parents.get(fn) if fn else None                          # a base class that says 'override me' is not a placeholder
            hit("not-implemented", ast.unparse(n)[:120], "low" if isinstance(owner, ast.ClassDef) else "high")
        elif isinstance(n, ast.ExceptHandler) and all(isinstance(b, ast.Pass) for b in n.body):
            broad = n.type is None or ast.unparse(n.type) in ("Exception", "BaseException")
            if broad:
                hit("swallowed-exception", f"except {ast.unparse(n.type) if n.type else ''}: pass", "medium")
    return out


def scan(s: st.Studio) -> dict[str, Any]:
    findings: list[dict[str, Any]] = []
    infra: dict[str, list[str]] = defaultdict(list)
    lines = 0
    for f in st.source_files(s.root) if s.root else []:
        p = s.root / f  # type: ignore[operator]
        if p.suffix.lower() not in TEXT or p.stat().st_size > 1_000_000 or p.name in ("uv.lock", "package-lock.json"):
            continue
        text = p.read_text(encoding="utf-8", errors="replace")
        test, code = _is_test(f), p.suffix in {".py", ".cs", ".js", ".mjs", ".ts"}
        if code:
            lines += text.count("\n") + 1
        for i, ln in enumerate(text.splitlines(), 1):
            if len(ln) > 5000:
                continue
            if (m := SECRET.search(ln)) and not re.search(r"example|placeholder|dummy|fake|your[_-]|test|<|\$\{|environ|xxx", ln, re.I) and not test:
                findings.append({"rule": "possible-secret", "file": f, "line": i, "text": f"{m.group(1)[:6]}… (값은 적지 않는다)", "confidence": "medium"})
            if code and not test:
                if re.search(r"(#|//)\s*(TODO|FIXME|HACK)\b", ln):
                    findings.append({"rule": "todo", "file": f, "line": i, "text": ln.strip()[:140], "confidence": "high"})
                if ABSOLUTE.search(ln):
                    findings.append({"rule": "hardcoded-user-path", "file": f, "line": i, "text": ln.strip()[:140], "confidence": "high"})
                if p.suffix == ".cs" and "throw new NotImplementedException" in ln:
                    findings.append({"rule": "not-implemented", "file": f, "line": i, "text": ln.strip()[:140], "confidence": "high"})
                if re.search(r"shell\s*=\s*True|os\.system\(", ln):
                    findings.append({"rule": "shell-command", "file": f, "line": i, "text": ln.strip()[:140], "confidence": "medium"})
                if re.search(r"(?<![\w.])(eval|exec)\(", ln) and p.suffix == ".py":
                    findings.append({"rule": "eval-or-exec", "file": f, "line": i, "text": ln.strip()[:140], "confidence": "medium"})
        if code and not test:
            for kind, pattern in INFRA.items():
                if re.search(pattern, text):
                    infra[kind].append(f)
        if p.suffix == ".py" and not test:
            findings += _python(f, text)
    by = defaultdict(int)
    for x in findings:
        by[x["rule"]] += 1
    return {"studio": s.key, "code_lines": lines, "counts": dict(by), "findings": findings, "infrastructure": {k: v[:6] for k, v in infra.items()}}


def _front(p: Path) -> tuple[dict[str, Any], str]:
    text = p.read_text(encoding="utf-8", errors="replace")
    m = re.match(r"---\s*\n(.*?)\n---\s*\n?(.*)", text, re.S)
    if not m:
        return {}, text
    try:
        d = yaml.safe_load(m.group(1))
        return d if isinstance(d, dict) else {}, m.group(2)
    except yaml.YAMLError:                                                   # Claude Code reads 'key: value' lines that strict YAML refuses
        return {k.strip(): v.strip() for k, _, v in (ln.partition(":") for ln in m.group(1).splitlines()) if v}, m.group(2)


def agents(s: st.Studio) -> list[dict[str, Any]]:
    """Definition files only prove 'documented'. Which definitions a program starts as separate processes is read from the code."""
    if not s.root:
        return []
    code = "\n".join((s.root / f).read_text(encoding="utf-8", errors="replace") for f in st.source_files(s.root) if f.endswith((".py", ".cs")) and not _is_test(f) and (s.root / f).stat().st_size < 1_000_000)
    spawns = bool(re.search(r"--agent|claude_cli|ClaudeCli|\"claude\"|'claude'|create_subprocess_exec\([^)]*claude", code))
    rows = []
    for p in (x for x in sorted((s.root / ".claude/agents").glob("*.md")) if x.name != "README.md"):
        meta, body = _front(p)
        name = str(meta.get("name") or p.stem)
        used = name in code or name.split("-", 1)[-1] in code and name.split("-", 1)[0] in ("ds", "dev")
        problems = [k for k in ("name", "description") if not meta.get(k)]
        rows.append({"studio": s.key, "agent": name, "file": f".claude/agents/{p.name}", "tools": meta.get("tools", "모든 도구"), "characters": len(body), "problems": problems,
                     "kind": "독립 프로세스로 실행하는 코드가 있다" if spawns and used else "Claude Code가 부를 수 있는 정의" if not problems else "불완전한 정의", "execution_verified": False})
    return rows


def skills(all_: dict[str, st.Studio]) -> list[dict[str, Any]]:
    rows = []
    for s in all_.values():
        if not s.root:
            continue
        for p in [*sorted((s.root / ".claude/skills").glob("*/SKILL.md")), *sorted((s.root / "skills").glob("*/SKILL.md"))]:
            meta, body = _front(p)
            problems = [f"{k} 없음" for k in ("name", "description") if not meta.get(k)]
            if len(body.strip()) < 300:
                problems.append("내용이 300자보다 짧다")
            for ref in set(re.findall(r"\]\((?!https?:|#|mailto:)([^)\s]+)\)", body)):
                if not (p.parent / ref.split("#")[0]).exists() and not (s.root / ref.split("#")[0]).exists():
                    problems.append(f"없는 파일을 가리킨다: {ref}")
            rows.append({"studio": s.key, "skill": str(meta.get("name") or p.parent.name), "file": p.relative_to(s.root).as_posix(), "characters": len(body), "problems": problems})
    names = defaultdict(set)
    for r in rows:
        names[r["skill"]].add(r["studio"])
    for r in rows:
        r["also_in"] = sorted(names[r["skill"]] - {r["studio"]})
        r["status"] = "Incompatible" if any("없음" in p for p in r["problems"]) else "Duplicate" if r["also_in"] else "Documentation Only"     # nobody has measured the effect of a skill yet
    return rows


def coupling(all_: dict[str, st.Studio]) -> list[dict[str, Any]]:
    """Studios that reach into another studio's folder without Core."""
    out = []
    folders = {k: s.root.name for k, s in all_.items() if s.root}
    for s in all_.values():
        if not s.root or s.key == "core":
            continue
        for f in st.source_files(s.root):
            p = s.root / f
            if not f.lower().startswith("config") or p.suffix not in {".toml", ".json", ".yaml", ".yml"}:
                continue
            text = p.read_text(encoding="utf-8", errors="replace")
            out += [{"from": s.key, "to": k, "file": f} for k, name in folders.items() if k != s.key and name in text]
    return out


def licenses(s: st.Studio) -> list[dict[str, Any]]:
    """What the installed Python packages say about themselves. Assets, fonts and models are not covered."""
    from importlib.metadata import distributions
    site = s.root / ".venv/Lib/site-packages" if s.root else None
    rows = []
    for d in distributions(path=[str(site)]) if site and site.is_dir() else []:
        m = d.metadata
        if (d.read_text("direct_url.json") or "").find('"editable"') >= 0:       # the studio itself
            continue
        text = m.get("License-Expression") or "; ".join(x.split("::")[-1].strip() for x in m.get_all("Classifier") or [] if x.startswith("License ::")) or next(iter((m.get("License") or "").splitlines()), "")
        strict = re.search(r"\bA?GPL|(?<!Lesser )General Public", text) and not re.search(r"LGPL|Lesser|exception| OR ", text)
        rows.append({"name": m["Name"], "version": m["Version"], "license": text[:100], "problem": "" if text and not strict else "소스 공개 의무가 있는 라이선스" if strict else "라이선스 표시가 없다"})
    return rows


def run_audit(only: str | None = None) -> dict[str, Any]:
    all_ = st.studios()
    chosen = [s for s in all_.values() if s.root and (not only or s.key == only)]
    with ThreadPoolExecutor(6) as pool:
        scans, ag = list(pool.map(scan, chosen)), [a for r in pool.map(agents, chosen) for a in r]
    dup = defaultdict(list)
    for x in scans:
        for kind in x["infrastructure"]:
            dup[kind].append(x["studio"])
    return {"studios": scans, "agents": ag, "skills": [x for x in skills(all_) if not only or x["studio"] == only], "direct_coupling": [x for x in coupling(all_) if not only or x["from"] == only],
            "duplicate_infrastructure": {k: v for k, v in sorted(dup.items()) if len(v) > 1}}
