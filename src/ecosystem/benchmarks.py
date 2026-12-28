"""Benchmark games. A benchmark only runs when everything it measures can really happen; otherwise it says what is missing."""
from __future__ import annotations

from typing import Any

import yaml

from . import studios as st
from .harness import Recorder, latest
from .util import ROOT, EcoError

FILE = ROOT / "Benchmarks/suites.yaml"


def _doc() -> dict[str, Any]:
    return yaml.safe_load(FILE.read_text(encoding="utf-8"))


def suites() -> list[dict[str, Any]]:
    return _doc()["suites"]


def blockers(b: dict[str, Any]) -> list[str]:
    """Checked now, from the newest results. An empty list means that the benchmark can be measured."""
    from .core import engine_room
    seen, out = latest(), []
    for k in b["needs_studios"]:
        s = st.studios()[k]
        if not s.root or not st.source_files(s.root):
            out.append(f"{s.title}: 구현되지 않았다")
    for t in b.get("needs_tests", []):
        r = seen.get(t)
        if not r or r["status"] != "passed":
            out.append(f"{t}: {'실행하지 않음' if not r else r['status']}" + (f". {r['failure_reason'][:160]}" if r and r["failure_reason"] else ""))
    if short := engine_room():
        out.append(short)
    if b.get("paid_ai", True):
        out.append("AI가 게임을 만들며 구독 사용량이나 비용을 쓴다. 사용자가 예산을 승인해야 한다")
    return out


def listing() -> dict[str, Any]:
    seen = latest()
    return {"modes": _doc()["modes"], "metrics": _doc()["metrics"], "suites": [b | {"blockers": blockers(b), "last_result": seen.get(f"benchmark:{b['id']}", {}).get("status", "실행하지 않음")} for b in suites()]}


def run(r: Recorder, suite: str) -> dict[str, Any]:
    b = next((x for x in suites() if suite in (x["id"], x["alias"])), None)
    if not b:
        raise EcoError("UNKNOWN_BENCHMARK", f"'{suite}' benchmark는 없다. 가능한 값: {', '.join(x['alias'] for x in suites())}", 3)
    why = blockers(b)
    # The production runner is added when nothing blocks it. Until then an unblocked suite is still reported as not runnable, never as a success.
    return r.add(f"benchmark:{b['id']}", 6, b["title"], "blocked", studios=[k for k in b["needs_studios"] if st.studios()[k].root], code="BENCHMARK_BLOCKED" if why else "RUNNER_MISSING", reason="; ".join(why) or "막는 조건은 없지만 게임 제작 실행기가 아직 없다", expected="같은 명세로 만든 게임을 제작 방식별로 비교한 측정값", evidence={"modes": b["modes"]})
