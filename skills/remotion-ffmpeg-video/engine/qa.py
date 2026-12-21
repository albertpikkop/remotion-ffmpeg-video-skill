"""Automated post-render QA on rendered MP4 + 6-frame preview PNG + optional chmod 444 freeze."""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import struct
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from audio_cuts import detect_speech_mask, find_silences_between_speech
from schema import get_banned_terms

ENGINE_DIR = Path(__file__).resolve().parent
FONT_BOLD = ENGINE_DIR / "template" / "public" / "fonts" / "Inter-Bold.ttf"
FONT_BLACK = ENGINE_DIR / "template" / "public" / "fonts" / "Inter-Black.ttf"


def _run(cmd: list[str]) -> tuple[str, str]:
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"CMD FAILED: {' '.join(cmd[:10])}\n{res.stderr[-2000:]}")
    return res.stdout, res.stderr


def check_faststart_moov_first(mp4_path: Path) -> bool:
    """Parse top-level ISO BMFF / MP4 boxes and verify 'moov' appears before 'mdat'."""
    moov_pos: int | None = None
    mdat_pos: int | None = None
    size = mp4_path.stat().st_size
    with mp4_path.open("rb") as fh:
        pos = 0
        while pos + 8 <= size:
            fh.seek(pos)
            header = fh.read(8)
            if len(header) < 8:
                break
            box_size, box_type = struct.unpack(">I4s", header)
            if box_size == 1:
                ext = fh.read(8)
                if len(ext) < 8:
                    break
                box_size = struct.unpack(">Q", ext)[0]
            elif box_size == 0:
                box_size = size - pos
            if box_size < 8:
                break
            if box_type == b"moov" and moov_pos is None:
                moov_pos = pos
            elif box_type == b"mdat" and mdat_pos is None:
                mdat_pos = pos
            if moov_pos is not None and mdat_pos is not None:
                break
            pos += box_size
    return moov_pos is not None and (mdat_pos is None or moov_pos < mdat_pos)


