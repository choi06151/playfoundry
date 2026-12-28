"""Our own code. Mostly known-bad samples: a checker that never says no proves nothing."""
import json
import subprocess
import sys
import wave
from pathlib import Path

import pytest
import yaml

from ecosystem import actions, analysis, artifacts, audit, benchmarks, cli, harness, issues, report, studios as st
from ecosystem.util import ROOT, EcoError, run, write_json


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    """Recorded results of a test go to its own folder."""
    for m in (harness, analysis, report, actions):
        monkeypatch.setattr(m, "WORKSPACE", tmp_path, raising=False)
    monkeypatch.setattr(harness, "RUNS", tmp_path / "runs")
    monkeypatch.setattr(actions, "RUNS", tmp_path / "jobs")
    monkeypatch.setattr(analysis, "REGISTRY", tmp_path / "capabilities.json")
    return tmp_path


def result(test_id, status="passed", level=3, studios=("design",), sources=None, **evidence):
    return {"test_id": test_id, "level": level, "title": test_id, "status": status, "studios": list(studios), "is_mock": False, "failure_code": "", "failure_reason": "" if status == "passed" else "because", "note": "", "expected": "", "actual": "", "duration_seconds": 1.0, "sources": sources or {}, "checked_at": "", "evidence": evidence}


def save(folder, *rows):
    write_json(folder / "latest.json", {r["test_id"]: r | {"run_id": "r"} for r in rows})


# --- artifacts ---------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize(("name", "content"), [("a.png", b"not a picture"), ("a.wav", b"RIFF"), ("a.glb", b"glTF" + b"\0" * 20), ("a.json", b"{broken"), ("a.zip", b"PK\x03\x04junk"), ("empty.json", b"")])
def test_broken_files_are_refused(tmp_path, name, content):
    f = tmp_path / name
    f.write_bytes(content)
    r = artifacts.check_file(f)
    assert not r["ok"] and r["problems"]


