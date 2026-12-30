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
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFont

import caption_letters
import fact_card_box
import end_card
import frame_check
import headline_panel
import screen_place
from audio_cuts import detect_speech_mask, find_silences_between_speech
from schema import caption_top, get_banned_terms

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


RUN_ON_DIP_DB = 8.0  # how far under his voice the sound has to be where a slip was cut out of a sentence


NOT_WRITTEN_S = 2.0  # his voice sounds for longer than this and Whisper wrote nothing: nobody knows what is said there
HEARD_AT_MOST_S = 2.0  # so much of one word counts as heard: Whisper stretches a word over speech it left out
QUIET_ENOUGH_MS = 120  # so much quiet before a join: his word has ended. The closure inside a word (before a k or t) is shorter


def evaluate_cut_gaps(
    cut_times_s: list[float],
    words: list[dict[str, Any]] | None,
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
    beats: list[tuple[float, float]] | None = None,
    run_ons: list[float] | None = None,
) -> dict[str, Any]:
    """Pure, unit-testable cut-gap + dead-air ceiling + global silence + end-hold evaluator.

    beats: (time of the join, ms) for every pause the plan asked for; only there may it be quiet for that much longer.
    run_ons: joins where a slip was cut out of a sentence. No pause belongs there, but the sound has to be low at the join.
    words: what Whisper heard in the finished video, None before the render: then the sound alone is judged.
    """
    heard, words = words is not None, words or []
    speech_mask, core_db, edge_db = detect_speech_mask(rms_db, floor_db, frame_ms=10)

    def wmax(a: float, b: float) -> float:
        if len(rms_db) == 0:
            return floor_db
        i0 = max(0, int(a * 100))
        i1 = max(i0 + 1, min(len(rms_db), int(b * 100)))
        return float(np.max(rms_db[i0:i1]))

    def dip_at(t: float) -> float:
        """The quietest moment right at a join: between two words of one breath it lasts only a few hundredths of a second."""
        i0, i1 = max(0, int(round((t - 0.02) * 100))), int(round((t + 0.02) * 100)) + 1
        return float(np.min(rms_db[i0:i1])) if len(rms_db[i0:i1]) else floor_db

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

    def meant_ms(from_s: float, to_s: float) -> float:
        return sum(ms for t, ms in beats or [] if from_s - 0.02 <= t <= to_s + 0.02)

    spoken = rms_db[rms_db >= floor_db + 10.0]
    voice_db = float(np.percentile(spoken, 80)) if len(spoken) else floor_db + 20.0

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

        # Whisper often stretches a word across the pause up to the next one. Where the sound itself is quiet long enough, the sound is right.
        whisper_doubts = heard and (gap_ms is None or gap_ms < min_cut_gap_ms)
        clipped_out = ac_pre_gap_ms < (QUIET_ENOUGH_MS if whisper_doubts else min_acoustic_pre_ms)
        clipped_in = (ac_post_gap_ms < min_acoustic_post_ms) and (head_db > 15.0)
        runs_on = any(abs(c - t) < 0.02 for t in run_ons or [])
        clipped = dip_at(c) > voice_db - RUN_ON_DIP_DB if runs_on else bool(clipped_out or clipped_in)
        dead_air_excess = bool(max_cut_gap_ms is not None and ac_total_gap_ms > max_cut_gap_ms + meant_ms(c, c))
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
            "runs_on": runs_on,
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
        s for s in all_silences
        if max_silence_ms is not None and s["duration_ms"] > max_silence_ms + meant_ms(s["start_s"], s["end_s"])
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
    tail_s = end_tail_whisper_s if heard else end_tail_acoustic_s
    end_hold_floor_ok = (tail_s >= min_end_hold_s) and (face_tail_acoustic_s >= min_acoustic_end_tail_s)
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


STEP = 160  # samples in 10 ms at 16 kHz
STARTS = range(0, STEP, STEP // 10)


def read_sound(media: Path, wav_16k: Path) -> np.ndarray:
    """The sound of a file, plain and at 16 kHz. wav_16k: where the copy is put that Whisper listens to."""
    _run(["ffmpeg", "-v", "error", "-y", "-i", str(media), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(wav_16k)])
    return np.frombuffer(subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(wav_16k), "-f", "f32le", "-"]), dtype=np.float32)