def evaluate_cut_gaps(
    cut_times_s: list[float],
    words: list[dict[str, Any]],
    rms_db: np.ndarray,
    floor_db: float,
    dur_s: float,
    min_cut_gap_ms: int = 150,
    min_end_hold_s: float = 0.5,
    max_cut_gap_ms: int | None = 350,
    max_silence_ms: int | None = 350,
    min_acoustic_pre_ms: int = 40,
    min_acoustic_post_ms: int = 20,
    max_end_hold_s: float | None = None,
    min_acoustic_end_tail_s: float = 0.15,
    end_card_start_s: float | None = None,
) -> dict[str, Any]:
    """Pure, unit-testable cut-gap + dead-air ceiling + global silence + end-hold evaluator."""
    speech_mask, core_db, edge_db = detect_speech_mask(rms_db, floor_db, frame_ms=10)

    def wmax(a: float, b: float) -> float:
        if len(rms_db) == 0:
            return floor_db
        i0 = max(0, int(a * 100))
        i1 = max(i0 + 1, min(len(rms_db), int(b * 100)))
        return float(np.max(rms_db[i0:i1]))

    def acoustic_last_speech(before_t: float) -> float:
        if len(speech_mask) == 0:
            return 0.0
        idx = min(len(speech_mask) - 1, max(0, int(round(before_t * 100)) - 1))
        while idx >= 0 and not speech_mask[idx]:
            idx -= 1
        if idx < 0:
            return 0.0
        return min(before_t, (idx + 1) / 100.0)

    def acoustic_next_speech(after_t: float) -> float:
        if len(speech_mask) == 0:
            return after_t
        idx = min(len(speech_mask), max(0, int(round(after_t * 100))))
        while idx < len(speech_mask) and not speech_mask[idx]:
            idx += 1
        return min(dur_s, idx / 100.0)

    cuts_rep: list[dict[str, Any]] = []
    for i, c in enumerate(cut_times_s, 1):
        # Words strictly ending at/before the cut vs words ending after the cut
        before = [w for w in words if float(w["e"]) <= c + 1e-4]
        after = [w for w in words if float(w["e"]) > c + 1e-4]
        lw = before[-1] if before else None
        nw = after[0] if after else None

        ac_end = acoustic_last_speech(c)
        ac_pre_gap_ms = max(0, int(round((c - ac_end) * 1000)))
        ac_next = acoustic_next_speech(c)
        ac_post_gap_ms = max(0, int(round((ac_next - c) * 1000)))
        ac_total_gap_ms = ac_pre_gap_ms + ac_post_gap_ms

        tail_db = float(round(wmax(c - 0.06, c) - floor_db, 1))
        head_db = float(round(wmax(c, c + 0.03) - floor_db, 1))

        gap_ms = int(round((c - float(lw["e"])) * 1000)) if lw else None
        post_ms = int(round((max(c, float(nw["s"])) - c) * 1000)) if nw else None

        clipped_out = (gap_ms is None or gap_ms < min_cut_gap_ms) or (ac_pre_gap_ms < min_acoustic_pre_ms)
        clipped_in = (ac_post_gap_ms < min_acoustic_post_ms) and (head_db > 15.0)
        clipped = bool(clipped_out or clipped_in)
        dead_air_excess = bool(max_cut_gap_ms is not None and ac_total_gap_ms > max_cut_gap_ms)
        passed = bool((not clipped) and (not dead_air_excess))

        cuts_rep.append({
            "cut": i,
            "cut_time_s": float(c),
            "last_word": lw["w"] if lw else "",
            "last_word_end_s": float(lw["e"]) if lw else None,
            "whisper_gap_ms": gap_ms,
            "acoustic_end_s": round(ac_end, 3),
            "acoustic_gap_ms": ac_pre_gap_ms,
            "acoustic_pre_gap_ms": ac_pre_gap_ms,
            "acoustic_next_start_s": round(ac_next, 3),
            "acoustic_post_gap_ms": ac_post_gap_ms,
            "acoustic_total_gap_ms": ac_total_gap_ms,
            "next_word": nw["w"] if nw else "",
            "next_word_start_s": float(nw["s"]) if nw else None,
            "post_cut_gap_ms": post_ms,
            "tail_above_floor_db": tail_db,
            "head_above_floor_db": head_db,
            "clipped": clipped,
            "dead_air_excess": dead_air_excess,
            "pass": passed,
        })

    # Global silence scan anywhere between first and last speech (catches intra-piece gaps too)
    all_silences = find_silences_between_speech(
        rms_db=rms_db,
        floor_db=floor_db,
        frame_ms=10,
        min_silence_ms=100,
        speech_mask=speech_mask,
    )
    longest_sil = max(all_silences, key=lambda s: s["duration_ms"]) if all_silences else None
    longest_silence_ms = int(longest_sil["duration_ms"]) if longest_sil else 0
    longest_silence_window_s = (
        [longest_sil["start_s"], longest_sil["end_s"]] if longest_sil else None
    )
    silences_over_max = [
        s for s in all_silences if max_silence_ms is not None and s["duration_ms"] > max_silence_ms
    ]
    all_silences_pass = len(silences_over_max) == 0

    last_w = words[-1] if words else {"w": "", "e": 0.0}
    end_ac = acoustic_last_speech(dur_s)
    end_tail_whisper_s = float(round(dur_s - float(last_w["e"]), 3))
    end_tail_acoustic_s = float(round(dur_s - end_ac, 3))
    face_tail_acoustic_s = (
        float(round(max(0.0, end_card_start_s - end_ac), 3))
        if end_card_start_s is not None
        else end_tail_acoustic_s
    )
    end_card_duration_s = (
        float(round(max(0.0, dur_s - end_card_start_s), 3))
        if end_card_start_s is not None
        else 0.0
    )
    end_hold_floor_ok = (end_tail_whisper_s >= min_end_hold_s) and (face_tail_acoustic_s >= min_acoustic_end_tail_s)
    end_hold_ceil_ok = max_end_hold_s is None or (face_tail_acoustic_s <= max_end_hold_s)
    end_hold_pass = bool(end_hold_floor_ok and end_hold_ceil_ok)

    return {
        "cuts": cuts_rep,
        "all_cuts_no_clip": all(not c["clipped"] for c in cuts_rep),
        "all_cuts_no_dead_air": all(not c["dead_air_excess"] for c in cuts_rep),
        "all_cuts_pass": all(c["pass"] for c in cuts_rep),
        "longest_silence_ms": longest_silence_ms,
        "longest_silence_window_s": longest_silence_window_s,
        "silences_over_max": silences_over_max,
        "all_silences_pass": all_silences_pass,
        "speech_core_thresh_dbfs": core_db,
        "speech_edge_thresh_dbfs": edge_db,
        "final_word": last_w["w"],
        "final_word_end_s": float(last_w["e"]),
        "end_tail_whisper_s": end_tail_whisper_s,
        "end_tail_acoustic_s": end_tail_acoustic_s,
        "face_tail_acoustic_s": face_tail_acoustic_s,
        "end_card_start_s": end_card_start_s,
        "end_card_duration_s": end_card_duration_s,
        "end_hold_pass": end_hold_pass,
    }


def filter_hallucinated_silence_words(
    words: list[dict[str, Any]],
    rms_db: np.ndarray,
    floor_db: float,
    frame_ms: int = 10,
) -> list[dict[str, Any]]:
    """Drop Whisper silence hallucinations whose timestamp span contains no real acoustic speech."""
    if not words or len(rms_db) == 0:
        return list(words)
    speech_mask, _, _ = detect_speech_mask(rms_db, floor_db, frame_ms=frame_ms)
    sec_per_step = frame_ms / 1000.0
    n = len(speech_mask)
    kept: list[dict[str, Any]] = []
    for w in words:
        s = float(w["s"])
        e = float(w["e"])
        i0 = max(0, min(n - 1, int(math.floor(s / sec_per_step))))
        i1 = max(i0 + 1, min(n, int(math.ceil(e / sec_per_step))))
        span = speech_mask[i0:i1]
        if len(span) == 0:
            continue
        speech_frac = float(np.mean(span))
        # Real words have active speech over a meaningful share of their span;
        # trailing hallucinations stretched across silent room tone have near-zero speech.
        if speech_frac >= 0.20 or (e - s <= 0.15 and bool(np.any(span))):
            kept.append(w)
    return kept


