"""Strict edit-plan.json validation, timeline computation, and path resolution."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

VALID_SHOT_KINDS = {
    "talking",
    "pip_speaker_over_broll",
    "pip_broll_over_speaker",
    "letterbox_3box",
    "raw_vs_edited_wipe",
    "broll_full",
    "end_hold",
}

BROLL_ONE_CLIP_KINDS = {
    "pip_speaker_over_broll",
    "pip_broll_over_speaker",
    "broll_full",
}

VALID_OVERLAY_MODES = {
    "standard",
    "clean_talking_head",
}

VALID_LOGO_POSITIONS = {
    "top_left",
    "top_right",
}

VALID_END_CTA_MODES = {
    "top_card",
    "lower_pill",
    "end_card",
}

VALID_MEMORY_POINT_LAYOUTS = {
    "top_band",
    "side_stack",
    "overlay_plain",
}

VALID_CAPTION_STYLES = {
    "pill",
    "clean_text",
}

VALID_CAPTION_ANIMATIONS = {
    "pop",
    "calm",
}

SAFE_CARD_TOP_MIN = 280
SAFE_CARD_TOP_MAX = 470
SAFE_LETTERBOX_CARD_TOP_MIN = 1018
SAFE_LETTERBOX_CARD_TOP_MAX = 1120
SAFE_CAPTION_Y_MIN = 1230
SAFE_CAPTION_Y_MAX = 1420
SAFE_TOP_BAND_CAPTION_Y_MAX = 1520
SAFE_LOWER_CTA_TOP_MIN = 1230
SAFE_LOWER_CTA_TOP_MAX = 1460
SAFE_LOGO_TOP_MIN = 80
SAFE_LOGO_TOP_MAX = 260
SAFE_LOGO_WIDTH_MIN = 60
SAFE_LOGO_WIDTH_MAX = 420

SLUG_RE = re.compile(r"\A[a-zA-Z0-9][a-zA-Z0-9._-]*\Z")
CROP_EXPR_RE = re.compile(r"\A[0-9a-zA-Z_+\-*/()., \t]+\Z")


def is_valid_slug(value: Any) -> bool:
    """Allow safe single-component identifiers; reject '.', '..', separators, quotes, spaces, and newlines."""
    if not isinstance(value, str) or not value:
        return False
    if ".." in value:
        return False
    return bool(SLUG_RE.match(value))


def is_valid_crop_coord(value: Any) -> bool:
    """Allow finite int/float or FFmpeg arithmetic expression without filtergraph injection chars."""
    if isinstance(value, bool):
        return False
    if isinstance(value, (int, float)):
        return value == value and abs(float(value)) != float("inf")
    if isinstance(value, str):
        return bool(value.strip()) and bool(CROP_EXPR_RE.match(value))
    return False


@dataclass
class ValidationResult:
    ok: bool
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    summary: dict[str, Any] = field(default_factory=dict)


def resolve_asset_path(raw_path: str, plan_dir: Path, assets_dir: Path | None = None) -> Path:
    """Resolve an asset path: absolute, relative to assets_dir, or relative to plan_dir."""
    p = Path(raw_path).expanduser()
    if p.is_absolute():
        return p
    if assets_dir is not None:
        cand = assets_dir / p
        if cand.exists():
            return cand.resolve()
    cand2 = plan_dir / p
    if cand2.exists():
        return cand2.resolve()
    return (assets_dir / p if assets_dir is not None else cand2).resolve()


def get_banned_terms(plan: dict[str, Any]) -> list[str]:
    """Read banned terms from top-level plan.banned_terms and/or plan.qa.banned_terms."""
    terms: list[str] = []
    for src in (plan.get("banned_terms"), (plan.get("qa") or {}).get("banned_terms")):
        if isinstance(src, list):
            for t in src:
                if isinstance(t, str) and t.strip():
                    terms.append(t.strip())
    # Deduplicate preserving order
    seen: set[str] = set()
    out: list[str] = []
    for t in terms:
        k = t.lower()
        if k not in seen:
            seen.add(k)
            out.append(t)
    return out


def compute_piece_frames(piece: dict[str, Any], fps: int) -> int:
    """Compute exact integer frame count for a piece."""
    if "frames" in piece and piece["frames"] is not None:
        return int(piece["frames"])
    start = float(piece["start"])
    end = float(piece["end"])
    return int(round((end - start) * fps))


def compute_timeline(plan: dict[str, Any]) -> dict[str, Any]:
    """Compute exact frame-aligned piece timings, cut times, and total duration."""
    fps = int(plan.get("fps", 30))
    pieces_raw = plan.get("pieces", [])
    end_hold_s = float(plan.get("end_hold_s", 1.2))
    end_hold_frames = int(round(end_hold_s * fps))

    pieces_meta: list[dict[str, Any]] = []
    cut_times: list[float] = []
    out_frames = 0

    for idx, p in enumerate(pieces_raw):
        pid = p.get("id") or f"p{idx + 1}"
        start = float(p["start"])
        nframes = compute_piece_frames(p, fps)
        dur = nframes / fps
        out_start = out_frames / fps
        out_end = (out_frames + nframes) / fps
        pieces_meta.append({
            "id": pid,
            "src_start": round(start, 6),
            "src_end": round(start + dur, 6),
            "out_start": round(out_start, 4),
            "out_end": round(out_end, 4),
            "frames": nframes,
            "crop": p.get("crop"),
            "unsharp": bool(p.get("unsharp", False)),
            "fade_in_s": float(p.get("fade_in_s", 0.012)),
            "fade_out_s": float(p.get("fade_out_s", 0.012)),
        })
        out_frames += nframes
        if idx < len(pieces_raw) - 1:
            cut_times.append(round(out_frames / fps, 4))

    total_frames = out_frames + end_hold_frames
    total_s = round(total_frames / fps, 4)
    return {
        "fps": fps,
        "end_hold_frames": end_hold_frames,
        "end_hold_s": round(end_hold_frames / fps, 4),
        "total_frames": total_frames,
        "total_seconds": total_s,
        "cut_times_s": cut_times,
        "pieces": pieces_meta,
    }


def map_timeline_to_source(t_out: float, timeline: dict[str, Any]) -> float:
    """Map an output spine timestamp (seconds) back to source A-roll timestamp."""
    for p in timeline["pieces"]:
        if t_out <= p["out_end"] + 1e-4:
            delta = max(0.0, t_out - p["out_start"])
            return p["src_start"] + delta
    if timeline["pieces"]:
        return timeline["pieces"][-1]["src_end"]
    return 0.0


def map_source_to_timeline(t_src: float, timeline: dict[str, Any]) -> float:
    """Map a source A-roll timestamp (seconds) forward onto an output spine timestamp."""
    pieces = timeline.get("pieces") or []
    if not pieces:
        return 0.0
    for idx, p in enumerate(pieces):
        if t_src < p["src_start"] - 1e-4:
            return 0.0 if idx == 0 else float(pieces[idx - 1]["out_end"])
        if t_src <= p["src_end"] + 1e-4:
            delta = max(0.0, min(p["src_end"] - p["src_start"], t_src - p["src_start"]))
            return float(p["out_start"]) + delta
    return float(pieces[-1]["out_end"])


def find_banned_hits(texts: list[tuple[str, str]], banned_terms: list[str]) -> list[str]:
    """Return list of human-readable violations where banned_terms appear in (label, text)."""
    hits: list[str] = []
    if not banned_terms:
        return hits
    for label, text in texts:
        if not text:
            continue
        clean = text.replace("==", "")
        for term in banned_terms:
            if re.search(re.escape(term), clean, flags=re.IGNORECASE):
                hits.append(f"Banned term '{term}' found in {label}: {clean!r}")
    return hits


def validate_plan(
    plan: dict[str, Any],
    plan_dir: Path,
    assets_dir: Path | None = None,
    check_files: bool = True,
    source_duration_s: float | None = None,
) -> ValidationResult:
    """Fail-fast validation of edit-plan.json before spending render time."""
    errors: list[str] = []
    warnings: list[str] = []

    if not isinstance(plan, dict):
        return ValidationResult(ok=False, errors=["Plan root must be a JSON object."])

    # 1. Basic metadata
    name = plan.get("name")
    if not is_valid_slug(name):
        errors.append(
            "Plan 'name' must match ^[a-zA-Z0-9][a-zA-Z0-9._-]*$ without '..' or path separators."
        )

    fps = int(plan.get("fps", 30))
    width = int(plan.get("width", 1080))
    height = int(plan.get("height", 1920))
    if fps not in (24, 25, 30, 60):
        errors.append(f"Unsupported fps={fps}; expected 24, 25, 30, or 60.")
    if width <= 0 or height <= 0 or width % 2 != 0 or height % 2 != 0:
        errors.append(f"Invalid canvas size {width}x{height}; must be positive even integers.")

    overlay_mode = str(plan.get("overlay_mode", "standard"))
    if overlay_mode not in VALID_OVERLAY_MODES:
        errors.append(
            f"overlay_mode='{overlay_mode}' invalid; valid: {sorted(VALID_OVERLAY_MODES)}."
        )

    mp_early = plan.get("memory_points")
    has_top_band_mp = bool(
        isinstance(mp_early, dict)
        and mp_early.get("enabled", False)
        and str(mp_early.get("layout", "top_band")) == "top_band"
    )
    cap_y_max = SAFE_TOP_BAND_CAPTION_Y_MAX if has_top_band_mp else SAFE_CAPTION_Y_MAX
    caption_y = int(plan.get("caption_y", 1255))
    if not (SAFE_CAPTION_Y_MIN <= caption_y <= cap_y_max):
        errors.append(
            f"caption_y={caption_y} is outside safe zone [{SAFE_CAPTION_Y_MIN}..{cap_y_max}]."
        )
    if plan.get("caption_scale") is not None:
        cs = float(plan["caption_scale"])
        if not (0.65 <= cs <= 1.25):
            errors.append(f"caption_scale={cs} must be within [0.65..1.25].")
    caption_style = str(plan.get("caption_style", "pill"))
    if caption_style not in VALID_CAPTION_STYLES:
        errors.append(f"caption_style='{caption_style}' invalid; valid: {sorted(VALID_CAPTION_STYLES)}.")
    caption_animation = str(plan.get("caption_animation", "pop"))
    if caption_animation not in VALID_CAPTION_ANIMATIONS:
        errors.append(f"caption_animation='{caption_animation}' invalid; valid: {sorted(VALID_CAPTION_ANIMATIONS)}.")
    if plan.get("caption_emphasis_scale") is not None:
        ces = float(plan["caption_emphasis_scale"])
        if not (1.0 <= ces <= 1.45):
            errors.append(f"caption_emphasis_scale={ces} must be within [1.0..1.45].")
    if plan.get("caption_weight") is not None:
        cw = int(plan["caption_weight"])
        if cw not in (700, 800, 900):
            errors.append(f"caption_weight={cw} must be 700, 800, or 900.")

    # 2. Source
    source = plan.get("source")
    if not isinstance(source, dict) or not source.get("path"):
        errors.append("Missing required 'source.path'.")
    else:
        if check_files:
            src_path = resolve_asset_path(str(source["path"]), plan_dir, assets_dir)
            if not src_path.is_file():
                errors.append(f"Source file not found: {src_path}")
        ap = source.get("audio_polish")
        if isinstance(ap, dict) and ap.get("crossfade_ms") is not None:
            xf = float(ap["crossfade_ms"])
            if not (0.0 <= xf <= 60.0):
                errors.append(f"source.audio_polish.crossfade_ms={xf} must be within [0..60].")
        pt = source.get("pause_tightening") or plan.get("pause_tightening")
        if isinstance(pt, dict):
            tail_ms = float(pt.get("target_tail_ms", 150))
            lead_ms = float(pt.get("target_lead_ms", 70))
            max_int_ms = float(pt.get("max_internal_silence_ms", 300))
            if not (40.0 <= tail_ms <= 300.0):
                errors.append(f"pause_tightening.target_tail_ms={tail_ms} must be within [40..300].")
            if not (20.0 <= lead_ms <= 250.0):
                errors.append(f"pause_tightening.target_lead_ms={lead_ms} must be within [20..250].")
            if not (180.0 <= max_int_ms <= 2000.0):
                errors.append(f"pause_tightening.max_internal_silence_ms={max_int_ms} must be within [180..2000].")

    # 3. Pieces
    pieces = plan.get("pieces")
    if not isinstance(pieces, list) or len(pieces) == 0:
        errors.append("'pieces' must be a non-empty list of A-roll cuts.")
        return ValidationResult(ok=False, errors=errors, warnings=warnings)

    seen_piece_ids: set[str] = set()
    for i, p in enumerate(pieces):
        if not isinstance(p, dict):
            errors.append(f"pieces[{i}] must be an object.")
            continue
        pid = p.get("id") if p.get("id") is not None else f"p{i + 1}"
        if not is_valid_slug(pid):
            errors.append(
                f"pieces[{i}].id ({pid!r}) must match ^[a-zA-Z0-9][a-zA-Z0-9._-]*$ without '..' or path separators."
            )
        elif pid in seen_piece_ids:
            errors.append(f"Duplicate piece id '{pid}' in pieces[{i}].")
        else:
            seen_piece_ids.add(pid)
        if "start" not in p:
            errors.append(f"pieces[{i}] missing 'start'.")
            continue
        start = float(p["start"])
        if start < 0:
            errors.append(f"pieces[{i}].start ({start}) must be >= 0.")
        if "frames" in p and p["frames"] is not None:
            nframes = int(p["frames"])
            end = start + nframes / fps
        elif "end" in p and p["end"] is not None:
            end = float(p["end"])
            nframes = int(round((end - start) * fps))
        else:
            errors.append(f"pieces[{i}] must provide 'end' or 'frames'.")
            continue
        if end <= start or nframes <= 0:
            errors.append(f"pieces[{i}] invalid range start={start}, end={end} (frames={nframes}).")
        if source_duration_s is not None and end > source_duration_s + 0.1:
            errors.append(
                f"pieces[{i}].end ({end:.3f}s) exceeds source duration ({source_duration_s:.3f}s)."
            )
        crop = p.get("crop")
        if crop is not None:
            if not isinstance(crop, dict) or not all(k in crop for k in ("x", "y", "w", "h")):
                errors.append(f"pieces[{i}].crop must contain keys 'x', 'y', 'w', 'h'.")
            else:
                if not is_valid_crop_coord(crop["x"]):
                    errors.append(f"pieces[{i}].crop.x ({crop['x']!r}) contains disallowed characters.")
                if not is_valid_crop_coord(crop["y"]):
                    errors.append(f"pieces[{i}].crop.y ({crop['y']!r}) contains disallowed characters.")
                if isinstance(crop["w"], bool) or isinstance(crop["h"], bool):
                    errors.append(f"pieces[{i}].crop dimensions must be positive integers.")
                else:
                    try:
                        cw, ch = int(crop["w"]), int(crop["h"])
                    except (TypeError, ValueError):
                        errors.append(f"pieces[{i}].crop dimensions must be positive integers.")
                    else:
                        if cw <= 0 or ch <= 0:
                            errors.append(f"pieces[{i}].crop dimensions must be positive (got {cw}x{ch}).")

    qa_cfg_early = plan.get("qa") if isinstance(plan.get("qa"), dict) else {}
    min_end_hold_cfg = float(qa_cfg_early.get("min_end_hold_s", 0.5))
    pt_early = (source.get("pause_tightening") if isinstance(source, dict) else None) or plan.get("pause_tightening")
    last_tail_s = (
        float(pt_early.get("last_tail_ms", 160)) / 1000.0
        if isinstance(pt_early, dict) and pt_early.get("enabled")
        else 0.0
    )

    end_hold_s = float(plan.get("end_hold_s", 1.2))
    if end_hold_s < 0:
        errors.append(f"end_hold_s ({end_hold_s}) must be >= 0.")
    elif (end_hold_s + last_tail_s) < min_end_hold_cfg:
        warnings.append(
            f"end_hold_s={end_hold_s:.3f}s (+ last_tail={last_tail_s:.3f}s) is below "
            f"min_end_hold_s={min_end_hold_cfg:.3f}s."
        )

    if errors:
        return ValidationResult(ok=False, errors=errors, warnings=warnings)

    timeline = compute_timeline(plan)
    total_s = timeline["total_seconds"]

    # 4. B-roll declarations
    broll_ids: set[str] = set()
    for i, b in enumerate(plan.get("broll") or []):
        if not isinstance(b, dict) or not b.get("id") or not b.get("path"):
            errors.append(f"broll[{i}] must have 'id' and 'path'.")
            continue
        bid = b["id"]
        if not is_valid_slug(bid):
            errors.append(
                f"broll[{i}].id ({bid!r}) must match ^[a-zA-Z0-9][a-zA-Z0-9._-]*$ without '..' or path separators."
            )
            continue
        if bid in broll_ids:
            errors.append(f"Duplicate broll id '{bid}'.")
        broll_ids.add(bid)
        spd = float(b.get("speed", 0.7))
        if not (0.25 <= spd <= 2.5):
            errors.append(f"broll[{i}] ('{bid}') speed={spd} out of bounds [0.25..2.5].")
        elif not (0.6 <= spd <= 1.0):
            warnings.append(f"broll[{i}] ('{bid}') speed={spd} is outside typical 0.6..1.0 range.")
        for fk in ("focus_x", "focus_y"):
            if b.get(fk) is not None:
                fv = float(b[fk])
                if not (0.0 <= fv <= 1.0):
                    errors.append(f"broll[{i}] ('{bid}') {fk}={fv} must be within [0.0..1.0].")
        if b.get("start_s") is not None and float(b["start_s"]) < 0:
            errors.append(f"broll[{i}] ('{bid}') start_s must be >= 0.")
        if b.get("max_in_s") is not None and float(b["max_in_s"]) <= 0:
            errors.append(f"broll[{i}] ('{bid}') max_in_s must be > 0.")
        if check_files:
            bp = resolve_asset_path(str(b["path"]), plan_dir, assets_dir)
            if not bp.is_file():
                errors.append(f"B-roll '{bid}' file not found: {bp}")

    # 5. Shots
    shots = plan.get("shots")
    if not isinstance(shots, list) or len(shots) == 0:
        errors.append("'shots' must be a non-empty list.")
    else:
        prev_t0 = -1.0
        prev_t1 = 0.0
        for i, s in enumerate(shots):
            if not isinstance(s, dict):
                errors.append(f"shots[{i}] must be an object.")
                continue
            kind = s.get("kind")
            if kind not in VALID_SHOT_KINDS:
                errors.append(f"shots[{i}].kind='{kind}' invalid; valid: {sorted(VALID_SHOT_KINDS)}.")
            t0 = float(s.get("t0", -1))
            t1 = float(s.get("t1", -1))
            if t0 < 0 or t1 <= t0:
                errors.append(f"shots[{i}] invalid timing t0={t0}, t1={t1}.")
            if t0 < prev_t0 - 1e-4:
                errors.append(f"shots[{i}].t0 ({t0}) is out of order (prev t0={prev_t0}).")
            if i == 0 and t0 > 0.05:
                errors.append(f"shots[0].t0 ({t0}) must start at 0.0.")
            if i > 0 and t0 - prev_t1 > 0.05:
                errors.append(f"Uncovered shot gap between shots[{i-1}].t1={prev_t1} and shots[{i}].t0={t0}.")
            if t1 > total_s + 0.06:
                errors.append(f"shots[{i}].t1 ({t1}) exceeds spine total duration ({total_s}s).")
            prev_t0, prev_t1 = t0, t1

            if kind in BROLL_ONE_CLIP_KINDS:
                clip = s.get("clip")
                if not clip or str(clip) not in broll_ids:
                    errors.append(f"shots[{i}] ({kind}) references undeclared broll clip '{clip}'.")
            elif kind == "letterbox_3box":
                c1, c2 = s.get("clip"), s.get("clip2")
                if not c1 or str(c1) not in broll_ids:
                    errors.append(f"shots[{i}] (letterbox_3box) missing/undeclared middle clip '{c1}'.")
                if not c2 or str(c2) not in broll_ids:
                    errors.append(f"shots[{i}] (letterbox_3box) missing/undeclared bottom clip2 '{c2}'.")

        if shots and total_s - float(shots[-1].get("t1", 0)) > 0.1:
            warnings.append(
                f"Last shot ends at {shots[-1].get('t1')}s while total spine is {total_s}s."
            )

    letterbox_windows = [
        (float(s["t0"]), float(s["t1"]))
        for s in (shots or [])
        if isinstance(s, dict) and s.get("kind") == "letterbox_3box"
    ]

    # 6. Fact cards
    fact_cards = plan.get("fact_cards") or []
    prev_card_end = -1.0
    for i, c in enumerate(fact_cards):
        if not isinstance(c, dict):
            errors.append(f"fact_cards[{i}] must be an object.")
            continue
        t0, t1 = float(c.get("t0", -1)), float(c.get("t1", -1))
        if t0 < 0 or t1 <= t0:
            errors.append(f"fact_cards[{i}] invalid timing t0={t0}, t1={t1}.")
        if t1 > total_s + 0.06:
            errors.append(f"fact_cards[{i}].t1 ({t1}) exceeds total duration ({total_s}s).")
        if t0 < prev_card_end - 0.02:
            errors.append(f"fact_cards[{i}] (t0={t0}) overlaps previous fact card (t1={prev_card_end}).")
        prev_card_end = max(prev_card_end, t1)
        if not str(c.get("headline", "")).strip():
            errors.append(f"fact_cards[{i}] missing non-empty 'headline'.")

        top = int(c.get("top", 282))
        if overlay_mode == "clean_talking_head" and top < 1000:
            errors.append(
                f"fact_cards[{i}].top={top} is forbidden in overlay_mode='clean_talking_head' "
                "(no top-strip cards over the speaker's head)."
            )
            continue
        in_letterbox = any(t0 >= lt0 - 0.05 and t1 <= lt1 + 0.05 for lt0, lt1 in letterbox_windows)
        if SAFE_CARD_TOP_MIN <= top <= SAFE_CARD_TOP_MAX:
            pass
        elif in_letterbox and SAFE_LETTERBOX_CARD_TOP_MIN <= top <= SAFE_LETTERBOX_CARD_TOP_MAX:
            pass
        else:
            errors.append(
                f"fact_cards[{i}].top={top} is outside safe top strip [{SAFE_CARD_TOP_MIN}..{SAFE_CARD_TOP_MAX}]"
                + (
                    f" (or letterbox lower band [{SAFE_LETTERBOX_CARD_TOP_MIN}..{SAFE_LETTERBOX_CARD_TOP_MAX}])"
                    if in_letterbox
                    else ""
                )
                + "."
            )

    # 7. Captions
    captions = plan.get("captions") or []
    for i, cap in enumerate(captions):
        if not isinstance(cap, dict):
            errors.append(f"captions[{i}] must be an object.")
            continue
        t0, t1 = float(cap.get("t0", -1)), float(cap.get("t1", -1))
        if t0 < 0 or t1 <= t0:
            errors.append(f"captions[{i}] invalid timing t0={t0}, t1={t1}.")
        if t1 > total_s + 0.06:
            errors.append(f"captions[{i}].t1 ({t1}) exceeds total duration ({total_s}s).")
        if not str(cap.get("text", "")).strip():
            errors.append(f"captions[{i}] has empty text.")

    # 8. End CTA (top_card | lower_pill | end_card)
    end_cta = plan.get("end_cta")
    if isinstance(end_cta, dict) and end_cta.get("enabled", True):
        cta_mode = str(end_cta.get("mode", "top_card"))
        if cta_mode not in VALID_END_CTA_MODES:
            errors.append(
                f"end_cta.mode='{cta_mode}' invalid; valid: {sorted(VALID_END_CTA_MODES)}."
            )
        st = float(end_cta.get("start_s", -1))
        if st < 0 or st >= total_s:
            errors.append(f"end_cta.start_s ({st}) must be within [0, {total_s}).")
        if not str(end_cta.get("title", "")).strip():
            errors.append("end_cta.title must be non-empty when enabled.")

        if cta_mode == "top_card":
            cta_top = int(end_cta.get("top", 282))
            if overlay_mode == "clean_talking_head" and cta_top < 1000:
                errors.append(
                    f"end_cta.top={cta_top} is forbidden in overlay_mode='clean_talking_head' "
                    "(use end_cta.mode='lower_pill' or 'end_card' instead of a top-strip CTA over the head)."
                )
            elif not (SAFE_CARD_TOP_MIN <= cta_top <= SAFE_CARD_TOP_MAX):
                errors.append(f"end_cta.top={cta_top} outside safe strip [{SAFE_CARD_TOP_MIN}..{SAFE_CARD_TOP_MAX}].")
        elif cta_mode == "lower_pill":
            cta_top = int(end_cta.get("top", caption_y))
            if not (SAFE_LOWER_CTA_TOP_MIN <= cta_top <= SAFE_LOWER_CTA_TOP_MAX):
                errors.append(
                    f"end_cta.top={cta_top} outside lower CTA zone [{SAFE_LOWER_CTA_TOP_MIN}..{SAFE_LOWER_CTA_TOP_MAX}]."
                )
            for i, cap in enumerate(captions):
                if isinstance(cap, dict) and float(cap.get("t1", 0)) > st + 0.02:
                    errors.append(
                        f"end_cta (mode='lower_pill', start_s={st}) overlaps captions[{i}] (t1={cap.get('t1')})."
                    )
                    break
        elif cta_mode == "end_card":
            if total_s - st < 0.45:
                errors.append(
                    f"end_cta (mode='end_card') duration ({total_s - st:.2f}s) must be >= 0.45s to remain readable."
                )
            for i, cap in enumerate(captions):
                if isinstance(cap, dict) and float(cap.get("t1", 0)) > st + 0.02:
                    errors.append(
                        f"end_cta (mode='end_card', start_s={st}) overlaps captions[{i}] (t1={cap.get('t1')})."
                    )
                    break
            if end_cta.get("logo_path") and check_files:
                lp = resolve_asset_path(str(end_cta["logo_path"]), plan_dir, assets_dir)
                if not lp.is_file():
                    errors.append(f"end_cta.logo_path file not found: {lp}")

    # 8a. Brand logo (optional small top-corner mark, never over face/forehead)
    brand_logo = plan.get("brand_logo")
    if isinstance(brand_logo, dict) and brand_logo.get("enabled", False):
        if not brand_logo.get("path"):
            errors.append("brand_logo.enabled is true but 'path' is missing.")
        elif check_files:
            logo_p = resolve_asset_path(str(brand_logo["path"]), plan_dir, assets_dir)
            if not logo_p.is_file():
                errors.append(f"brand_logo.path file not found: {logo_p}")
        pos = str(brand_logo.get("position", "top_left"))
        if pos not in VALID_LOGO_POSITIONS:
            errors.append(f"brand_logo.position='{pos}' invalid; valid: {sorted(VALID_LOGO_POSITIONS)}.")
        lw = int(brand_logo.get("width", 220))
        if not (SAFE_LOGO_WIDTH_MIN <= lw <= SAFE_LOGO_WIDTH_MAX):
            errors.append(
                f"brand_logo.width={lw} outside safe corner bounds [{SAFE_LOGO_WIDTH_MIN}..{SAFE_LOGO_WIDTH_MAX}]."
            )
        ltop = int(brand_logo.get("top", 120))
        if not (SAFE_LOGO_TOP_MIN <= ltop <= SAFE_LOGO_TOP_MAX):
            errors.append(
                f"brand_logo.top={ltop} outside safe corner strip [{SAFE_LOGO_TOP_MIN}..{SAFE_LOGO_TOP_MAX}]."
            )
        lmx = int(brand_logo.get("margin_x", 44))
        if not (20 <= lmx <= 160):
            errors.append(f"brand_logo.margin_x={lmx} must be within [20..160].")
        lop = float(brand_logo.get("opacity", 0.96))
        if not (0.2 <= lop <= 1.0):
            errors.append(f"brand_logo.opacity={lop} must be within [0.2..1.0].")

    # 8a2. Memory points (persistent building bullet list that stays on screen until end card)
    memory_points = plan.get("memory_points")
    mp_items_valid: list[dict[str, Any]] = []
    if isinstance(memory_points, dict) and memory_points.get("enabled", False):
        mp_layout = str(memory_points.get("layout", "top_band"))
        if mp_layout not in VALID_MEMORY_POINT_LAYOUTS:
            errors.append(
                f"memory_points.layout='{mp_layout}' invalid; valid: {sorted(VALID_MEMORY_POINT_LAYOUTS)}."
            )
        raw_items = memory_points.get("items")
        if not isinstance(raw_items, list) or not (1 <= len(raw_items) <= 5):
            errors.append("memory_points.items must be a list of 1 to 5 bullet points.")
        else:
            prev_t = -1.0
            end_card_st = (
                float(end_cta["start_s"])
                if isinstance(end_cta, dict) and end_cta.get("enabled", True) and str(end_cta.get("mode", "top_card")) == "end_card"
                else None
            )
            for i, it in enumerate(raw_items):
                if not isinstance(it, dict):
                    errors.append(f"memory_points.items[{i}] must be an object.")
                    continue
                t0 = float(it.get("t0", -1))
                txt = str(it.get("text", "")).strip()
                if t0 < 0 or t0 >= total_s:
                    errors.append(f"memory_points.items[{i}].t0 ({t0}) must be within [0, {total_s}).")
                if t0 < prev_t - 1e-4:
                    errors.append(f"memory_points.items[{i}].t0 ({t0}) is out of order (prev={prev_t}).")
                if end_card_st is not None and t0 >= end_card_st - 0.05:
                    errors.append(
                        f"memory_points.items[{i}].t0 ({t0}) must appear before end_cta end_card start_s ({end_card_st})."
                    )
                if not txt:
                    errors.append(f"memory_points.items[{i}].text must be non-empty.")
                prev_t = t0
                mp_items_valid.append(it)
        if mp_layout == "top_band":
            bh = int(memory_points.get("band_height", 468))
            if not (320 <= bh <= 700):
                errors.append(f"memory_points.band_height={bh} must be within [320..700].")
            vsy = int(memory_points.get("video_shift_y", 280))
            if not (0 <= vsy <= 520):
                errors.append(f"memory_points.video_shift_y={vsy} must be within [0..520].")
            mtop = int(memory_points.get("top", 90))
            if not (60 <= mtop <= 220):
                errors.append(f"memory_points.top={mtop} must be within [60..220].")
        elif mp_layout == "side_stack":
            side = str(memory_points.get("side", "left"))
            if side not in ("left", "right"):
                errors.append(f"memory_points.side='{side}' invalid; expected 'left' or 'right'.")
            sw = int(memory_points.get("width", 360))
            if not (220 <= sw <= 500):
                errors.append(f"memory_points.width={sw} must be within [220..500].")
        elif mp_layout == "overlay_plain":
            mtop = int(memory_points.get("top", 166))
            if not (110 <= mtop <= 420):
                errors.append(f"memory_points.top={mtop} must be within [110..420] for overlay_plain.")
            bstyle = str(memory_points.get("bullet_style", "number"))
            if bstyle not in ("number", "dot"):
                errors.append(f"memory_points.bullet_style='{bstyle}' invalid; expected 'number' or 'dot'.")
            if memory_points.get("line_height") is not None:
                lh = int(memory_points["line_height"])
                if not (24 <= lh <= 56):
                    errors.append(f"memory_points.line_height={lh} must be within [24..56].")
        mfs = int(memory_points.get("font_size", 35 if mp_layout == "top_band" else 28))
        if not (20 <= mfs <= 48):
            errors.append(f"memory_points.font_size={mfs} must be within [20..48].")
        mop = float(memory_points.get("muted_opacity", 0.58))
        if not (0.25 <= mop <= 0.95):
            errors.append(f"memory_points.muted_opacity={mop} must be within [0.25..0.95].")

    # 8b. QA thresholds
    qa_cfg = plan.get("qa") or {}
    if isinstance(qa_cfg, dict):
        min_gap = int(qa_cfg.get("min_cut_gap_ms", 150))
        if qa_cfg.get("max_cut_gap_ms") is not None:
            max_gap = int(qa_cfg["max_cut_gap_ms"])
            if max_gap < min_gap or max_gap > 2000:
                errors.append(f"qa.max_cut_gap_ms={max_gap} must be within [{min_gap}..2000].")
        if qa_cfg.get("max_silence_ms") is not None:
            max_sil = int(qa_cfg["max_silence_ms"])
            if max_sil < min_gap or max_sil > 2000:
                errors.append(f"qa.max_silence_ms={max_sil} must be within [{min_gap}..2000].")
        if qa_cfg.get("max_end_hold_s") is not None:
            max_eh = float(qa_cfg["max_end_hold_s"])
            if max_eh < min_end_hold_cfg or max_eh > 10.0:
                errors.append(
                    f"qa.max_end_hold_s={max_eh} must be within [{min_end_hold_cfg}..10.0]."
                )
        sa_cfg = qa_cfg.get("safe_area")
        if isinstance(sa_cfg, dict) and sa_cfg.get("enabled", False):
            sa_top = int(sa_cfg.get("top_px", 220))
            sa_bot = int(sa_cfg.get("bottom_px", 380))
            sa_right = int(sa_cfg.get("right_px", 130))
            sa_left = int(sa_cfg.get("left_px", 40))
            if not (0 <= sa_top < height and 0 <= sa_bot < height and sa_top + sa_bot < height):
                errors.append(f"qa.safe_area vertical margins invalid: top={sa_top}, bottom={sa_bot}.")
            if not (0 <= sa_left < width and 0 <= sa_right < width and sa_left + sa_right < width):
                errors.append(f"qa.safe_area horizontal margins invalid: left={sa_left}, right={sa_right}.")
            if caption_y < sa_top or caption_y > height - sa_bot - 40:
                errors.append(
                    f"caption_y={caption_y} violates qa.safe_area vertical zone [{sa_top}..{height - sa_bot - 40}]."
                )
            if isinstance(brand_logo, dict) and brand_logo.get("enabled", False):
                if int(brand_logo.get("top", 120)) < sa_top:
                    errors.append(
                        f"brand_logo.top={brand_logo.get('top', 120)} violates qa.safe_area.top_px={sa_top}."
                    )
            if isinstance(memory_points, dict) and memory_points.get("enabled", False):
                mp_lay = str(memory_points.get("layout", "top_band"))
                if mp_lay in ("overlay_plain", "side_stack"):
                    mp_top_val = int(memory_points.get("top", 220))
                    if mp_top_val < sa_top:
                        errors.append(
                            f"memory_points.top={mp_top_val} violates qa.safe_area.top_px={sa_top}."
                        )
            fc_cfg = sa_cfg.get("face_clearance")
            if isinstance(fc_cfg, dict) and fc_cfg.get("enabled", True):
                for fk in ("eyebrow_y_min_px", "mouth_y_min_px", "mouth_y_max_px"):
                    if fc_cfg.get(fk) is not None:
                        fv = int(fc_cfg[fk])
                        if not (0 < fv < height):
                            errors.append(f"qa.safe_area.face_clearance.{fk}={fv} must be within (0..{height}).")
                if (
                    fc_cfg.get("mouth_y_min_px") is not None
                    and fc_cfg.get("mouth_y_max_px") is not None
                    and int(fc_cfg["mouth_y_max_px"]) <= int(fc_cfg["mouth_y_min_px"])
                ):
                    errors.append("qa.safe_area.face_clearance.mouth_y_max_px must be > mouth_y_min_px.")

    # 9. Privacy blur
    pblur = plan.get("privacy_blur")
    if isinstance(pblur, dict) and pblur.get("enabled"):
        regions = pblur.get("regions")
        if not isinstance(regions, list) or len(regions) == 0:
            errors.append("privacy_blur.enabled is true but 'regions' is empty.")
        else:
            for i, r in enumerate(regions):
                try:
                    x0, y0, x1, y1 = int(r["x0"]), int(r["y0"]), int(r["x1"]), int(r["y1"])
                except (KeyError, TypeError, ValueError):
                    errors.append(f"privacy_blur.regions[{i}] must have integer x0, y0, x1, y1.")
                    continue
                if not (0 <= x0 < x1 <= width and 0 <= y0 < y1 <= height):
                    errors.append(
                        f"privacy_blur.regions[{i}] ({x0},{y0})-({x1},{y1}) out of canvas {width}x{height}."
                    )

    # 10. Banned words scan across ALL editorial text before rendering
    banned = get_banned_terms(plan)
    texts_to_check: list[tuple[str, str]] = [("title", str(plan.get("title", "")))]
    for i, c in enumerate(fact_cards):
        if isinstance(c, dict):
            texts_to_check.append((f"fact_cards[{i}].kicker", str(c.get("kicker", ""))))
            texts_to_check.append((f"fact_cards[{i}].headline", str(c.get("headline", ""))))
            texts_to_check.append((f"fact_cards[{i}].sub", str(c.get("sub", ""))))
    for i, cap in enumerate(captions):
        if isinstance(cap, dict):
            texts_to_check.append((f"captions[{i}].text", str(cap.get("text", ""))))
    if isinstance(end_cta, dict) and end_cta.get("enabled", True):
        for k in ("badge", "title", "sub", "url", "phone", "handle"):
            texts_to_check.append((f"end_cta.{k}", str(end_cta.get(k, ""))))
    for i, it in enumerate(mp_items_valid):
        texts_to_check.append((f"memory_points.items[{i}].text", str(it.get("text", ""))))

    errors.extend(find_banned_hits(texts_to_check, banned))

    return ValidationResult(
        ok=len(errors) == 0,
        errors=errors,
        warnings=warnings,
        summary={
            "name": name,
            "fps": fps,
            "canvas": f"{width}x{height}",
            "pieces": len(pieces),
            "cut_times_s": timeline["cut_times_s"],
            "total_frames": timeline["total_frames"],
            "total_seconds": total_s,
            "broll_count": len(broll_ids),
            "shot_count": len(shots or []),
            "fact_card_count": len(fact_cards),
            "caption_count": len(captions),
            "overlay_mode": overlay_mode,
            "brand_logo_enabled": bool(isinstance(brand_logo, dict) and brand_logo.get("enabled")),
            "memory_points_enabled": bool(isinstance(memory_points, dict) and memory_points.get("enabled")),
            "memory_points_layout": (
                str(memory_points.get("layout", "top_band"))
                if isinstance(memory_points, dict) and memory_points.get("enabled")
                else None
            ),
            "memory_points_count": len(mp_items_valid),
            "end_cta_mode": (
                str(end_cta.get("mode", "top_card"))
                if isinstance(end_cta, dict) and end_cta.get("enabled", True)
                else None
            ),
            "pause_tightening_enabled": bool(
                isinstance(source, dict)
                and isinstance(source.get("pause_tightening") or plan.get("pause_tightening"), dict)
                and (source.get("pause_tightening") or plan.get("pause_tightening")).get("enabled")
            ),
            "privacy_blur_enabled": bool(isinstance(pblur, dict) and pblur.get("enabled")),
            "banned_terms": banned,
        },
    )


def load_plan(plan_path: Path) -> dict[str, Any]:
    return json.loads(plan_path.read_text(encoding="utf-8"))