def loudness_curve(samples: np.ndarray) -> tuple[np.ndarray, float]:
    """How loud the sound is, in steps of 10 ms, and the level of the quiet room."""
    n = len(samples) // STEP
    rms_db = 20.0 * np.log10(np.sqrt(np.mean(samples[: n * STEP].reshape(n, STEP) ** 2, axis=1)) + 1e-9)
    return rms_db, float(np.percentile(rms_db, 10))


def evaluate_sound(samples: np.ndarray, words: list[dict[str, Any]] | None, dur_s: float, limits: dict[str, Any]) -> dict[str, Any]:
    """evaluate_cut_gaps on real sound, with a length of every pause that does not hang on where the 10 ms steps begin.

    His voice fades into the noise of the room, so the same pause reads up to a tenth of a second longer or shorter when
    the steps start a few milliseconds later. It is measured from ten starts, and too long is only what is too long from
    every one of them.
    """
    def heard_from(start: int) -> dict[str, Any]:
        late = start / (STEP * 100.0)
        moved = {**limits, "cut_times_s": [t - late for t in limits["cut_times_s"]], "run_ons": [t - late for t in limits["run_ons"]],
                 "beats": [(t - late, ms) for t, ms in limits["beats"]],
                 "end_card_start_s": None if limits["end_card_start_s"] is None else limits["end_card_start_s"] - late}
        rms_db, floor_db = loudness_curve(samples[start:])
        return evaluate_cut_gaps(words=None, rms_db=rms_db, floor_db=floor_db, dur_s=dur_s - late, **moved)

    rms_db, floor_db = loudness_curve(samples)
    first = evaluate_cut_gaps(words=words, rms_db=rms_db, floor_db=floor_db, dur_s=dur_s, **limits)
    others = [heard_from(start) for start in STARTS]
    cuts = []
    for n, cut in enumerate(first["cuts"]):
        excess = all(other["cuts"][n]["dead_air_excess"] for other in others)
        cuts.append({**cut, "acoustic_total_gap_ms": min(other["cuts"][n]["acoustic_total_gap_ms"] for other in others), "dead_air_excess": excess,
                     "pass": not cut["clipped"] and not excess})
    over = [s for s in first["silences_over_max"]
            if all(any(o["start_s"] < s["end_s"] and s["start_s"] < o["end_s"] for o in other["silences_over_max"]) for other in others)]
    shortest = min(others, key=lambda other: other["longest_silence_ms"])
    return {**first, "cuts": cuts, "all_cuts_no_dead_air": all(not c["dead_air_excess"] for c in cuts), "all_cuts_pass": all(c["pass"] for c in cuts),
            "silences_over_max": over, "all_silences_pass": not over,
            "longest_silence_ms": shortest["longest_silence_ms"], "longest_silence_window_s": shortest["longest_silence_window_s"]}


def sound_limits(qa_cfg: dict[str, Any], tmap: dict[str, Any]) -> dict[str, Any]:
    """What the joins and pauses of this plan have to keep to. The plan check and the final check use the same numbers."""
    max_gap = int(qa_cfg["max_cut_gap_ms"]) if qa_cfg.get("max_cut_gap_ms") is not None else 350
    pieces = tmap.get("pieces") or []
    return {
        "cut_times_s": tmap.get("cut_times_s") or [],
        "min_cut_gap_ms": int(qa_cfg.get("min_cut_gap_ms", 150)),
        "min_end_hold_s": float(qa_cfg.get("min_end_hold_s", 0.5)),
        "max_cut_gap_ms": max_gap,
        "max_silence_ms": int(qa_cfg["max_silence_ms"]) if qa_cfg.get("max_silence_ms") is not None else max_gap,
        "max_end_hold_s": float(qa_cfg["max_end_hold_s"]) if qa_cfg.get("max_end_hold_s") is not None else None,
        "end_card_start_s": tmap.get("end_card_start_s"),
        "beats": [(float(p["out_end"]), float(p["beat_ms"])) for p in pieces if p.get("beat_ms")],
        "run_ons": [float(p["out_end"]) for p in pieces if p.get("runs_on")],
    }