def check_banned_terms_text(full_text: str, banned_terms: list[str]) -> dict[str, int]:
    """Count case-insensitive occurrences of each banned term in transcript text."""
    return {
        term: len(re.findall(re.escape(term), full_text, flags=re.IGNORECASE))
        for term in banned_terms
    }


def _default_preview_picks(plan: dict[str, Any], dur_s: float) -> list[tuple[float, str]]:
    """Choose 6 representative timestamps from shots + End CTA if qa.preview_picks is omitted."""
    shots = plan.get("shots") or []
    picks: list[tuple[float, str]] = []
    if shots:
        picks.append((min(0.5, dur_s * 0.05), "Opening Hook"))
        kind_labels = {
            "pip_speaker_over_broll": "B-roll + Speaker PiP",
            "pip_broll_over_speaker": "Speaker + B-roll PiP",
            "letterbox_3box": "3-Box Running Letterbox",
            "raw_vs_edited_wipe": "Raw | Edited Wipe",
            "broll_full": "Full-Screen B-roll",
        }
        for s in shots:
            k = s.get("kind")
            if k in kind_labels and len(picks) < 5:
                mid = round((float(s["t0"]) + float(s["t1"])) / 2.0, 2)
                if all(abs(mid - p[0]) > 1.0 for p in picks):
                    picks.append((min(mid, dur_s - 0.2), kind_labels[k]))
    while len(picks) < 5:
        frac = (len(picks) + 1) / 6.0
        ts = round(max(0.2, min(dur_s - 0.5, dur_s * frac)), 1)
        picks.append((ts, f"Mid Frame {len(picks)}"))
    picks = picks[:5]
    picks.append((round(max(0.2, dur_s - 0.9), 1), "End CTA"))
    picks.sort(key=lambda x: x[0])
    return picks


