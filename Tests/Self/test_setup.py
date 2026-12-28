"""Installing on a new computer. Small repositories stand in for the studios; nothing outside tmp_path is written."""
import subprocess

import pytest
import yaml

from ecosystem import cli, setup, studios as st
from ecosystem.util import ROOT, EcoError


def commit(folder, name="a.txt", text="1"):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(text, encoding="utf-8")
    if not (folder / ".git").exists():
        subprocess.run(["git", "init", "-q", str(folder)], check=True)
    subprocess.run(["git", "-C", str(folder), "add", "."], check=True)
    subprocess.run(["git", "-C", str(folder), "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "x"], check=True)


@pytest.fixture
def new_pc(tmp_path, monkeypatch):
    """An empty folder, and the repositories of two studios somewhere else."""
    source = tmp_path / "source"
    commit(source / "playfoundry-core")
    commit(source / "playfoundry-orchestrator")
    monkeypatch.setattr(setup, "base", lambda: tmp_path / "pc")
    monkeypatch.setattr(setup, "STATE", tmp_path / "setup.json")
    monkeypatch.setattr(setup, "tools", lambda: [{"tool": "git", "state": "ok", "found": "2", "wanted": "", "need": "required", "why": ""}])
    return tmp_path


def status(d):
    return {s["step"]: s["status"] for s in d["steps"]}


def test_every_studio_has_a_place_that_the_others_expect():
    """The studios find each other by folder name, so the name here has to be one that the discovery knows, too."""
    import re
    cfg, plan = st.config()["studios"], setup.plan()
    assert list(plan["studios"]) == list(cfg)
    for k, v in plan["studios"].items():
        assert [x for x, c in cfg.items() if re.search(c["folder"], v["folder"])] == [k]
    assert len({v["repo"] for v in plan["studios"].values()}) == len(cfg)
    assert all(x["studio"] in cfg and (not x.get("needs") or x["needs"] in plan["tools"]) for x in plan["steps"])


def test_receives_and_can_run_again(new_pc):
    d = setup.setup(source=str(new_pc / "source"), only=["orchestrator"])
    assert d["ok"] and (new_pc / "pc/코어 파이프라인/a.txt").is_file() and (new_pc / "pc/AI 게임 마스터 오케스트레이터 파이프라인/a.txt").is_file()
    (new_pc / "pc/코어 파이프라인/a.txt").write_text("mine", encoding="utf-8")
    again = setup.setup(source=str(new_pc / "source"), only=["orchestrator"], update=True)
    assert again["ok"] and (new_pc / "pc/코어 파이프라인/a.txt").read_text(encoding="utf-8") == "mine"


def test_update_keeps_the_users_changes(new_pc):
    """Any change used to stop the update, and making one game changes a file: nobody would have got a new version."""
    core, at = new_pc / "source/playfoundry-core", new_pc / "pc/코어 파이프라인"
    update = lambda: setup.setup(source=str(new_pc / "source"), only=["core"], update=True)
    commit(core, "b.txt")
    update()
    (at / "a.txt").write_text("mine", encoding="utf-8")
    (at / "game.txt").write_text("my game", encoding="utf-8")
    commit(core, "b.txt", "2")                                               # another file: the new version comes, the change stays
    assert status(update())["코어 파이프라인: 받기"] == "done"
    assert [(at / n).read_text(encoding="utf-8") for n in ("a.txt", "b.txt", "game.txt")] == ["mine", "2", "my game"]
    commit(core, "a.txt", "3")                                               # the same file: the user decides
    d = update()
    assert status(d)["코어 파이프라인: 받기"] == "kept" and (at / "a.txt").read_text(encoding="utf-8") == "mine" and any("a.txt" in t for t in d["todo"])


def test_update_takes_the_new_records(new_pc, monkeypatch):
    """Test results that the tools write into a studio are not the user's changes."""
    p = setup.plan()
    p["studios"]["core"] = p["studios"]["core"] | {"records": ["a.txt"]}
    monkeypatch.setattr(setup, "plan", lambda: p)
    setup.setup(source=str(new_pc / "source"), only=["core"])
    (new_pc / "pc/코어 파이프라인/a.txt").write_text("local result", encoding="utf-8")
    commit(new_pc / "source/playfoundry-core", text="2")
    d = setup.setup(source=str(new_pc / "source"), only=["core"], update=True)
    assert d["ok"] and (new_pc / "pc/코어 파이프라인/a.txt").read_text(encoding="utf-8") == "2"


def test_update_takes_the_new_version(new_pc):
    setup.setup(source=str(new_pc / "source"), only=["core"])
    commit(new_pc / "source/playfoundry-core", text="2")
    assert (new_pc / "pc/코어 파이프라인/a.txt").read_text(encoding="utf-8") == "1"
    setup.setup(source=str(new_pc / "source"), only=["core"], update=True)
    assert (new_pc / "pc/코어 파이프라인/a.txt").read_text(encoding="utf-8") == "2"


def test_missing_repository_is_a_failure(new_pc):
    d = setup.setup(source=str(new_pc / "source"), only=["qa"])
    assert not d["ok"] and "AI QA 파이프라인: 받기" in [s["step"] for s in d["steps"] if s["status"] == "failed"]


def test_stops_without_required_programs_and_check_changes_nothing(new_pc, monkeypatch):
    monkeypatch.setattr(setup, "tools", lambda: [{"tool": "python", "state": "missing", "found": None, "wanted": "3.12 이상", "need": "required", "why": "x"}])
    assert setup.setup(check=True)["ok"] is False and not (new_pc / "pc").exists()
    with pytest.raises(EcoError) as e:
        setup.setup(source=str(new_pc / "source"))
    assert e.value.code == "TOOLS_MISSING" and any("Python.Python" in t for t in e.value.details["todo"]) and not (new_pc / "pc").exists()


def test_programs_are_only_installed_after_a_yes(new_pc, monkeypatch):
    ran = []
    monkeypatch.setattr(setup, "tools", lambda: [{"tool": "ffmpeg", "state": "missing", "found": None, "wanted": "", "need": "feature", "why": "x"}])
    monkeypatch.setattr(setup, "install_tools", lambda names: ran.extend(names) or [])
    for ask in (None, lambda q: False):
        setup.setup(source=str(new_pc / "source"), only=["core"], ask=ask)
    assert not ran
    setup.setup(source=str(new_pc / "source"), only=["core"], ask=lambda q: True)
    assert ran == ["ffmpeg"]


def test_versions(monkeypatch):
    found = {"git": "2.5", "uv": None, "python": "3.9.1", "unity": "2022.3.1f1", "dotnet": None, "node": "24.1.0"}
    monkeypatch.setattr(setup.analysis, "tools", lambda: found)
    s = {t["tool"]: t["state"] for t in setup.tools()}
    assert (s["git"], s["uv"], s["python"], s["unity"], s["node"]) == ("ok", "missing", "too old", "wrong version", "ok")


def test_existing_core_configuration_is_reported_not_changed(new_pc):
    pc = new_pc / "pc"
    for k in ("core", "art", "design"):
        (pc / setup.plan()["studios"][k]["folder"]).mkdir(parents=True)
    (pc / "게임 디자인 파이프라인/STUDIO_MANIFEST.json").write_text("{}", encoding="utf-8")
    f = pc / "코어 파이프라인/config/studios.yaml"
    f.parent.mkdir()
    f.write_text("studios:\n  - {id: art-studio, root_path: C:/gone}\n", encoding="utf-8")
    before = f.read_bytes()
    r = setup.register(["core", "art", "design"])
    assert f.read_bytes() == before and r["status"] == "kept" and "design-studio" in r["todo"] and "art-studio" in r["detail"]


def test_core_configuration_of_a_new_computer(new_pc, monkeypatch):
    pc, plan = new_pc / "pc", setup.plan()["studios"]
    for k in ("core", "art", "design", "qa"):
        (pc / plan[k]["folder"]).mkdir(parents=True)
    (pc / plan["design"]["folder"] / "STUDIO_MANIFEST.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(setup, "run", lambda *a, **k: {"exit_code": 0, "stdout": '[{"studio_id": "art-studio", "ok": true}]', "stderr": ""})
    assert setup.register(["core", "art", "design", "qa"])["status"] == "done"
    d = yaml.safe_load((pc / "코어 파이프라인/config/studios.yaml").read_text(encoding="utf-8"))["studios"]
    assert [e["id"] for e in d] == ["art-studio", "design-studio"]                             # qa has no manifest here, so it is not claimed
    assert d[0]["adapter"] == "art" and "DESIGNSTUDIO_DB" in d[1]["options"]["env"] and str(pc.as_posix()) in d[0]["root_path"]


def test_a_database_that_was_there_is_left_alone(new_pc, monkeypatch):
    folder = new_pc / "pc" / setup.plan()["studios"]["research"]["folder"]
    commit(folder)
    data = new_pc / "argl"
    data.mkdir()
    monkeypatch.setenv("ARGL_HOME", str(data))
    x = next(s for s in setup.plan()["steps"] if s.get("own_data"))
    assert setup.extra_step(x, {}, set())["status"] == "kept"
    assert setup.extra_step({**x, "needs": "node"}, {}, {"node"})["status"] == "blocked"


def test_command_line(monkeypatch, capsys):
    monkeypatch.setattr(setup, "setup", lambda *a: {"ok": False, "given": a[:6]})
    assert cli.main(["setup", "--source", "https://example.com/x", "--only", "art", "--update", "--voice", "--json"]) == 1
    assert '"https://example.com/x"' in capsys.readouterr().out
    assert (ROOT / "setup.ps1").read_bytes().startswith(b"\xef\xbb\xbf")                       # Windows PowerShell reads Korean only with a BOM


@pytest.mark.parametrize("origin, expected", [("https://github.com/me/playfoundry.git", "https://github.com/me"), ("git@github.com:me/playfoundry.git", "git@github.com:me"), (None, None)])
def test_repositories_are_beside_the_one_this_copy_came_from(tmp_path, monkeypatch, origin, expected):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    if origin:
        subprocess.run(["git", "-C", str(tmp_path), "remote", "add", "origin", origin], check=True)
    monkeypatch.setattr(setup, "ROOT", tmp_path)
    assert setup.source_of(None) == expected and setup.source_of("https://x.test/y/") == "https://x.test/y"