def loudness_ok(lufs: float, true_peak: float) -> bool:
    return (-16.0 <= lufs <= -12.5) and (true_peak < -1.0)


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


def spread_picks(picks: list[Any], most: int) -> list[Any]:
    """At most so many of them, evenly, the first and the last always."""
    if len(picks) <= most:
        return picks
    return [picks[round(i * (len(picks) - 1) / (most - 1))] for i in range(most)]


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


FACE_NUMBERS = ("eyebrow_y_min_px", "mouth_y_min_px", "mouth_y_max_px")


def _panel_face_clearance(plan: dict[str, Any]) -> dict[str, Any]:
    """Large words on the picture: every word against the place of his face, shot by shot. Always judged."""
    unseen = headline_panel.not_looked_at(plan)
    found = [*headline_panel.face_errors(plan), *unseen]
    return {"enabled": True, "not_looked_at": unseen, "violations": found, "passed": not found}


def _face_clearance(cfg: Any, cap_boxes: list[dict[str, int]], points: dict[str, Any] | None) -> dict[str, Any]:
    """Captions and the list of points against the numbers the plan gives for his face.

    Without a number nobody can see where his face is. That is a failure and no pass. With nothing to look at there is no check.
    """
    asked = isinstance(cfg, dict) and bool(cfg.get("enabled", True))
    numbers = {key: int(cfg[key]) if asked and cfg.get(key) is not None else None for key in FACE_NUMBERS}
    brows, mouth_top, mouth_end = (numbers[key] for key in FACE_NUMBERS)
    listed = points if points is not None and points["layout"] in ("overlay_plain", "side_stack") else None
    out = {"enabled": asked and bool(cap_boxes or listed), **numbers, "eyebrow_gap_px": None, "mouth_gap_px": None, "not_looked_at": []}
    if not out["enabled"]:
        return {**out, "violations": [], "passed": None}

    needed = [*(FACE_NUMBERS if listed else ()), *(("mouth_y_max_px",) if cap_boxes else ())]
    missing = sorted({key for key in needed if numbers[key] is None})
    found = [f"face_clearance is switched on, but {', '.join(missing)} is missing: nobody can tell whether his face stays free."] if missing else []
    if listed and brows is not None:
        gap, least = brows - int(listed["y1"]), int(cfg.get("min_eyebrow_gap_px", 12))
        out = {**out, "eyebrow_gap_px": gap}
        found += [f"memory_points bottom y1={listed['y1']} leaves only {gap}px above eyebrow_y_min_px={brows} (min required: {least}px)"] if gap < least else []
    if listed and mouth_top is not None and mouth_end is not None and not (listed["y1"] <= mouth_top or listed["y0"] >= mouth_end):
        found.append(f"memory_points vertical span [{listed['y0']}..{listed['y1']}] overlaps mouth zone [{mouth_top}..{mouth_end}]")
    if cap_boxes and mouth_end is not None:
        first, least = min(box["y0"] for box in cap_boxes), int(cfg.get("min_mouth_gap_px", 40))
        out = {**out, "mouth_gap_px": first - mouth_end}
        found += [f"captions top y0={first} leaves only {first - mouth_end}px below mouth_y_max_px={mouth_end} (min required: {least}px)"] if first - mouth_end < least else []
    return {**out, "violations": found, "passed": not found}