def evaluate_safe_area(
    plan: dict[str, Any],
    width: int = 1080,
    height: int = 1920,
    font_path: Path | None = None,
) -> dict[str, Any]:
    """Verify every on-screen caption and active overlay stays inside platform safe-area margins."""
    qa_cfg = plan.get("qa") or {}
    sa_cfg = qa_cfg.get("safe_area") if isinstance(qa_cfg, dict) else None
    enabled = bool(isinstance(sa_cfg, dict) and sa_cfg.get("enabled", False))
    top_px = int((sa_cfg or {}).get("top_px", 220))
    bottom_px = int((sa_cfg or {}).get("bottom_px", 380))
    right_px = int((sa_cfg or {}).get("right_px", 130))
    left_px = int((sa_cfg or {}).get("left_px", 40))

    max_y = height - bottom_px
    max_x = width - right_px
    violations: list[str] = []

    caption_y = int(plan.get("caption_y", 1255))
    cap_scale = float(plan.get("caption_scale", 1.0))
    cap_style = str(plan.get("caption_style", "pill"))
    em_scale = float(plan.get("caption_emphasis_scale", 1.0))
    right_margin = (right_px + 8) if enabled else 40
    container_x0 = left_px
    container_w = max(100, width - container_x0 - right_margin)

    fp = font_path or FONT_BLACK
    font_cache: dict[int, Any] = {}

    def _measure_run(text: str, px: int) -> tuple[int, int]:
        if px not in font_cache:
            font_cache[px] = ImageFont.truetype(str(fp), max(12, px))
        bbox = font_cache[px].getbbox(text or " ")
        return max(0, int(bbox[2] - bbox[0])), max(px, int(bbox[3] - bbox[1]))

    def _split_marked(text: str, highlights: list[str] | None) -> list[tuple[str, bool]]:
        if "==" in text:
            runs: list[tuple[str, bool]] = []
            for part in re.split(r"(==.+?==)", text):
                if not part:
                    continue
                if part.startswith("==") and part.endswith("==") and len(part) > 4:
                    runs.append((part[2:-2], True))
                else:
                    runs.append((part, False))
            return runs
        his = [h for h in (highlights or []) if h]
        if not his:
            return [(text, False)]
        runs = []
        rest = text
        while rest:
            best = -1
            bw = ""
            for h in his:
                idx = rest.lower().find(h.lower())
                if idx >= 0 and (best < 0 or idx < best):
                    best = idx
                    bw = rest[idx : idx + len(h)]
            if best < 0:
                runs.append((rest, False))
                break
            if best > 0:
                runs.append((rest[:best], False))
            runs.append((bw, True))
            rest = rest[best + len(bw) :]
        return runs

    max_cap_x1 = 0
    max_cap_y1 = 0
    min_cap_y0 = height
    min_cap_x0 = width
    checked_captions = 0

    for i, cap in enumerate(plan.get("captions") or []):
        if not isinstance(cap, dict):
            continue
        raw_txt = str(cap.get("text", ""))
        clean_txt = raw_txt.replace("==", "")
        ln = len(clean_txt)
        base_size = 46 if ln > 29 else (52 if ln > 25 else (58 if ln > 21 else 66))
        size = int(round(base_size * cap_scale))
        em_size = int(round(size * em_scale))

        runs = _split_marked(raw_txt, cap.get("highlights"))
        total_w = 0
        max_h = size
        for seg_txt, is_hi in runs:
            rw, rh = _measure_run(seg_txt, em_size if is_hi else size)
            total_w += rw
            max_h = max(max_h, rh)

        pad_x = int(round(28 * cap_scale)) if cap_style == "pill" else 8
        pad_y = int(round(14 * cap_scale)) if cap_style == "pill" else 6
        box_w = total_w + pad_x * 2
        box_h = int(round(max_h * 1.16)) + pad_y * 2

        cx = container_x0 + container_w / 2.0
        x0 = int(round(cx - box_w / 2.0))
        x1 = int(round(cx + box_w / 2.0))
        y0 = caption_y
        y1 = caption_y + box_h

        checked_captions += 1
        min_cap_x0 = min(min_cap_x0, x0)
        max_cap_x1 = max(max_cap_x1, x1)
        min_cap_y0 = min(min_cap_y0, y0)
        max_cap_y1 = max(max_cap_y1, y1)

        if enabled:
            if y0 < top_px:
                violations.append(f"captions[{i}] ({clean_txt!r}) top y0={y0} < top_px={top_px}")
            if y1 > max_y:
                violations.append(f"captions[{i}] ({clean_txt!r}) bottom y1={y1} > {max_y} (bottom {bottom_px}px)")
            if x0 < left_px:
                violations.append(f"captions[{i}] ({clean_txt!r}) left x0={x0} < left_px={left_px}")
            if x1 > max_x:
                violations.append(f"captions[{i}] ({clean_txt!r}) right x1={x1} > {max_x} (right {right_px}px)")

    if enabled:
        logo = plan.get("brand_logo")
        if isinstance(logo, dict) and logo.get("enabled", False):
            ltop = int(logo.get("top", 120))
            if ltop < top_px:
                violations.append(f"brand_logo top={ltop} < top_px={top_px}")
        for i, card in enumerate(plan.get("fact_cards") or []):
            if isinstance(card, dict):
                ctop = int(card.get("top", 282))
                if ctop < top_px:
                    violations.append(f"fact_cards[{i}] top={ctop} < top_px={top_px}")

    # Memory points bounds + optional eyes-and-mouth face clearance check
    mp = plan.get("memory_points")
    mp_bounds: dict[str, Any] | None = None
    if isinstance(mp, dict) and mp.get("enabled", False):
        mp_layout = str(mp.get("layout", "top_band"))
        mp_items = [it for it in (mp.get("items") or []) if isinstance(it, dict)]
        mp_fs = int(mp.get("font_size", 35 if mp_layout == "top_band" else 28))
        mp_lh = int(mp.get("line_height", max(mp_fs + 4, int(round(mp_fs * 1.28)))))
        mp_top = int(mp.get("top", 90 if mp_layout == "top_band" else (166 if mp_layout == "overlay_plain" else 220)))
        mp_mx = int(mp.get("margin_x", 44))
        b_style = str(mp.get("bullet_style", "number"))
        mp_x0 = mp_mx
        mp_x1 = mp_mx
        per_item_y1: list[int] = []
        for idx, it in enumerate(mp_items):
            pref = "• " if b_style == "dot" else f"{idx + 1}. "
            rw, _ = _measure_run(pref + str(it.get("text", "")), mp_fs)
            mp_x1 = max(mp_x1, mp_x0 + rw)
            per_item_y1.append(mp_top + (idx + 1) * mp_lh)
        mp_y0 = mp_top
        mp_y1 = mp_top + len(mp_items) * mp_lh if mp_layout == "overlay_plain" else (
            int(mp.get("band_height", 468)) if mp_layout == "top_band" else mp_top + len(mp_items) * (mp_lh + 22)
        )
        mp_bounds = {
            "layout": mp_layout,
            "x0": mp_x0,
            "y0": mp_y0,
            "x1": mp_x1,
            "y1": mp_y1,
            "count": len(mp_items),
            "per_item_y1": per_item_y1,
        }
        if enabled and mp_layout in ("overlay_plain", "side_stack"):
            if mp_y0 < top_px:
                violations.append(f"memory_points top y0={mp_y0} < top_px={top_px}")
            if mp_y1 > max_y:
                violations.append(f"memory_points bottom y1={mp_y1} > {max_y} (bottom {bottom_px}px)")
            if mp_x0 < left_px:
                violations.append(f"memory_points left x0={mp_x0} < left_px={left_px}")
            if mp_x1 > max_x:
                violations.append(f"memory_points right x1={mp_x1} > {max_x} (right {right_px}px)")

    fc_cfg = (sa_cfg or {}).get("face_clearance") if isinstance(sa_cfg, dict) else None
    fc_enabled = bool(isinstance(fc_cfg, dict) and fc_cfg.get("enabled", True))
    fc_violations: list[str] = []
    eyebrow_gap_px: int | None = None
    mouth_gap_px: int | None = None
    if fc_enabled:
        eb_y = fc_cfg.get("eyebrow_y_min_px")
        min_eb_gap = int(fc_cfg.get("min_eyebrow_gap_px", 12))
        mouth_y0 = fc_cfg.get("mouth_y_min_px")
        mouth_y1 = fc_cfg.get("mouth_y_max_px")
        min_m_gap = int(fc_cfg.get("min_mouth_gap_px", 40))

        if mp_bounds is not None and mp_bounds["layout"] in ("overlay_plain", "side_stack"):
            if eb_y is not None:
                eyebrow_gap_px = int(eb_y) - int(mp_bounds["y1"])
                if eyebrow_gap_px < min_eb_gap:
                    fc_violations.append(
                        f"memory_points bottom y1={mp_bounds['y1']} leaves only {eyebrow_gap_px}px above "
                        f"eyebrow_y_min_px={int(eb_y)} (min required: {min_eb_gap}px)"
                    )
            if mouth_y0 is not None and mouth_y1 is not None:
                if not (int(mp_bounds["y1"]) <= int(mouth_y0) or int(mp_bounds["y0"]) >= int(mouth_y1)):
                    fc_violations.append(
                        f"memory_points vertical span [{mp_bounds['y0']}..{mp_bounds['y1']}] overlaps "
                        f"mouth zone [{int(mouth_y0)}..{int(mouth_y1)}]"
                    )
        if checked_captions and mouth_y1 is not None:
            mouth_gap_px = int(min_cap_y0) - int(mouth_y1)
            if mouth_gap_px < min_m_gap:
                fc_violations.append(
                    f"captions top y0={min_cap_y0} leaves only {mouth_gap_px}px below "
                    f"mouth_y_max_px={int(mouth_y1)} (min required: {min_m_gap}px)"
                )
        violations.extend(fc_violations)

    return {
        "enabled": enabled,
        "margins": {"top_px": top_px, "bottom_px": bottom_px, "right_px": right_px, "left_px": left_px},
        "safe_box": {"x0": left_px, "y0": top_px, "x1": max_x, "y1": max_y},
        "checked_captions": checked_captions,
        "caption_bounds": {
            "min_x0": min_cap_x0 if checked_captions else None,
            "max_x1": max_cap_x1 if checked_captions else None,
            "min_y0": min_cap_y0 if checked_captions else None,
            "max_y1": max_cap_y1 if checked_captions else None,
        },
        "memory_points_bounds": mp_bounds,
        "face_clearance": {
            "enabled": fc_enabled,
            "eyebrow_y_min_px": int(fc_cfg["eyebrow_y_min_px"]) if (fc_enabled and fc_cfg.get("eyebrow_y_min_px") is not None) else None,
            "eyebrow_gap_px": eyebrow_gap_px,
            "mouth_y_min_px": int(fc_cfg["mouth_y_min_px"]) if (fc_enabled and fc_cfg.get("mouth_y_min_px") is not None) else None,
            "mouth_y_max_px": int(fc_cfg["mouth_y_max_px"]) if (fc_enabled and fc_cfg.get("mouth_y_max_px") is not None) else None,
            "mouth_gap_px": mouth_gap_px,
            "violations": fc_violations,
            "passed": len(fc_violations) == 0,
        },
        "violations": violations,
        "passed": (len(violations) == 0) if (enabled or fc_enabled) else True,
    }


