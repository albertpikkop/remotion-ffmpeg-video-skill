"""Small files the engine keeps for itself: what was checked, what was heard, where his head is, what was rendered."""
from __future__ import annotations

import hashlib
import json
import os
import uuid
from pathlib import Path
from typing import Any


def read(place: Path) -> dict[str, Any] | None:
    """What stands there. Nothing there, or half written, or not one of ours: None, and it is worked out anew."""
    try:
        kept = json.loads(place.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return kept if isinstance(kept, dict) else None


def write(place: Path, content: dict[str, Any]) -> None:
    """All of it or nothing: two runs at once never see each other's half."""
    place.parent.mkdir(parents=True, exist_ok=True)
    half = place.with_name(f"{place.name}.{os.getpid()}-{uuid.uuid4().hex[:8]}")
    try:
        half.write_text(json.dumps(content, ensure_ascii=False), encoding="utf-8")
        os.replace(half, place)
    finally:
        half.unlink(missing_ok=True)


def fingerprint(place: Path) -> str:
    """The checksum of a file, however large it is."""
    digest = hashlib.sha256()
    with open(place, "rb") as file:
        while block := file.read(1 << 22):
            digest.update(block)
    return digest.hexdigest()