def evaluate_safe_area(
    plan: dict[str, Any],
    width: int = 1080,
    height: int = 1920,
    font_path: Path | None = None,
) -> dict[str, Any]:
    """Every caption, list, card and large word against the safe area, and against his face where the plan asks for it."""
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

    fp = font_path or FONT_BLACK
    font_cache: dict[int, Any] = {}

    def _measure_run(text: str, px: int) -> tuple[int, int]:
        if px not in font_cache:
            font_cache[px] = ImageFont.truetype(str(fp), max(12, px))
        bbox = font_cache[px].getbbox(text or " ")
        return max(0, int(bbox[2] - bbox[0])), max(px, int(bbox[3] - bbox[1]))

    sized = {**plan, "width": width}
    captions = [(i, cap) for i, cap in enumerate(plan.get("captions") or []) if isinstance(cap, dict)]
    cap_boxes = [caption_letters.box_of(cap, sized, caption_top(plan)) for _, cap in captions]
    if enabled:
        for (i, cap), box in zip(captions, cap_boxes):
            label = f"captions[{i}] ({str(cap.get('text', '')).replace('==', '')!r})"
            if box["y0"] < top_px:
                violations.append(f"{label} top y0={box['y0']} < top_px={top_px}")
            if box["y1"] > max_y:
                violations.append(f"{label} bottom y1={box['y1']} > {max_y} (bottom {bottom_px}px)")
            if box["x0"] < left_px:
                violations.append(f"{label} left x0={box['x0']} < left_px={left_px}")
            if box["x1"] > max_x:
                violations.append(f"{label} right x1={box['x1']} > {max_x} (right {right_px}px)")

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
                cb = fact_card_box.card_box(card, float(width))
                if cb["y1"] > max_y:
                    violations.append(f"fact_cards[{i}] bottom y1={cb['y1']:.0f} > {max_y} (bottom {bottom_px}px)")
                if cb["x0"] < left_px:
                    violations.append(f"fact_cards[{i}] left x0={cb['x0']:.0f} < left_px={left_px}")
                if cb["x1"] > max_x:
                    violations.append(f"fact_cards[{i}] right x1={cb['x1']:.0f} > {max_x} (right {right_px}px)")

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

    safe = {"x0": left_px, "y0": top_px, "x1": max_x, "y1": max_y}
    last_card = end_card.parts_of({**sized, "height": height}, caption_top(plan))
    violations.extend(end_card.outside(last_card, safe) if enabled else [])

    panel_edges: dict[str, float] | None = None
    if headline_panel.is_enabled(plan):
        panel_found, panel_edges = headline_panel.safe_area_violations(plan, safe)
        violations.extend(panel_found if enabled else [])

    face = _panel_face_clearance(plan) if headline_panel.is_enabled(plan) else _face_clearance((sa_cfg or {}).get("face_clearance"), cap_boxes, mp_bounds)
    violations.extend(face["violations"])

    return {
        "enabled": enabled,
        "margins": {"top_px": top_px, "bottom_px": bottom_px, "right_px": right_px, "left_px": left_px},
        "safe_box": {"x0": left_px, "y0": top_px, "x1": max_x, "y1": max_y},
        "checked_captions": len(cap_boxes),
        "caption_bounds": {
            "min_x0": min((box["x0"] for box in cap_boxes), default=None),
            "max_x1": max((box["x1"] for box in cap_boxes), default=None),
            "min_y0": min((box["y0"] for box in cap_boxes), default=None),
            "max_y1": max((box["y1"] for box in cap_boxes), default=None),
        },
        "memory_points_bounds": mp_bounds,
        "headline_panel_bounds": panel_edges,
        "end_cta_bounds": end_card.edges_of(last_card),
        "face_clearance": face,
        "violations": violations,
        "passed": not violations,
    }