def test_good_and_missing_files(tmp_path):
    f = tmp_path / "tone.wav"
    with wave.open(str(f), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(8000), w.writeframes(b"\x00\x10\x00\xf0" * 4000)
    assert artifacts.check_file(f)["ok"]
    assert not artifacts.check_file(tmp_path / "gone.png")["ok"]


# --- static audit ------------------------------------------------------------------------------------------------------

def test_scanner_finds_each_kind_of_problem(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src/bad.py").write_text('''
import os
KEY = "@KEY@"
HOME = "C:\\\\Users\\\\someone\\\\x"
def later():
    raise NotImplementedError("x")
def nothing():
    pass
def validate(x):
    return True
def hide():
    try:
        os.system("dir")
    except Exception:
        pass
# TODO finish
'''.replace("@KEY@", "sk-" + "ant-" + "abcdefghijkl" * 3), encoding="utf-8")
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    r = audit.scan(st.Studio("x", "X", tmp_path, "test", {}))
    assert {"possible-secret", "hardcoded-user-path", "not-implemented", "empty-function", "always-true-validator", "swallowed-exception", "shell-command", "todo"} <= set(r["counts"])
    assert "abcdefghijkl" not in json.dumps(r), "the report must not repeat a secret"


def test_scanner_accepts_ordinary_code(tmp_path):
    (tmp_path / "ok.py").write_text('import typing\nclass P(typing.Protocol):\n    def f(self) -> int: ...\nclass Base:\n    def g(self):\n        raise NotImplementedError\nKEY_NAME = "ANTHROPIC_API_KEY"\ndef validate(x):\n    return bool(x)\n', encoding="utf-8")
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    assert [f for f in audit.scan(st.Studio("x", "X", tmp_path, "test", {}))["findings"] if f["confidence"] == "high"] == []


# --- discovery and snapshots -------------------------------------------------------------------------------------------

def test_environment_variable_wins_and_missing_folder_is_reported(tmp_path, monkeypatch):
    monkeypatch.setenv("QA_STUDIO_PATH", str(tmp_path))
    assert st.get("qa").root == tmp_path
    monkeypatch.setenv("QA_STUDIO_PATH", str(tmp_path / "gone"))
    s = st.get("qa")
    assert s.root is None and "missing" in s.found_by


def test_snapshot_copies_sources_and_leaves_the_original_alone(tmp_path, monkeypatch):
    src = tmp_path / "studio"
    (src / "Output").mkdir(parents=True)
    (src / "code.py").write_text("x = 1")
    (src / "Output/big.bin").write_bytes(b"data")
    subprocess.run(["git", "init", "-q", str(src)], check=True)
    monkeypatch.setattr(st, "SNAPSHOTS", tmp_path / "snapshots")
    s = st.Studio("x", "X", src, "test", {})
    a = st.snapshot(s)
    assert (Path(a["path"]) / "code.py").read_text() == "x = 1" and not (Path(a["path"]) / "Output").exists()
    (Path(a["path"]) / "code.py").write_text("changed in the copy")
    assert (src / "code.py").read_text() == "x = 1"
    (src / "code.py").write_text("x = 2")
    assert st.snapshot(s)["fingerprint"] != a["fingerprint"]


# --- bridge ------------------------------------------------------------------------------------------------------------

def test_bridge_refuses_unknown_pairs(tmp_path):
    f = write_json(tmp_path / "a.json", {"x": 1})
    from ecosystem import bridge
    assert not any(a == b for a, b in bridge.ACCEPTED)
    assert ("model_3d", "game_specification") not in bridge.ACCEPTED and f.is_file()


# --- derived answers ---------------------------------------------------------------------------------------------------

def test_blocked_mock_and_missing_results_earn_nothing(workspace):
    save(workspace)
    assert analysis.readiness()["score"] == 0
    save(workspace, result("reliability:a", "blocked", 7), result("reliability:b", "failed", 7), result("reliability:c", level=7) | {"is_mock": True})
    assert analysis.readiness()["score"] == 0
    save(workspace, result("reliability:a", level=7), result("reliability:b", "blocked", 7))
    assert next(c for c in analysis.readiness()["categories"] if c["category"] == "Reliability")["points"] == 5.0


def test_capability_is_verified_only_by_its_own_run(workspace):
    cap = {"studio_id": "design-studio", "produces": [], "implementation_status": "implemented"}
    write_json(workspace / "capabilities.json", {"capabilities": [{"id": "design.a", **cap}, {"id": "design.b", **cap}, {"id": "design.c", **cap}]})
    save(workspace, result("smoke:design.simulate", level=2) | {"title": "design.a 실제 실행"}, result("contract:design", "failed", verified_capabilities=["design.b"]))
    assert {c["capability"]: c["verification"] for c in analysis.capability_matrix()} == {"design.a": "Verified", "design.b": "Contract Verified", "design.c": "Implemented but Untested"}


def test_change_marks_only_its_own_tests(workspace, monkeypatch):
    now = {k: st.fingerprint(s.root) for k, s in st.studios().items() if s.root and k in ("art", "design")}
    save(workspace, result("unit:art", sources={"art": "old"}), result("unit:design", sources={"design": now["design"]}))
    r = analysis.impact()
    assert [x["test_id"] for x in r["rerun"]] == ["unit:art"] and r["unaffected"] == 1


def test_issue_status_follows_its_tests(workspace):
    tests = next(i["tests"] for i in issues.load() if i["issue_id"] == "ECO-001")
    save(workspace, *[result(t, "failed") for t in tests], result("smoke:design.simulate", "failed"))
    assert issues.get("ECO-001")["status"] != "Verified" and issues.get("AUTO-smoke:design.simulate")["root_cause"] == "아직 조사하지 않았다"
    save(workspace, *[result(t) for t in tests])
    assert issues.get("ECO-001")["status"] == "Verified"


def test_results_of_removed_tests_disappear(workspace):
    save(workspace, result("smoke:design.simulate"), result("smoke:no.longer.there", "failed"))
    assert list(harness.latest()) == ["smoke:design.simulate"]


def test_runs_that_end_together_keep_each_others_results(workspace):
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda n: harness.merge_latest({"run_id": str(n), "results": [result(f"unit:{n}")]}), range(24)))
    assert len(harness.latest()) == 24


def test_benchmark_is_blocked_with_reasons_and_never_passes(workspace):
    save(workspace)
    r = harness.Recorder("t")
    x = benchmarks.run(r, "physics-casual")
    assert x["status"] == "blocked" and "승인" in x["failure_reason"]
    with pytest.raises(EcoError):
        benchmarks.run(r, "nope")


def test_reports_show_failures_and_escape_text(workspace):
    save(workspace, result("smoke:design.simulate", "failed") | {"failure_reason": "<script>|x"})
    d = report.collect() | {"tokens": {"studios": {}, "note": "", "days": 1}}
    assert "smoke:design.simulate" in report.markdown(d) and "\\|x" in report.markdown(d)
    assert "<script>" not in report.page(d) and 'failures="1"' in report.junit(d)


# --- command line ------------------------------------------------------------------------------------------------------

def test_exit_codes(workspace, capsys):
    save(workspace)
    assert cli.main(["issues", "show", "nope", "--json"]) == 3 and json.loads(capsys.readouterr().out)["error"]["code"] == "UNKNOWN_ISSUE"
    assert cli.main(["benchmark", "run", "--suite", "physics-casual"]) == 4
    assert cli.main(["benchmark", "compare", "--runs", "a", "b"]) == 3
    assert cli.main(["test"]) == 2
    with pytest.raises(SystemExit) as e:
        cli.main(["fly"])
    assert e.value.code == 2


def test_job_that_dies_is_not_a_success(workspace):
    (workspace / "jobs").mkdir()
    write_json(workspace / "jobs/x.json", {"job_id": "x", "pid": 4194300, "started": 0, "status": "running", "command": []})
    (workspace / "jobs/x.out").write_text("Traceback")
    assert actions.job_status("x")["status"] == "crashed"


def test_timeout_ends_the_process_tree():
    r = run([sys.executable, "-c", "import subprocess,sys;subprocess.run([sys.executable,'-c','import time;time.sleep(60)'])"], timeout=2)
    assert r["timed_out"] and r["seconds"] < 10


def test_research_tests_never_reach_the_collected_data():
    """The studio's conftest uses the real database when an argument contains 'live' (issue ECO-003)."""
    c = st.config()["studios"]["research"]
    assert not [a for a in c["unit"] if "live" in a] and c["unit_env"]["ARGL_HOME"].startswith("{temp}/eco-") and c["unit_env"]["ARGL_PG_PORT"] != "54329"


def test_configuration_holds_no_user_path():
    for f in [*(ROOT / "Config").glob("ecosystem.yaml"), *(ROOT / "src").rglob("*.py")]:
        assert not audit.ABSOLUTE.search(f.read_text(encoding="utf-8")), f


def test_a_repair_stops_when_the_studio_has_changed(tmp_path):
    from ecosystem import issues, repair
    (tmp_path / "a.py").write_text("x = 1\nx = 1\n", encoding="utf-8")
    edit = {"studio": "core", "file": "a.py", "find": "x = 1", "replace": "x = 2", "count": 1}
    with pytest.raises(EcoError) as e:
        repair.apply(tmp_path, [edit])
    assert e.value.code == "PROPOSAL_OUTDATED" and "x = 2" not in (tmp_path / "a.py").read_text(encoding="utf-8")
    repair.apply(tmp_path, [edit | {"count": 2}])
    assert (tmp_path / "a.py").read_text(encoding="utf-8") == "x = 2\nx = 2\n"
    for p in repair.proposals():                                             # a fix without a linked test proves nothing
        assert issues.get(p["issue_id"])["tests"] and all(e["studio"] in st.studios() for e in p["edits"])


def test_only_declared_handoffs_count_as_compatible(workspace):
    save(workspace, result("pipeline:kit-game-marketing", level=4, studios=("development", "qa", "marketing"), covers=["development>qa", "development>marketing"]), result("handoff:development>marketing", "failed", studios=("development", "marketing")))
    assert {(p["from"], p["to"]): p["state"] for p in analysis.compatibility()["pairs"]} == {("development", "qa"): "Verified Compatible", ("development", "marketing"): "Partially Compatible"}


def test_no_text_in_our_yaml_is_cut_at_a_comma():
    """{why: 하나, 둘} without quotes is two entries. A sound brief was cut like that, and its whole pipeline failed."""
    def empty(x, at):
        if isinstance(x, dict):
            return [f"{at}.{k}" for k, v in x.items() if v is None and k != "capability"] + [p for k, v in x.items() for p in empty(v, f"{at}.{k}")]
        return [p for i, v in enumerate(x) for p in empty(v, f"{at}[{i}]")] if isinstance(x, list) else []
    files = [f for d in ("Tests", "Config", "Benchmarks") for f in (ROOT / d).rglob("*.yaml")]
    assert files and [p for f in files for p in empty(yaml.safe_load(f.read_text(encoding="utf-8")), f.name)] == []
