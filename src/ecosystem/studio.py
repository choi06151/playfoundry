"""Run the command line of any studio from one place: studio.ps1 <studio> <arguments>. Input, output and exit code are the studio's own."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from . import setup, studios as st


def command(key: str) -> tuple[list[str], Path]:
    s = st.get(key)
    if not s.root:
        raise SystemExit(f"{s.title}의 폴더가 없다. 먼저 .\\setup.ps1을 실행한다")
    exe, *rest = setup.plan()["studios"][s.key]["command"]
    if exe == "python":
        return [str(s.python or "python"), "-X", "utf8", *rest], s.root
    if not (s.root / exe).is_file():
        raise SystemExit(f"{s.title}이(가) 아직 빌드되지 않았다. .\\setup.ps1을 실행한다")
    return [str(s.root / exe), *rest], s.root


def main(argv: list[str]) -> int:
    if not argv or argv[0] in ("-h", "--help") or argv[0] not in setup.plan()["studios"]:
        if argv and argv[0] not in ("-h", "--help"):
            print(f"'{argv[0]}' 스튜디오는 없다.\n", file=sys.stderr)
        print("사용법: .\\studio.ps1 <스튜디오> <명령>     명령 목록: .\\studio.ps1 <스튜디오> --help\n")
        for k, s in st.studios().items():
            print(f"  {k:<13}{s.title}{'' if s.root else '  (설치되지 않음)'}")
        return 0 if not argv or argv[0] in ("-h", "--help") else 2
    cmd, folder = command(argv[0])
    env = {k: v for k, v in os.environ.items() if k not in ("VIRTUAL_ENV", "ECOSYSTEM_HOME", "PYTHONPATH")} | {"PYTHONUTF8": "1"}
    try:
        return subprocess.run([*cmd, *argv[1:]], cwd=folder, env=env).returncode
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