def evaluate_caption_opacity(
    mp4_path: Path,
    plan: dict[str, Any],
    width: int = 1080,
    height: int = 1920,
    max_fade_in_frames: int = 3,
    min_strength_ratio: float = 0.85,
) -> dict[str, Any]:
    """Find the letters of every caption in the finished video, in full strength on every picture past the fade-in.

    A caption that is not there, that nobody can see whole, or whose pictures are missing is a failure, never a pass.
    """
    captions = plan.get("captions") or []
    if not captions:
        return {"enabled": False, "passed": True, "max_fade_in_frames": max_fade_in_frames, "captions_checked": 0, "dim_frames": [], "violations": []}
    sized = {**plan, "width": width, "height": height}
    seen = caption_letters.look_at_captions(mp4_path, sized, caption_top(plan), max_fade_in_frames, min_strength_ratio)
    failed = {i: [f for f in seen["failed"] if f["caption_idx"] == i] for i in sorted({f["caption_idx"] for f in seen["failed"]})}
    many = caption_letters.GIVE_UP
    violations = [
        *caption_letters.never_readable(sized, max_fade_in_frames),
        *(f"captions[{i}] ({found[0]['text']!r}) is missing or faint on {len(found)}{' or more' if len(found) >= many else ''} picture(s), "
          f"first at {found[0]['time_s']}s: {found[0]['word']!r} matches {found[0]['match']} (needs {caption_letters.THERE}), "
          f"strength {found[0]['strength']} (needs {min_strength_ratio})." for i, found in failed.items()),
        *(f"captions[{i}] ({str(captions[i].get('text', ''))!r}) cannot be looked at to its end: the video stops before it." for i in seen["cut_short"]),
    ]
    return {
        "enabled": True,
        "passed": not violations,
        "max_fade_in_frames": max_fade_in_frames,
        "min_strength_ratio": min_strength_ratio,
        "captions_checked": len(seen["captions"]),
        "frames_checked": seen["frames"],
        "least_letter_match": seen["least_match"],
        "least_letter_strength": seen["least_strength"],
        "dim_frames_count": len(seen["failed"]),
        "dim_frames": seen["failed"][:25],
        "violations": violations,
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


WHISPER_MODEL = "large-v3"
NOT_CACHED = (
    "faster-whisper '{model}' model is not cached locally (local_files_only=True by default "
    "to prevent silent downloads). On a fresh machine, run once with "
    "RAW_TO_REEL_ALLOW_WHISPER_DOWNLOAD=1 to download and cache the model locally."
)


def whisper_problem(model_size: str = WHISPER_MODEL) -> str | None:
    """Why the finished video could not be listened to on this machine, None when nothing stands in the way. Loads nothing."""
    if not whisper_local_files_only():
        return None
    try:
        from faster_whisper.utils import download_model
    except ImportError:
        return None  # another Python does the render: raw_to_reel.py looks for one that has it, and says so if there is none
    try:
        download_model(model_size, local_files_only=True)
    except Exception:  # whichever error this version of the library raises for "not on this disk"
        return NOT_CACHED.format(model=model_size)
    return None


def load_whisper_model(model_size: str = WHISPER_MODEL, cpu_threads: int = 6):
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
            raise RuntimeError(NOT_CACHED.format(model=model_size)) from exc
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


def _frozen_before_the_card(said: str, plan: dict[str, Any]) -> list[str]:
    """The moments at which the picture freezes. A full last card stands still and is meant to."""
    begins = float(end_card.card_of(plan)["start_s"]) - 0.02 if end_card.is_full_card(plan) else float("inf")
    return [f"freeze_start: {at}" for at in re.findall(r"freeze_start: ?([\d.]+)", said) if float(at) < begins]


def silent_stretches(rms_db: np.ndarray, floor_db: float, words: list[dict[str, Any]], frame_ms: int = 10) -> list[list[float]]:
    """[from, to] wherever his voice sounds for more than NOT_WRITTEN_S and Whisper wrote no word."""
    speech, _, _ = detect_speech_mask(rms_db, floor_db, frame_ms=frame_ms)
    unheard, step = np.array(speech, bool), frame_ms / 1000.0
    heard = [(float(w["s"]), min(float(w["e"]), float(w["s"]) + HEARD_AT_MOST_S)) for w in words]
    for start, end in heard:
        unheard[max(0, int(start / step)):int(math.ceil(end / step))] = False
    marks = [0.0, *sorted(t for both in heard for t in both), len(unheard) * step]
    gaps = [(a, b) for a, b in zip(marks, marks[1:]) if b - a > NOT_WRITTEN_S]
    voiced = [(a, b, np.nonzero(unheard[int(a / step):int(b / step)])[0]) for a, b in gaps]
    return [[round(a + at[0] * step, 2), round(a + (at[-1] + 1) * step, 2)] for a, _, at in voiced if len(at) * step > NOT_WRITTEN_S]


def _cut_frames(plan: dict[str, Any], cut_times_s: list[float], fps: int) -> list[int]:
    """Every frame at which another picture begins, without the last card: that one comes up by itself."""
    until = float(end_card.card_of(plan)["start_s"]) - 0.02 if end_card.is_full_card(plan) else float("inf")
    return sorted({screen_place.frame_at(t, fps) for t in (0.0, *cut_times_s, *(float(s["t0"]) for s in plan.get("shots") or [])) if t < until})


def _black_outside_the_card(hits: list[str], plan: dict[str, Any]) -> list[str]:
    """A dark last card with little text on it is nearly black and meant to be. That its words are there has a check of its own."""
    card = end_card.card_of(plan)
    if card is None or card.get("style") != "dark" or not end_card.is_full_card(plan):
        return hits
    begins = float(card["start_s"]) - 0.05
    return [hit for hit in hits if float(hit.split("black_start:")[1].split()[0]) < begins]


def _listen(wav_16k: Path, language: str, prompt: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """What Whisper hears in the finished video: every word, and every stretch."""
    print("[qa] Running post-render faster-whisper large-v3...", flush=True)
    model = load_whisper_model("large-v3", cpu_threads=8)
    segs, _ = model.transcribe(str(wav_16k), language=language, word_timestamps=True, beam_size=2, vad_filter=False,
                               condition_on_previous_text=False, initial_prompt=prompt or None)
    heard = list(segs)
    stretches = [{"s": round(float(s.start), 3), "e": round(float(s.end), 3), "text": s.text.strip()} for s in heard]
    words = [{"s": round(float(w.start), 3), "e": round(float(w.end), 3), "w": w.word.strip()} for s in heard for w in (s.words or [])]
    return words, stretches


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
    exp_fps = int(plan.get("fps", 30))
    limits = sound_limits(qa_cfg, tmap)
    whisper_prompt = str(qa_cfg.get("whisper_prompt", ""))
    language = str(qa_cfg.get("language", "en"))
    banned_terms = get_banned_terms(plan)

    sha = hashlib.sha256(mp4_path.read_bytes()).hexdigest()
    sha8 = sha[:8]
    size_bytes = mp4_path.stat().st_size

    # Whisper takes the longest, so it listens while the picture is looked at
    wav_16k = qc_dir / "rendered_16k.wav"
    samples = read_sound(mp4_path, wav_16k)
    pool = ThreadPoolExecutor(max_workers=1)
    listening = pool.submit(_listen, wav_16k, language, whisper_prompt)
    pool.shutdown(wait=False)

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
    black_hits = _black_outside_the_card(re.findall(r"black_start:[\d.]+ black_end:[\d.]+ black_duration:[\d.]+", blk_err), plan)
    _, frz_err = _run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(mp4_path), "-vf", "freezedetect=n=0.003:d=0.5", "-an", "-f", "null", "-"])
    freeze_hits = _frozen_before_the_card(frz_err, plan)

    # 3b. One single dark frame between two bright ones: too short for blackdetect, but everybody sees the flicker
    # The same look finds a cut whose first picture is much lighter or darker than the next: a flash
    single_dark = frame_check.look(mp4_path, exp_fps, int(vstream.get("nb_frames") or 0), _cut_frames(plan, limits["cut_times_s"], exp_fps))

    # 4. Post-render faster-whisper large-v3 + 10ms RMS cut-gap & banned-term check
    rms_db, floor_db = loudness_curve(samples)

    words, seg_list = listening.result()  # raises what went wrong in there
    words = filter_hallucinated_silence_words(words, rms_db, floor_db, frame_ms=10)

    cut_eval = evaluate_sound(samples, words, dur_v, limits)
    not_written = silent_stretches(rms_db, floor_db, words)
    warnings = [f"His voice sounds from {a:.1f}s to {b:.1f}s, and Whisper wrote nothing there: banned words in it would not be found. Listen to it once." for a, b in not_written]
    for warning in warnings:
        print(f"[warn] {warning}", flush=True)

    full_text = " ".join(w["w"] for w in words)
    banned_counts = check_banned_terms_text(full_text, banned_terms)

    # 5. Build 1 labeled preview PNG (up to 12 frames) + safe-area / face-clearance verification
    raw_picks = qa_cfg.get("preview_picks")
    if isinstance(raw_picks, list) and len(raw_picks) >= 1:
        picks = [(float(p[0]), str(p[1])) for p in spread_picks(raw_picks, 12)]
    else:
        picks = _default_preview_picks(plan, dur_v)
    picks = [(max(0.0, min(ts, dur_v - 1.5 / exp_fps)), label) for ts, label in picks]  # the last picture begins before the end

    safe_area_report = evaluate_safe_area(plan, width=exp_w, height=exp_h)
    max_cap_fade = int(qa_cfg.get("max_caption_fade_in_frames", 3))
    caption_opacity_report = evaluate_caption_opacity(
        mp4_path=mp4_path,
        plan=plan,
        width=exp_w,
        height=exp_h,
        max_fade_in_frames=max_cap_fade,
    )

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
    black_ok = len(black_hits) == 0
    freeze_ok = len(freeze_hits) == 0
    cuts_no_clip_ok = cut_eval["all_cuts_no_clip"]
    cuts_dead_air_ok = cut_eval["all_cuts_no_dead_air"]
    silences_ok = cut_eval["all_silences_pass"]
    end_hold_ok = cut_eval["end_hold_pass"]
    banned_ok = all(cnt == 0 for cnt in banned_counts.values())
    safe_area_ok = bool(safe_area_report["passed"])
    caption_opacity_ok = bool(caption_opacity_report["passed"])

    checks = {
        "ffprobe_format_bt709_faststart_sync_gps": "PASS" if format_ok else "FAIL",
        "loudness_lufs_and_true_peak": "PASS" if loudness_ok(lufs, true_peak) else "FAIL",
        "blackdetect_zero": "PASS" if black_ok else "FAIL",
        "single_dark_frames_zero": "PASS" if single_dark["passed"] else "FAIL",
        "cut_flashes_zero": "FAIL" if single_dark.get("flashes") else "PASS",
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
    if caption_opacity_report["enabled"]:
        checks["caption_opacity_pass"] = "PASS" if caption_opacity_ok else "FAIL"
    headline_report = headline_panel.measure_words(mp4_path, plan) if headline_panel.is_enabled(plan) else None
    if headline_report is not None:
        checks["headline_words_drawn_pass"] = "PASS" if headline_report["passed"] else "FAIL"
    card_report = end_card.look_through(mp4_path, {**plan, "width": exp_w, "height": exp_h}, caption_top(plan), int(vstream.get("nb_frames") or 0))
    if card_report["enabled"]:
        checks["end_card_words_drawn_pass"] = "PASS" if card_report["passed"] else "FAIL"
    passed = all(v == "PASS" for v in checks.values())

    # 7. Optional atomic immutable freeze on PASS (chmod 444; never overwrites a conflicting frozen file)
    frozen_path: str | None = None
    if freeze_dir is not None and passed:
        frozen_path = str(freeze_mp4_atomic(mp4_path, freeze_dir, name, expected_sha=sha))

    report = {
        "status": "PASS" if passed else "FAIL",
        "passed": passed,
        "checks": checks,
        "warnings": warnings,
        "voice_without_words_s": not_written,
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
        "single_dark_frames": single_dark,
        "freezedetect_hits": freeze_hits,
        "floor_dbfs": round(floor_db, 1),
        **{key: limits[key] for key in ("min_cut_gap_ms", "max_cut_gap_ms", "max_silence_ms", "min_end_hold_s", "max_end_hold_s")},
        **cut_eval,
        "safe_area": safe_area_report,
        "caption_opacity": caption_opacity_report,
        "headline_words": headline_report,
        "end_card": card_report,
        "banned_term_counts": banned_counts,
        "full_text": full_text,
        "segments": seg_list,
    }

    report_path = out_dir / "qa-report.json"
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    return report