def stitch_preview_tiles(
    tile_entries: list[tuple[Path, float, str]],
    out_png: Path,
    title_header: str,
    tile_w: int = 540,
    tile_h: int = 960,
) -> Path:
    """Stitch already-rendered frame PNGs into one large crisp labeled preview contact sheet."""
    selected = tile_entries[:12]
    n = max(1, len(selected))
    cols = 3
    rows = (n + cols - 1) // cols
    pad = 24
    header_h = 92
    label_h = 54
    W = pad * (cols + 1) + tile_w * cols
    H = header_h + pad * rows + (tile_h + label_h) * rows + pad

    canvas = Image.new("RGB", (W, H), (18, 20, 24))
    draw = ImageDraw.Draw(canvas)
    f_head = ImageFont.truetype(str(FONT_BLACK), 30)
    f_lbl = ImageFont.truetype(str(FONT_BOLD), 21)

    draw.text((pad, 26), title_header, fill=(248, 246, 240), font=f_head)

    for idx, (frame_p, ts, label) in enumerate(selected):
        im = Image.open(frame_p).convert("RGB").resize((tile_w, tile_h), Image.LANCZOS)
        row = idx // cols
        col = idx % cols
        x = pad + col * (tile_w + pad)
        y = header_h + row * (tile_h + label_h + pad)
        canvas.paste(im, (x, y))
        mm = int(ts // 60)
        ss = ts - mm * 60
        draw.text((x + 4, y + tile_h + 12), f"{mm:02d}:{ss:04.1f}  |  {label}", fill=(250, 241, 228), font=f_lbl)

    out_png.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_png, optimize=True)
    return out_png


