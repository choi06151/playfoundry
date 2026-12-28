"""Open a result file and check that it really is what it claims to be. Existence and a checksum alone prove nothing about content."""
from __future__ import annotations

import hashlib
import json
import struct
import wave
import zipfile
from pathlib import Path
from typing import Any

from .util import run


def _png(p: Path) -> dict[str, Any]:
    b = p.read_bytes()
    if b[:8] != b"\x89PNG\r\n\x1a\n" or b[12:16] != b"IHDR":
        raise ValueError("PNG가 아니다")
    if b"IEND" not in b[-16:]:
        raise ValueError("PNG가 중간에 끊겼다")
    w, h, depth, color = struct.unpack(">IIBB", b[16:26])
    if not w or not h:
        raise ValueError("크기가 0이다")
    return {"width": w, "height": h, "bit_depth": depth, "alpha": color in (4, 6) or b"tRNS" in b[:4096]}


def _wav(p: Path) -> dict[str, Any]:
    try:
        with wave.open(str(p)) as w:
            n, data = w.getnframes(), w.readframes(min(w.getnframes(), w.getframerate() * 30))
            if not n:
                raise ValueError("소리가 비어 있다")
            return {"seconds": round(n / w.getframerate(), 3), "sample_rate": w.getframerate(), "channels": w.getnchannels(), "bits": w.getsampwidth() * 8, "silent": not any(data)}
    except wave.Error:                                                       # float WAV: decode it for real
        return _ffmpeg(p)


def _ffmpeg(p: Path) -> dict[str, Any]:
    r = run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,codec_name,sample_rate,channels,width,height:format=duration", "-of", "json", str(p)], timeout=30)
    if r["exit_code"] is None:
        raise RuntimeError("ffprobe가 없어 확인하지 못했다")
    d = json.loads(r["stdout"] or "{}")
    if r["exit_code"] or not d.get("streams"):
        raise ValueError(f"디코딩할 수 없다: {r['stderr'][:200]}")
    if (x := run(["ffmpeg", "-v", "error", "-i", str(p), "-t", "30", "-f", "null", "-"], timeout=60))["stderr"].strip():
        raise ValueError(f"디코딩 오류: {x['stderr'][:200]}")
    s = d["streams"][0]
    return {"seconds": round(float(d["format"].get("duration", 0)), 3), **{k: s[k] for k in ("codec_name", "sample_rate", "channels", "width", "height") if k in s}}


def _glb(p: Path) -> dict[str, Any]:
    b = p.read_bytes()
    magic, version, length = struct.unpack("<4sII", b[:12])
    if magic != b"glTF" or length != len(b):
        raise ValueError("GLB 머리말이나 길이가 맞지 않는다")
    n, kind = struct.unpack("<I4s", b[12:20])
    if kind != b"JSON":
        raise ValueError("JSON chunk가 없다")
    d = json.loads(b[20:20 + n])
    tris = sum((d["accessors"][x["indices"]]["count"] if "indices" in x else d["accessors"][x["attributes"]["POSITION"]]["count"]) // 3 for m in d.get("meshes", []) for x in m["primitives"])
    if not tris:
        raise ValueError("삼각형이 없다")
    return {"version": version, "meshes": len(d["meshes"]), "triangles": tris, "materials": len(d.get("materials", [])), "skins": len(d.get("skins", [])), "animations": len(d.get("animations", []))}


def _json(p: Path) -> dict[str, Any]:
    d = json.loads(p.read_text(encoding="utf-8-sig"))
    if d in ({}, [], None, ""):
        raise ValueError("내용이 비어 있다")
    return {"keys": list(d)[:12]} if isinstance(d, dict) else {"items": len(d)} if isinstance(d, list) else {}


def _zip(p: Path) -> dict[str, Any]:
    with zipfile.ZipFile(p) as z:
        if bad := z.testzip():
            raise ValueError(f"{bad}가 손상되었다")
        if any(n.startswith(("/", "\\")) or ".." in Path(n).parts for n in z.namelist()):
            raise ValueError("압축 파일에 폴더 밖을 가리키는 경로가 있다")
        return {"files": len(z.namelist())}


def _head(magic: bytes, name: str):
    def check(p: Path) -> dict[str, Any]:
        with p.open("rb") as f:
            if not f.read(len(magic)).startswith(magic):
                raise ValueError(f"{name} 파일이 아니다")
        return {}
    return check


def _text(p: Path) -> dict[str, Any]:
    t = p.read_text(encoding="utf-8")
    if not t.strip():
        raise ValueError("내용이 비어 있다")
    return {"characters": len(t)}


READERS = {".png": _png, ".wav": _wav, ".ogg": _ffmpeg, ".flac": _ffmpeg, ".mp3": _ffmpeg, ".mp4": _ffmpeg, ".glb": _glb, ".json": _json, ".zip": _zip, ".fbx": _head(b"Kaydara FBX Binary", "FBX"),
           ".md": _text, ".csv": _text, ".html": _text, ".uxml": _text, ".uss": _text, ".txt": _text}


def check_file(path: Path | str) -> dict[str, Any]:
    """level: 'content' = the format was read; 'exists' = only existence and size are known."""
    p = Path(path)
    if p.is_dir():
        files = [f for f in p.rglob("*") if f.is_file()]
        parts = [check_file(f) for f in files[:200]]
        return {"ok": bool(files) and all(x["ok"] for x in parts), "level": "content" if any(x["level"] == "content" for x in parts) else "exists", "files": len(files), "problems": [y for x in parts for y in x["problems"]][:10]}
    if not p.is_file():
        return {"ok": False, "level": "none", "problems": [f"{p.name}: 파일이 없다"]}
    size = p.stat().st_size
    if not size:
        return {"ok": False, "level": "exists", "problems": [f"{p.name}: 빈 파일이다"]}
    out: dict[str, Any] = {"ok": True, "level": "exists", "bytes": size, "problems": []}
    if reader := READERS.get(p.suffix.lower()):
        try:
            out |= {"level": "content", "info": reader(p)}
        except RuntimeError as e:
            out["note"] = str(e)
        except Exception as e:  # noqa: BLE001  any damage must become a finding, not a crash of the check
            out |= {"ok": False, "level": "content", "problems": [f"{p.name}: {e}"]}
    return out


def check_artifact(a: dict[str, Any]) -> dict[str, Any]:
    """An artifact record of Core: the file, its checksum, and what a reader finds inside."""
    if not a.get("file_path"):
        return {"artifact_id": a.get("artifact_id"), "name": a.get("name"), "ok": bool(a.get("uri")), "level": "none", "problems": [] if a.get("uri") else ["파일도 주소도 없다"]}
    p = Path(a["file_path"])
    out = check_file(p)
    if p.is_file() and a.get("checksum") and a["checksum"] != "sha256:" + hashlib.sha256(p.read_bytes()).hexdigest():
        out["ok"] = False
        out["problems"].append(f"{p.name}: checksum이 등록한 값과 다르다")
    return {"artifact_id": a.get("artifact_id"), "name": a.get("name"), "type": a.get("artifact_type"), "qa_status": a.get("qa_status"), "is_mock": bool(a.get("metadata", {}).get("is_mock")), **out}
