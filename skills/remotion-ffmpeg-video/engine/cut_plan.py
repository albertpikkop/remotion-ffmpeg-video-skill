"""The plan as it is really cut: pauses taken out, every time moved along, every shot lasting until the next one.

The plan check and the render both start from this one answer, so what the check measures is what gets rendered.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, NamedTuple

import screen_place
from audio_cuts import compute_rms_db, extract_mono_f32, remap_plan_to_timeline, tighten_pieces_from_waveform
from schema import compute_timeline


class Cut(NamedTuple):
    plan: dict[str, Any]
    timeline: dict[str, Any]
    report: list[dict[str, Any]]  # what was tightened, piece by piece; empty when the pauses stay as planned


def pause_settings(plan: dict[str, Any]) -> dict[str, Any]:
    """The settings for taking pauses out, empty when the plan leaves them in."""
    asked = (plan.get("source") or {}).get("pause_tightening") or plan.get("pause_tightening")
    return asked if isinstance(asked, dict) and asked.get("enabled", False) else {}


def _joined(plan: dict[str, Any], timeline: dict[str, Any]) -> dict[str, Any]:
    return {**plan, "shots": screen_place.join_shots(plan.get("shots") or [], timeline["total_seconds"])}


def cut(plan: dict[str, Any], recording: Path | None = None, duration_s: float | None = None) -> Cut:
    """recording: where the pauses are looked up. Without it the plan is taken as it was written."""
    planned, asked = compute_timeline(plan), pause_settings(plan)
    if not asked or recording is None:
        return Cut(_joined(plan, planned), planned, [])
    rms_db, floor_db = compute_rms_db(extract_mono_f32(recording, sample_rate=16000), sample_rate=16000, frame_ms=10)
    pieces, report = tighten_pieces_from_waveform(
        pieces=plan["pieces"], rms_db=rms_db, floor_db=floor_db, fps=planned["fps"], config=asked, source_duration_s=duration_s)
    timeline = compute_timeline({**plan, "pieces": pieces})
    return Cut(_joined(remap_plan_to_timeline(plan, planned, timeline, pieces), timeline), timeline, report)