def build_preview_sheet(
    mp4_path: Path,
    out_png: Path,
    title_header: str,
    picks: list[tuple[float, str]],
    tmp_dir: Path,
) -> Path:
    """Build 1 large crisp labeled preview PNG (up to 12 frames in 3x2, 3x3, or 3x4 grid)."""
    tmp_dir.mkdir(parents=True, exist_ok=True)
    selected = picks[:12]
    tile_entries: list[tuple[Path, float, str]] = []
    for idx, (ts, label) in enumerate(selected):
        frame_p = tmp_dir / f"preview_tile_{idx + 1}.png"
        _run([
            "ffmpeg", "-v", "error", "-y", "-ss", f"{ts:.3f}", "-i", str(mp4_path),
            "-frames:v", "1", str(frame_p),
        ])
        tile_entries.append((frame_p, ts, label))
    return stitch_preview_tiles(tile_entries, out_png, title_header, tile_w=540, tile_h=960)


def whisper_local_files_only() -> bool:
    """Default to local_files_only=True (zero silent downloads); opt in via RAW_TO_REEL_ALLOW_WHISPER_DOWNLOAD=1."""
    val = os.environ.get("RAW_TO_REEL_ALLOW_WHISPER_DOWNLOAD", "").strip().lower()
    return val not in ("1", "true", "yes")


def load_whisper_model(model_size: str = "large-v3", cpu_threads: int = 6):
    """Load faster-whisper with safe offline default and clear guidance for fresh machines."""
    from faster_whisper import WhisperModel

    local_only = whisper_local_files_only()
    try:
        return WhisperModel(
            model_size,
            device="cpu",
            compute_type="int8",
            cpu_threads=cpu_threads,
            local_files_only=local_only,
        )
    except Exception as exc:
        if local_only:
            raise RuntimeError(
                f"faster-whisper '{model_size}' model is not cached locally (local_files_only=True by default "
                "to prevent silent downloads). On a fresh machine, run once with "
                "RAW_TO_REEL_ALLOW_WHISPER_DOWNLOAD=1 to download and cache the model locally."
            ) from exc
        raise


def freeze_mp4_atomic(
    src_mp4: Path,
    freeze_dir: Path,
    name: str,
    expected_sha: str | None = None,
) -> Path:
    """Atomically write an immutable chmod-444 frozen MP4; never overwrite a conflicting frozen artifact."""
    sha = hashlib.sha256(src_mp4.read_bytes()).hexdigest()
    if expected_sha is not None and expected_sha != sha:
        raise ValueError(f"Source MP4 SHA mismatch: expected {expected_sha[:12]}, got {sha[:12]}.")
    freeze_dir.mkdir(parents=True, exist_ok=True)
    target = freeze_dir / f"{name}-{sha[:8]}.mp4"

    if target.exists() or target.is_symlink():
        if target.is_symlink() or not target.is_file():
            raise FileExistsError(f"Refusing to overwrite non-regular frozen target: {target}")
        existing_sha = hashlib.sha256(target.read_bytes()).hexdigest()
        if existing_sha == sha:
            return target
        raise FileExistsError(
            f"Refusing to overwrite existing frozen file {target} with different content "
            f"(existing sha256={existing_sha[:12]}, new sha256={sha[:12]})."
        )

    fd, tmp_name = tempfile.mkstemp(prefix=f".{name}-{sha[:8]}.", suffix=".tmp", dir=str(freeze_dir))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as out_f, src_mp4.open("rb") as in_f:
            shutil.copyfileobj(in_f, out_f, length=1024 * 1024)
            out_f.flush()
            os.fsync(out_f.fileno())
        os.chmod(tmp_path, 0o444)
        os.replace(tmp_path, target)
    except BaseException:
        if tmp_path.exists():
            try:
                os.chmod(tmp_path, 0o644)
            except OSError:
                pass
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise
    return target


