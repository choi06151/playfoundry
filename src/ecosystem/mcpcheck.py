"""Talks to the studios' MCP servers over stdio like a client would: start, discover, valid call, invalid calls, calls at the same time,
shutdown and a second start. Only tools that the server marks as read-only are called."""
from __future__ import annotations

import json
import os
import queue
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import psutil
from jsonschema import Draft202012Validator

from . import studios as st

# one harmless question per server
CALLS: dict[str, tuple[str, dict[str, Any]]] = {
    "core": ("list_studios", {}), "research": ("search_games", {"filter": {"q": "penguin", "page_size": 3}}), "design": ("search_design_knowledge", {"query": "upgrade"}), "art": ("list_assets", {}), "world": ("list_studio", {}),
    "development": ("list_starter_kits", {}), "ui": ("search_ui_components", {}), "audio": ("search_audio_references", {"query": "ice"}),
}


class Client:
    def __init__(self, argv: list[str], cwd: str, env: dict[str, str]):
        self.p = subprocess.Popen(argv, cwd=cwd, env={**os.environ, "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1", **env}, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.n, self.noise, self.err = 0, [], []  # type: ignore[var-annotated]
        self.answers: dict[int, dict[str, Any]] = {}
        self.ready = threading.Condition()
        threading.Thread(target=self._read, daemon=True).start()
        threading.Thread(target=lambda: self.err.extend(self.p.stderr.read().decode("utf-8", "replace").splitlines()[-20:]), daemon=True).start()

    def _read(self) -> None:
        for raw in self.p.stdout:  # type: ignore[union-attr]
            try:
                m = json.loads(raw)
                with self.ready:
                    if "id" in m and "method" not in m:
                        self.answers[m["id"]] = m
                        self.ready.notify_all()
            except ValueError:
                self.noise.append(raw[:200].decode("utf-8", "replace"))      # stdout belongs to the protocol
        with self.ready:
            self.ready.notify_all()

    def send(self, method: str, params: dict[str, Any] | None = None, notify: bool = False) -> int | None:
        with self.ready:
            self.n += 0 if notify else 1
            n = self.n
            self.p.stdin.write((json.dumps({"jsonrpc": "2.0", "method": method, **({} if notify else {"id": n}), **({"params": params} if params is not None else {})}) + "\n").encode())  # type: ignore[union-attr]
            self.p.stdin.flush()  # type: ignore[union-attr]
        return None if notify else n

    def ask(self, method: str, params: dict[str, Any] | None = None, timeout: float = 40) -> dict[str, Any]:
        n = self.send(method, params)
        end = time.monotonic() + timeout
        with self.ready:
            while n not in self.answers:
                left = end - time.monotonic()
                if left <= 0 or self.p.poll() is not None:
                    raise TimeoutError(f"{method}: {'서버가 끝났다' if self.p.poll() is not None else f'{timeout:.0f}초 안에 답이 없다'}")
                self.ready.wait(min(left, 0.5))
            return self.answers.pop(n)

    def hello(self) -> dict[str, Any]:
        r = self.ask("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "ecosystem-check", "version": "1"}}, 60)
        self.send("notifications/initialized", notify=True)
        return r["result"]

    def close(self) -> int | None:
        """Closing stdin is the normal way to end a stdio server."""
        try:
            self.p.stdin.close()  # type: ignore[union-attr]
            return self.p.wait(12)
        except (OSError, subprocess.TimeoutExpired):
            for c in psutil.Process(self.p.pid).children(recursive=True):
                c.kill()
            self.p.kill()
            return None


def _failed(r: dict[str, Any]) -> bool:
    return "error" in r or bool((r.get("result") or {}).get("isError"))


def check(s: st.Studio) -> dict[str, Any]:
    argv = st.mcp_command(s)
    out: dict[str, Any] = {"studio": s.key, "command": argv, "steps": []}
    if not argv:
        return out | {"status": "blocked", "reason": "MCP 서버를 시작하는 명령이 없다"}

    def step(name: str, ok: bool | None, detail: Any = "") -> None:
        out["steps"].append({"step": name, "ok": ok, "detail": detail if isinstance(detail, (int, float, list, dict)) else str(detail)[:400]})
    env = {}
    if s.key == "core":                                                      # a home of our own: the user's Core database stays closed
        from .util import WORKSPACE
        env = {"GAMESTUDIO_HOME": str(WORKSPACE / "core-home")}
    t = time.monotonic()
    try:
        c = Client(argv, str(s.root), env)
    except OSError as e:
        return out | {"status": "failed", "reason": f"시작하지 못했다: {e}"}
    try:
        info = c.hello()
        step("startup", True, {"server": info.get("serverInfo"), "protocol": info.get("protocolVersion"), "seconds": round(time.monotonic() - t, 1)})
        tools, cursor = [], None
        while True:
            r = c.ask("tools/list", {"cursor": cursor} if cursor else {})["result"]
            tools += r["tools"]
            if not (cursor := r.get("nextCursor")):
                break
        out["tools"] = [x["name"] for x in tools]
        step("discovery", bool(tools), len(tools))
        bad = []
        for x in tools:
            try:
                Draft202012Validator.check_schema(x["inputSchema"])
            except Exception as e:  # noqa: BLE001
                bad.append(f"{x['name']}: {e}"[:200])
        step("schemas", not bad, bad)
        quiet = [x["name"] for x in tools if not x.get("description")]
        step("descriptions", not quiet, quiet)
        out["read_only_tools"] = sum(bool((x.get("annotations") or {}).get("readOnlyHint")) for x in tools)
        step("annotations", all(x.get("annotations") for x in tools), f"읽기 전용 표시 {out['read_only_tools']}개, 표시 없음 {sum(not x.get('annotations') for x in tools)}개")
        name, args = CALLS.get(s.key, ("", {}))
        by = {x["name"]: x for x in tools}
        if name not in by or not (by[name].get("annotations") or {}).get("readOnlyHint"):
            free = [x["name"] for x in tools if (x.get("annotations") or {}).get("readOnlyHint") and not x["inputSchema"].get("required")]
            name, args = (free[0], {}) if free else ("", {})
        if name:
            errors = list(Draft202012Validator(by[name]["inputSchema"]).iter_errors(args))
            t = time.monotonic()
            r = c.ask("tools/call", {"name": name, "arguments": args}, 90)
            res = r.get("result") or {}
            step("valid call", not _failed(r) and bool(res.get("content") or res.get("structuredContent")), f"{name} ({time.monotonic() - t:.1f}초){' 입력이 schema와 다르다' if errors else ''} " + (json.dumps(r, ensure_ascii=False)[:300] if _failed(r) else ""))
            step("structured output", "structuredContent" in res, "")
            ids = [c.send("tools/call", {"name": name, "arguments": args}) for _ in range(3)]
            end = time.monotonic() + 90
            with c.ready:
                while not all(i in c.answers for i in ids) and time.monotonic() < end and c.p.poll() is None:
                    c.ready.wait(0.5)
                got = [c.answers.pop(i, None) for i in ids]
            step("concurrent calls", all(g and not _failed(g) for g in got), f"{sum(bool(g) for g in got)}/3")
        else:
            step("valid call", None, "입력 없이 부를 수 있는 읽기 전용 도구가 없어 실행하지 않았다")
        strict = next((x for x in tools if x["inputSchema"].get("required")), None)
        if strict:
            r = c.ask("tools/call", {"name": strict["name"], "arguments": {}})
            step("missing input refused", _failed(r), strict["name"])
        r = c.ask("tools/call", {"name": "no_such_tool_eco", "arguments": {}})
        step("unknown tool refused", _failed(r))
        step("still answers", not _failed(c.ask("ping")))
        step("clean stdout", not c.noise, c.noise[:3])
        code = c.close()
        step("shutdown", code is not None, "입력을 닫아도 12초 안에 끝나지 않아 강제로 멈췄다" if code is None else f"종료 코드 {code}")
        again = Client(argv, str(s.root), env)
        again.hello()
        step("reconnect", True)
        again.close()
    except (TimeoutError, KeyError, OSError, queue.Empty) as e:
        step("protocol", False, f"{type(e).__name__}: {e} | {' / '.join(c.err[-4:])}")
        c.close()
    bad_steps = [x["step"] for x in out["steps"] if x["ok"] is False]
    soft = {"structured output", "annotations", "descriptions"}
    out["status"] = "failed" if set(bad_steps) - soft else "passed"
    out["reason"] = f"통과하지 못한 항목: {', '.join(bad_steps)}" if bad_steps else ""
    return out


def check_all(only: str | None = None) -> list[dict[str, Any]]:
    with ThreadPoolExecutor(3) as pool:
        return list(pool.map(check, [s for s in st.studios().values() if s.root and st.source_files(s.root) and (not only or s.key == only)]))
