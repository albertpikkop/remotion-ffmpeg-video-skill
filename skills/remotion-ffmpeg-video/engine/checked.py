"""The plan check, once for each plan: preview and render take the result of the same plan, the same files and the same engine."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Iterator

import notes
from schema import ValidationResult, validate_plan

ENGINE_DIR = Path(__file__).resolve().parent
NOTE = ".plan-checked.json"


def _texts(part: Any) -> Iterator[str]:
    if isinstance(part, str):
        yield part
    elif isinstance(part, (dict, list)):
        for inner in part.values() if isinstance(part, dict) else part:
            yield from _texts(inner)


def _is_file(place: Path) -> bool:
    try:
        return place.is_file()
    except OSError:  # a long text, such as the hint for the listener, is no file name
        return False


def fingerprint(plan: dict[str, Any], plan_dir: Path, assets_dir: Path | None) -> str:
    """Changes with the plan, with any file it names and with any line of the engine."""
    files = []
    for text in sorted({t for t in _texts(plan) if 0 < len(t) < 1000 and "\n" not in t}):
        places = [Path(text).expanduser(), plan_dir / text, *([assets_dir / text] if assets_dir else [])]
        files += [f"{p}|{p.stat().st_size}|{p.stat().st_mtime_ns}" for p in places if p.is_absolute() and _is_file(p)]
    code = [hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted([*ENGINE_DIR.glob("*.py"), *ENGINE_DIR.glob("*.swift")])]
    return hashlib.sha256(json.dumps([plan, files, code, str(assets_dir)], sort_keys=True).encode("utf-8")).hexdigest()


def check(plan: dict[str, Any], plan_dir: Path, assets_dir: Path | None = None) -> ValidationResult:
    """validate_plan with all files, or its kept result. Only a plan that passed is kept."""
    note, now = plan_dir / NOTE, fingerprint(plan, plan_dir, assets_dir)
    kept = notes.read(note) or {}
    if kept.get("fingerprint") == now and "warnings" in kept and "summary" in kept:
        print("[check] This plan has passed already, and nothing has changed since", flush=True)
        return ValidationResult(ok=True, warnings=kept["warnings"], summary=kept["summary"])
    found = validate_plan(plan, plan_dir, assets_dir=assets_dir, check_files=True)
    if found.ok:
        notes.write(note, {"fingerprint": now, "warnings": found.warnings, "summary": found.summary})
    return found