def run_qa(
    mp4_path: Path,
    timeline_map_path: Path,
    plan: dict[str, Any],
    out_dir: Path,
    freeze_dir: Path | None = None,
) -> dict[str, Any]:
    """Run full automated post-render QA on final MP4, emit 6-frame PNG + qa-report.json, and optionally freeze."""

    qc_dir = out_dir / "qc"
    qc_dir.mkdir(parents=True, exist_ok=True)
    tmap = json.loads(timeline_map_path.read_text(encoding="utf-8"))
    qa_cfg = plan.get("qa") or {}

    name = str(plan["name"])
    exp_w = int(plan.get("width", 1080))
    exp_h = int(plan.get("height", 1920))
    min_cut_gap_ms = int(qa_cfg.get("min_cut_gap_ms", 150))
    max_cut_gap_ms = int(qa_cfg["max_cut_gap_ms"]) if qa_cfg.get("max_cut_gap_ms") is not None else 350
    max_silence_ms = int(qa_cfg["max_silence_ms"]) if qa_cfg.get("max_silence_ms") is not None else max_cut_gap_ms
    min_end_hold_s = float(qa_cfg.get("min_end_hold_s", 0.5))
    max_end_hold_s = float(qa_cfg["max_end_hold_s"]) if qa_cfg.get("max_end_hold_s") is not None else None
    whisper_prompt = str(qa_cfg.get("whisper_prompt", ""))
    language = str(qa_cfg.get("language", "en"))
    banned_terms = get_banned_terms(plan)

    sha = hashlib.sha256(mp4_path.read_bytes()).hexdigest()
    sha8 = sha[:8]
    size_bytes = mp4_path.stat().st_size

    # 1. ffprobe + faststart + GPS + decode
    probe_out, _ = _run(["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", str(mp4_path)])
    probe = json.loads(probe_out)
    vstream = next(s for s in probe["streams"] if s["codec_type"] == "video")
    astream = next(s for s in probe["streams"] if s["codec_type"] == "audio")
    fmt_tags = (probe.get("format") or {}).get("tags") or {}
    gps_hits = [
        k for k in fmt_tags.keys()
        if any(tok in k.lower() for tok in ("location", "iso6709", "gps", "latitude", "longitude"))
    ]
    faststart_ok = check_faststart_moov_first(mp4_path)
    _, dec_err = _run(["ffmpeg", "-v", "error", "-i", str(mp4_path), "-f", "null", "-"])
    decode_errors = dec_err.strip()

    dur_v = float(vstream["duration"])
    dur_a = float(astream["duration"])
    av_drift_ms = round(abs(dur_v - dur_a) * 1000.0, 3)

    # 2. ebur128 loudness & true peak
    _, eb_err = _run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(mp4_path), "-af", "ebur128=peak=true", "-f", "null", "-"])
    eb_tail = eb_err[eb_err.rindex("Summary:") :]
    lufs = float(re.search(r"I:\s+(-?[\d.]+) LUFS", eb_tail).group(1))
    lra = float(re.search(r"LRA:\s+(-?[\d.]+) LU", eb_tail).group(1))
    true_peak = float(re.search(r"Peak:\s+(-?[\d.]+) dBFS", eb_tail).group(1))

    # 3. blackdetect & freezedetect
    _, blk_err = _run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(mp4_path), "-vf", "blackdetect=d=0.1:pix_th=0.10", "-an", "-f", "null", "-"])
    black_hits = re.findall(r"black_start:[\d.]+ black_end:[\d.]+ black_duration:[\d.]+", blk_err)
    _, frz_err = _run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(mp4_path), "-vf", "freezedetect=n=0.003:d=0.5", "-an", "-f", "null", "-"])
    freeze_hits = re.findall(r"freeze_start:[\d.]+", frz_err)

    # 4. Post-render faster-whisper large-v3 + 10ms RMS cut-gap & banned-term check
    wav_16k = qc_dir / "rendered_16k.wav"
    _run(["ffmpeg", "-v", "error", "-y", "-i", str(mp4_path), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(wav_16k)])

    print("[qa] Running post-render faster-whisper large-v3...", flush=True)
    model = load_whisper_model("large-v3", cpu_threads=6)
    segs, _ = model.transcribe(
        str(wav_16k),
        language=language,
        word_timestamps=True,
        beam_size=2,
        vad_filter=False,
        condition_on_previous_text=False,
        initial_prompt=whisper_prompt or None,
    )
    words: list[dict[str, Any]] = []
    seg_list: list[dict[str, Any]] = []
    for s in segs:
        seg_list.append({"s": round(float(s.start), 3), "e": round(float(s.end), 3), "text": s.text.strip()})
        for w in (s.words or []):
            words.append({"s": round(float(w.start), 3), "e": round(float(w.end), 3), "w": w.word.strip()})

    raw_f32 = subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(wav_16k), "-f", "f32le", "-"])
    x = np.frombuffer(raw_f32, dtype=np.float32)
    n = len(x) // 160
    rms_db = 20.0 * np.log10(np.sqrt(np.mean(x[: n * 160].reshape(n, 160) ** 2, axis=1)) + 1e-9)
    floor_db = float(np.percentile(rms_db, 10))
    words = filter_hallucinated_silence_words(words, rms_db, floor_db, frame_ms=10)

    cut_eval = evaluate_cut_gaps(
        cut_times_s=tmap.get("cut_times_s") or [],
        words=words,
        rms_db=rms_db,
        floor_db=floor_db,
        dur_s=dur_v,
        min_cut_gap_ms=min_cut_gap_ms,
        min_end_hold_s=min_end_hold_s,
        max_cut_gap_ms=max_cut_gap_ms,
        max_silence_ms=max_silence_ms,
        max_end_hold_s=max_end_hold_s,
        end_card_start_s=tmap.get("end_card_start_s"),
    )

    full_text = " ".join(w["w"] for w in words)
    banned_counts = check_banned_terms_text(full_text, banned_terms)

    # 5. Build 1 labeled preview PNG (up to 12 frames) + safe-area / face-clearance verification
    raw_picks = qa_cfg.get("preview_picks")
    if isinstance(raw_picks, list) and len(raw_picks) >= 1:
        picks = [(float(p[0]), str(p[1])) for p in raw_picks[:12]]
    else:
        picks = _default_preview_picks(plan, dur_v)

    safe_area_report = evaluate_safe_area(plan, width=exp_w, height=exp_h)

    title_prefix = str(plan.get("title") or name)
    header = f"{title_prefix} ({dur_v:.1f} s · {exp_w}x{exp_h} · {lufs:.1f} LUFS · sha256: {sha8})"
    preview_png = qc_dir / f"{name}-{sha8}-frames.png"
    build_preview_sheet(mp4_path, preview_png, header, picks, qc_dir / "preview_tiles")

    # 6. Pass/Fail gates
    bt709_ok = (
        vstream.get("color_space") == "bt709"
        and vstream.get("color_transfer") == "bt709"
        and vstream.get("color_primaries") == "bt709"
    )
    format_ok = (
        int(vstream["width"]) == exp_w
        and int(vstream["height"]) == exp_h
        and vstream.get("codec_name") == "h264"
        and vstream.get("pix_fmt") == "yuv420p"
        and bt709_ok
        and astream.get("codec_name") == "aac"
        and int(astream["sample_rate"]) == 48000
        and av_drift_ms <= 50.0
        and faststart_ok
        and len(gps_hits) == 0
        and decode_errors == ""
        and size_bytes > 0
    )
    loudness_ok = (-16.0 <= lufs <= -12.5) and (true_peak < -1.0)
    black_ok = len(black_hits) == 0
    freeze_ok = len(freeze_hits) == 0
    cuts_no_clip_ok = cut_eval["all_cuts_no_clip"]
    cuts_dead_air_ok = cut_eval["all_cuts_no_dead_air"]
    silences_ok = cut_eval["all_silences_pass"]
    end_hold_ok = cut_eval["end_hold_pass"]
    banned_ok = all(cnt == 0 for cnt in banned_counts.values())
    safe_area_ok = bool(safe_area_report["passed"])

    checks = {
        "ffprobe_format_bt709_faststart_sync_gps": "PASS" if format_ok else "FAIL",
        "loudness_lufs_and_true_peak": "PASS" if loudness_ok else "FAIL",
        "blackdetect_zero": "PASS" if black_ok else "FAIL",
        "freezedetect_zero": "PASS" if freeze_ok else "FAIL",
        "whisper_cut_gaps_ge_min_ms": "PASS" if cuts_no_clip_ok else "FAIL",
        "cut_dead_air_le_max_ms": "PASS" if cuts_dead_air_ok else "FAIL",
        "internal_silences_le_max_ms": "PASS" if silences_ok else "FAIL",
        "whisper_end_hold_ge_min_s": "PASS" if end_hold_ok else "FAIL",
        "banned_terms_zero": "PASS" if banned_ok else "FAIL",
    }
    if safe_area_report["enabled"]:
        checks["safe_area_bounds_pass"] = "PASS" if safe_area_ok else "FAIL"
    fc_rep = safe_area_report.get("face_clearance") or {}
    if fc_rep.get("enabled"):
        checks["face_clearance_pass"] = "PASS" if fc_rep.get("passed") else "FAIL"
    passed = all(v == "PASS" for v in checks.values())

    # 7. Optional atomic immutable freeze on PASS (chmod 444; never overwrites a conflicting frozen file)
    frozen_path: str | None = None
    if freeze_dir is not None and passed:
        frozen_path = str(freeze_mp4_atomic(mp4_path, freeze_dir, name, expected_sha=sha))

    report = {
        "status": "PASS" if passed else "FAIL",
        "passed": passed,
        "checks": checks,
        "name": name,
        "mp4": str(mp4_path),
        "frozen_mp4": frozen_path,
        "preview_png": str(preview_png),
        "sha256": sha,
        "sha256_8": sha8,
        "size_bytes": size_bytes,
        "size_mb": round(size_bytes / (1024 * 1024), 2),
        "video": {
            "width": int(vstream["width"]),
            "height": int(vstream["height"]),
            "fps": vstream.get("r_frame_rate"),
            "codec": vstream.get("codec_name"),
            "profile": vstream.get("profile"),
            "pix_fmt": vstream.get("pix_fmt"),
            "color_space": vstream.get("color_space"),
            "color_transfer": vstream.get("color_transfer"),
            "color_primaries": vstream.get("color_primaries"),
            "nb_frames": int(vstream.get("nb_frames", 0)),
            "duration_s": round(dur_v, 6),
            "faststart_moov_first": faststart_ok,
        },
        "audio": {
            "codec": astream.get("codec_name"),
            "sample_rate": int(astream["sample_rate"]),
            "channels": int(astream["channels"]),
            "duration_s": round(dur_a, 6),
            "av_drift_ms": av_drift_ms,
            "integrated_lufs": lufs,
            "true_peak_dbfs": true_peak,
            "lra_lu": lra,
        },
        "gps_tags": gps_hits,
        "decode_errors": decode_errors,
        "blackdetect_hits": black_hits,
        "freezedetect_hits": freeze_hits,
        "floor_dbfs": round(floor_db, 1),
        "min_cut_gap_ms": min_cut_gap_ms,
        "max_cut_gap_ms": max_cut_gap_ms,
        "max_silence_ms": max_silence_ms,
        "min_end_hold_s": min_end_hold_s,
        "max_end_hold_s": max_end_hold_s,
        **cut_eval,
        "safe_area": safe_area_report,
        "banned_term_counts": banned_counts,
        "full_text": full_text,
        "segments": seg_list,
    }

    report_path = out_dir / "qa-report.json"
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    return report
