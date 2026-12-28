"""studio.ps1 passes everything to the studio's own command line."""
import sys

import pytest

from ecosystem import setup, studio, studios as st


@pytest.fixture
def fake(tmp_path, monkeypatch):
    (tmp_path / "echo.py").write_text("import os, sys\nprint(os.getcwd(), sys.argv[1:], os.environ.get('PYTHONPATH'))\nsys.exit(7)\n", encoding="utf-8")
    plan = {"studios": {"audio": {"command": ["python", "-m", "echo"]}, "world": {"command": ["bin/world.exe"]}}}
    s = type("S", (), {"key": "audio", "title": "Audio", "root": tmp_path, "python": sys.executable})()
    monkeypatch.setattr(setup, "plan", lambda: plan)
    monkeypatch.setattr(st, "get", lambda k: s if k == "audio" else type("S", (), {"key": k, "title": k, "root": tmp_path, "python": None})())
    monkeypatch.setattr(st, "studios", lambda: {"audio": s})
    return tmp_path


def test_arguments_folder_and_exit_code_are_the_studios_own(fake, monkeypatch, capfd):
    monkeypatch.setenv("PYTHONPATH", "elsewhere")
    assert studio.main(["audio", "spec", "--title", "두 단어"]) == 7
    out = capfd.readouterr().out
    assert str(fake) in out and "['spec', '--title', '두 단어']" in out and out.strip().endswith("None")


def test_unknown_and_unbuilt_studios_are_said_plainly(fake, capsys):
    assert studio.main(["music"]) == 2 and "'music'" in capsys.readouterr().err
    assert studio.main(["--help"]) == 0
    with pytest.raises(SystemExit, match="빌드"):
        studio.main(["world"])
