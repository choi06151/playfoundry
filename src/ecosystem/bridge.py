"""Bridge between studios whose artifact names do not fit yet. Core starts it like any other studio (Integration/Bridge/STUDIO_MANIFEST.json).

It changes the declared type of a document or reads one part of it. It never invents, converts or repairs content: a document that
lacks what the next studio needs is refused. When the studios agree on names, the entry in ACCEPTED can be deleted."""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

# (type of the source, type for the consumer) -> top-level keys that must exist, and why the pair is needed
ACCEPTED: dict[tuple[str, str], tuple[tuple[str, ...], str]] = {
    ("level_specification", "map_data"): (("rooms",), "World adapter가 map_data.json을 level_specification으로 등록한다. Development는 map_data만 받는다"),
    ("level_specification", "data"): (("rooms",), "Audio의 audio.plan_level은 data, level만 받는다"),
    ("tilemap", "map_data"): (("rooms",), "Development는 map_data만 받는다"),
}


class Refused(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _load(a: dict[str, Any]) -> Any:
    try:
        return json.loads(Path(a["file_path"]).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as e:
        raise Refused("SOURCE_NOT_JSON", f"'{a['name']}'을 JSON으로 읽지 못했다: {e}") from None


def _source(request: dict[str, Any]) -> dict[str, Any]:
    items = (request.get("artifacts") or {}).get("source") or []
    if len(items) != 1:
        raise Refused("SOURCE_REQUIRED", "source 결과물이 하나 필요하다")
    return items[0]


def retype(request: dict[str, Any]) -> dict[str, Any]:
    a, to = _source(request), request["input"]["to_type"]
    rule = ACCEPTED.get((a["artifact_type"], to))
    if not rule:
        raise Refused("PAIR_NOT_ACCEPTED", f"{a['artifact_type']} -> {to}는 확인된 짝이 아니다")
    data = _load(a)
    if missing := [k for k in rule[0] if not isinstance(data, dict) or k not in data]:
        raise Refused("CONTENT_DOES_NOT_FIT", f"'{a['name']}'에 {', '.join(missing)}가 없어 {to}로 쓸 수 없다")
    src = Path(a["file_path"])
    dst = Path(request["output_dir"]) / src.name
    shutil.copyfile(src, dst)
    digest = hashlib.sha256(dst.read_bytes()).hexdigest()
    return {"status": "succeeded", "output": {"from": a["artifact_type"], "to": to, "sha256": digest}, "warnings": [f"이름만 바꿨다. 근본 해결은 Studio의 manifest를 맞추는 것이다: {rule[1]}"],
            "artifacts": [{"name": f"{a['name'][:150]}-as-{to}", "artifact_type": to, "file_path": dst.name, "mime_type": "application/json", "provenance": {"bridge": "retype", "source_artifact": a["artifact_id"], "unchanged_content": True}}]}


def extract(request: dict[str, Any]) -> dict[str, Any]:
    a = _source(request)
    value = _load(a)
    for part in filter(None, request["input"]["path"].split(".")):
        try:
            value = value[int(part)] if isinstance(value, list) else value[part]
        except (KeyError, IndexError, ValueError, TypeError):
            raise Refused("PATH_NOT_FOUND", f"'{a['name']}'에 {request['input']['path']}가 없다 ('{part}'에서 멈춤)") from None
    if len(json.dumps(value)) > 100_000:
        raise Refused("VALUE_TOO_LARGE", "꺼낸 값이 100 KB보다 크다. 결과물로 넘겨야 한다")
    return {"status": "succeeded", "output": {"data": value, "source_artifact": a["artifact_id"]}, "artifacts": []}


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("command", choices=["run", "health"])
    p.add_argument("--request")
    p.add_argument("--result")
    a = p.parse_args()
    if a.command == "health":
        print("ok")
        return 0
    req = json.loads(Path(a.request).read_text(encoding="utf-8"))
    code = 0
    try:
        res = {"bridge.retype": retype, "bridge.extract": extract}[req["capability_id"]](req)
    except Refused as e:
        code, res = 2, {"status": "failed", "error": {"code": e.code, "message": str(e), "category": "validation", "retryable": False, "source": "integration-bridge"}}
    Path(a.result).write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
