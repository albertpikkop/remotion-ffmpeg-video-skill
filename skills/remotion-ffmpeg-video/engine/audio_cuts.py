"""Waveform-driven speech detection, pause tightening, timeline remapping, and audio crossfades."""
from __future__ import annotations

import itertools
import math
import subprocess
from pathlib import Path
from typing import Any

import numpy as np

import headline_panel


def extract_mono_f32(media_path: Path, sample_rate: int = 16000) -> np.ndarray:
    """Decode the first audio stream of a media file to mono float32 PCM."""
    raw = subprocess.check_output([
        "ffmpeg", "-v", "error", "-i", str(media_path),
        "-map", "0:a:0", "-vn", "-ac", "1", "-ar", str(sample_rate), "-f", "f32le", "-",
    ])
    return np.frombuffer(raw, dtype=np.float32).copy()


def extract_mono_segment_f32(
    media_path: Path,
    start_s: float,
    dur_s: float,
    sample_rate: int = 48000,
) -> np.ndarray:
    """Extract an exact-length mono float32 PCM slice [start_s, start_s + dur_s], zero-padding edges if needed."""
    target_n = max(1, int(round(dur_s * sample_rate)))
    if dur_s <= 0:
        return np.zeros(target_n, dtype=np.float32)

    pre_pad_s = max(0.0, -start_s)
    read_start_s = max(0.0, start_s)
    read_dur_s = max(0.0, dur_s - pre_pad_s)

    out = np.zeros(target_n, dtype=np.float32)
    if read_dur_s <= 0:
        return out

    raw = subprocess.check_output([
        "ffmpeg", "-v", "error",
        "-ss", f"{read_start_s:.6f}",
        "-t", f"{read_dur_s + 0.05:.6f}",
        "-i", str(media_path),
        "-map", "0:a:0", "-vn", "-ac", "1", "-ar", str(sample_rate), "-f", "f32le", "-",
    ])
    samples = np.frombuffer(raw, dtype=np.float32)
    pre_n = min(target_n, int(round(pre_pad_s * sample_rate)))
    avail = min(target_n - pre_n, len(samples))
    if avail > 0:
        out[pre_n : pre_n + avail] = samples[:avail]
    return out


def compute_rms_db(
    samples_f32: np.ndarray,
    sample_rate: int = 16000,
    frame_ms: int = 10,
) -> tuple[np.ndarray, float]:
    """Compute frame-level RMS envelope in dBFS and a robust 15th-percentile noise floor."""
    step = max(1, int(round(sample_rate * frame_ms / 1000.0)))
    n = len(samples_f32) // step
    if n == 0:
        return np.array([], dtype=np.float32), -60.0
    frames = samples_f32[: n * step].reshape(n, step)
    rms = np.sqrt(np.mean(frames * frames, axis=1) + 1e-12)
    rms_db = (20.0 * np.log10(rms + 1e-12)).astype(np.float32)
    floor_db = float(np.percentile(rms_db, 15))
    return rms_db, floor_db


def detect_speech_mask(
    rms_db: np.ndarray,
    floor_db: float,
    frame_ms: int = 10,
    min_island_ms: int = 50,
    max_bridge_ms: int = 40,
) -> tuple[np.ndarray, float, float]:
    """Detect real speech frames using SNR-adaptive dual-threshold hysteresis.

    A frame cluster must reach `core_thresh_db` (ignoring quiet detached breath inhales or clicks)
    and then expands outward down to `edge_thresh_db` so soft consonant onsets and vowel/consonant
    endings attached to speech are preserved without clipping.
    """
    n = len(rms_db)
    if n == 0:
        return np.zeros(0, dtype=bool), floor_db + 12.0, floor_db + 6.0

    above = rms_db[rms_db >= floor_db + 10.0]
    speech_ref_db = float(np.percentile(above, 80)) if len(above) >= 5 else floor_db + 20.0
    snr = max(0.0, speech_ref_db - floor_db)

    core_thresh_db = floor_db + min(22.0, max(9.5, snr * 0.58))
    edge_thresh_db = floor_db + min(7.5, max(5.0, snr * 0.20))

    mask = rms_db >= core_thresh_db
    for i in range(1, n):
        if mask[i - 1] and rms_db[i] >= edge_thresh_db:
            mask[i] = True
    for i in range(n - 2, -1, -1):
        if mask[i + 1] and rms_db[i] >= edge_thresh_db:
            mask[i] = True

    # Bridge tiny micro-dips (plosive stop closures) inside a word
    bridge_steps = max(0, int(round(max_bridge_ms / frame_ms)))
    if bridge_steps > 0:
        i = 0
        while i < n:
            if not mask[i]:
                j = i
                while j < n and not mask[j]:
                    j += 1
                if i > 0 and j < n and (j - i) <= bridge_steps:
                    mask[i:j] = True
                i = j
            else:
                i += 1

    # Drop isolated sub-speech blips shorter than min_island_ms
    min_steps = max(1, int(round(min_island_ms / frame_ms)))
    i = 0
    while i < n:
        if mask[i]:
            j = i
            while j < n and mask[j]:
                j += 1
            if (j - i) < min_steps:
                mask[i:j] = False
            i = j
        else:
            i += 1

    return mask, round(core_thresh_db, 2), round(edge_thresh_db, 2)


def find_speech_islands(
    mask: np.ndarray,
    frame_ms: int = 10,
    start_s: float = 0.0,
    end_s: float | None = None,
) -> list[tuple[float, float]]:
    """Return contiguous (start_s, end_s) speech spans within [start_s, end_s]."""
    n = len(mask)
    if n == 0:
        return []
    sec_per_step = frame_ms / 1000.0
    i_lo = max(0, int(round(start_s / sec_per_step)))
    i_hi = n if end_s is None else min(n, max(i_lo, int(round(end_s / sec_per_step))))

    islands: list[tuple[float, float]] = []
    i = i_lo
    while i < i_hi:
        if mask[i]:
            j = i
            while j < i_hi and mask[j]:
                j += 1
            islands.append((round(i * sec_per_step, 4), round(j * sec_per_step, 4)))
            i = j
        else:
            i += 1
    return islands


def find_silences_between_speech(
    rms_db: np.ndarray,
    floor_db: float,
    start_s: float = 0.0,
    end_s: float | None = None,
    frame_ms: int = 10,
    min_silence_ms: int = 100,
    speech_mask: np.ndarray | None = None,
) -> list[dict[str, Any]]:
    """Find every continuous quiet gap >= min_silence_ms between speech islands in [start_s, end_s]."""
    mask = speech_mask if speech_mask is not None else detect_speech_mask(rms_db, floor_db, frame_ms=frame_ms)[0]
    islands = find_speech_islands(mask, frame_ms=frame_ms, start_s=start_s, end_s=end_s)
    if len(islands) < 2:
        return []

    silences: list[dict[str, Any]] = []
    for k in range(len(islands) - 1):
        s0 = islands[k][1]
        s1 = islands[k + 1][0]
        dur_ms = int(round((s1 - s0) * 1000.0))
        if dur_ms >= min_silence_ms:
            silences.append({
                "start_s": round(s0, 3),
                "end_s": round(s1, 3),
                "duration_ms": dur_ms,
            })
    return silences


def _free_names(piece_id: str, count: int, taken: set[str]) -> list[str]:
    """Names for the parts of a piece: "p1_a", "p1_b" and so on, without the ones the plan has given to other pieces."""
    letters = (chr(97 + n) if n < 26 else str(n + 1) for n in itertools.count())
    return list(itertools.islice((name for name in (f"{piece_id}_{letter}" for letter in letters) if name not in taken), count))


def tighten_pieces_from_waveform(
    pieces: list[dict[str, Any]],
    rms_db: np.ndarray,
    floor_db: float,
    fps: int,
    config: dict[str, Any] | None = None,
    frame_ms: int = 10,
    source_duration_s: float | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Trim piece edges and split/tighten long intra-piece pauses from the real audio waveform.

    Aims for a natural beat (default 150 ms tail + 70 ms lead = ~220 ms) across every cut and
    every tightened internal pause, without clipping outgoing word endings or incoming onsets.
    The last "beat_ms" of a piece are a pause that is meant (the answer lands after his question): kept as filmed,
    so a small noise in it is not taken for speech and the pause is not cut short.
    A piece that "runs_on" ends exactly where the plan says: a slip was cut out there, in the middle of his sentence.
    """
    cfg = config or {}
    target_tail_s = float(cfg.get("target_tail_ms", 150)) / 1000.0
    target_lead_s = float(cfg.get("target_lead_ms", 70)) / 1000.0
    first_lead_s = float(cfg.get("first_lead_ms", 70)) / 1000.0
    last_tail_s = float(cfg.get("last_tail_ms", 160)) / 1000.0
    max_internal_ms = int(cfg.get("max_internal_silence_ms", 300))
    min_piece_s = float(cfg.get("min_piece_ms", 180)) / 1000.0

    mask, _, _ = detect_speech_mask(rms_db, floor_db, frame_ms=frame_ms)
    total_audio_s = len(rms_db) * (frame_ms / 1000.0)
    max_src_s = source_duration_s if source_duration_s is not None else total_audio_s

    tightened: list[dict[str, Any]] = []
    report: list[dict[str, Any]] = []

    num_pieces = len(pieces)
    planned_ids = {str(p.get("id") or f"p{n + 1}") for n, p in enumerate(pieces)}
    for idx, p in enumerate(pieces):
        pid = str(p.get("id") or f"p{idx + 1}")
        p_start = float(p["start"])
        if "frames" in p and p["frames"] is not None:
            p_end = p_start + int(p["frames"]) / float(fps)
        else:
            p_end = float(p["end"])

        beat_s = float(p.get("beat_ms", 0)) / 1000.0
        islands = find_speech_islands(mask, frame_ms=frame_ms, start_s=p_start, end_s=p_end - beat_s)
        if not islands:
            # Keep non-speech/reaction piece untouched
            kept = dict(p)
            kept["id"] = pid
            tightened.append(kept)
            report.append({
                "source_piece_id": pid,
                "action": "kept_no_speech",
                "orig_range_s": [round(p_start, 3), round(p_end, 3)],
                "sub_pieces": [pid],
            })
            continue

        # Group contiguous speech islands into sub-pieces separated by silences > max_internal_ms
        groups: list[list[tuple[float, float]]] = [[islands[0]]]
        split_silences: list[dict[str, Any]] = []
        for isl in islands[1:]:
            prev_end = groups[-1][-1][1]
            gap_ms = int(round((isl[0] - prev_end) * 1000.0))
            if gap_ms > max_internal_ms:
                split_silences.append({
                    "start_s": round(prev_end, 3),
                    "end_s": round(isl[0], 3),
                    "duration_ms": gap_ms,
                })
                groups.append([isl])
            else:
                groups[-1].append(isl)

        is_first_piece = idx == 0
        is_last_piece = idx == num_pieces - 1
        sub_ids: list[str] = []
        names = _free_names(pid, len(groups), planned_ids)

        for g_idx, grp in enumerate(groups):
            onset = grp[0][0]
            offset = grp[-1][1]

            is_very_first = is_first_piece and g_idx == 0
            is_very_last = is_last_piece and g_idx == len(groups) - 1
            lead_s = first_lead_s if is_very_first else target_lead_s
            tail_s = last_tail_s if is_very_last else target_tail_s
            if g_idx == len(groups) - 1:
                tail_s += beat_s

            # Respect piece boundaries and adjacent split midpoints so sub-pieces never overlap
            lower_bound = p_start if g_idx == 0 else (groups[g_idx - 1][-1][1] + onset) / 2.0
            upper_bound = p_end if g_idx == len(groups) - 1 else (offset + groups[g_idx + 1][0][0]) / 2.0

            new_start = max(lower_bound, onset - lead_s)
            raw_end = min(upper_bound, offset + tail_s)
            if raw_end - new_start < min_piece_s and (upper_bound - lower_bound) >= min_piece_s:
                raw_end = min(upper_bound, new_start + min_piece_s)

            # Frame-align using ceil so we never shave off the outgoing tail cushion
            nframes = max(1, int(math.ceil((raw_end - new_start) * fps)))
            aligned_end = new_start + nframes / float(fps)
            if aligned_end > max_src_s + 1e-4 and nframes > 1:
                nframes = max(1, int(math.floor((max_src_s - new_start) * fps)))
                aligned_end = new_start + nframes / float(fps)

            runs_on = bool(p.get("runs_on")) and g_idx == len(groups) - 1
            if runs_on:  # whole frames up to that very moment; the start gives way, by less than a frame
                nframes = max(1, int(math.floor((p_end - new_start) * fps + 1e-6)))
                new_start, aligned_end = p_end - nframes / float(fps), p_end

            sub_id = pid if len(groups) == 1 else names[g_idx]
            sub_piece = dict(p)
            sub_piece["id"] = sub_id
            sub_piece["start"] = round(new_start, 6)
            sub_piece["end"] = round(aligned_end, 6)
            sub_piece["frames"] = nframes
            if g_idx < len(groups) - 1:
                for asked in ("tail_fade_ms", "beat_ms", "runs_on"):  # meant for the end of the line, not for a pause inside it
                    sub_piece.pop(asked, None)
            tightened.append(sub_piece)
            sub_ids.append(sub_id)

        report.append({
            "source_piece_id": pid,
            "action": "split_and_trimmed" if len(groups) > 1 else "trimmed",
            "orig_range_s": [round(p_start, 3), round(p_end, 3)],
            "internal_pauses_split": split_silences,
            "sub_pieces": sub_ids,
        })

    return tightened, report


def _made_from(piece_id: str, orig_timeline: dict[str, Any], new_timeline: dict[str, Any]) -> list[dict[str, Any]]:
    """What the tightening made out of one piece of the plan: "p4" itself, or "p4_a", "p4_b" and so on."""
    planned = {p["id"] for p in orig_timeline["pieces"]}
    return [p for p in new_timeline["pieces"]
            if p["id"] == piece_id or (p["id"] not in planned and p["id"].rpartition("_")[0] == piece_id)]


def remap_timestamp(
    t_orig: float,
    orig_timeline: dict[str, Any],
    new_timeline: dict[str, Any],
) -> float:
    """Map an output timestamp from an original timeline onto a tightened timeline.

    A moment stays inside its own piece. The pieces may stand in another order than they were recorded, and then the
    piece that is nearest in the recording can be a different one.
    """
    from schema import map_source_to_timeline

    orig_speech_end = orig_timeline["pieces"][-1]["out_end"] if orig_timeline["pieces"] else 0.0
    new_speech_end = new_timeline["pieces"][-1]["out_end"] if new_timeline["pieces"] else 0.0
    new_total = new_timeline["total_seconds"]

    if t_orig >= orig_speech_end - 1e-4:
        return round(min(new_total, max(0.0, new_speech_end + (t_orig - orig_speech_end))), 4)

    piece = next(p for p in orig_timeline["pieces"] if t_orig <= p["out_end"] + 1e-4)
    t_src = piece["src_start"] + max(0.0, t_orig - piece["out_start"])
    own = _made_from(piece["id"], orig_timeline, new_timeline)
    t_new = map_source_to_timeline(t_src, {"pieces": own} if own else new_timeline)
    return round(min(new_total, max(0.0, t_new)), 4)


def remap_plan_to_timeline(
    plan: dict[str, Any],
    orig_timeline: dict[str, Any],
    new_timeline: dict[str, Any],
    tightened_pieces: list[dict[str, Any]],
) -> dict[str, Any]:
    """Return a copy of plan whose pieces and all timeline-indexed overlays match new_timeline."""
    out = dict(plan)
    out["pieces"] = tightened_pieces
    new_total = new_timeline["total_seconds"]
    new_speech_end = new_timeline["pieces"][-1]["out_end"] if new_timeline["pieces"] else 0.0

    def rmap(ts: float) -> float:
        return remap_timestamp(ts, orig_timeline, new_timeline)

    # Remap shots cleanly with contiguous coverage [0, new_total]
    remapped_shots: list[dict[str, Any]] = []
    for s in plan.get("shots") or []:
        ns = dict(s)
        t0 = rmap(float(s["t0"]))
        t1 = rmap(float(s["t1"]))
        if s.get("kind") == "end_hold" and new_timeline["end_hold_frames"] > 0:
            t0 = round(new_speech_end, 4)
            t1 = round(new_total, 4)
        if t1 <= t0 + 0.02:
            continue
        ns["t0"] = t0
        ns["t1"] = t1
        if s.get("hidePipAt") is not None:
            ns["hidePipAt"] = rmap(float(s["hidePipAt"]))
        remapped_shots.append(ns)

    if remapped_shots:
        remapped_shots[0]["t0"] = 0.0
        for i in range(1, len(remapped_shots)):
            remapped_shots[i]["t0"] = remapped_shots[i - 1]["t1"]
        remapped_shots[-1]["t1"] = round(new_total, 4)
        remapped_shots = [s for s in remapped_shots if s["t1"] > s["t0"] + 1e-4]
    out["shots"] = remapped_shots

    # Remap captions
    remapped_caps: list[dict[str, Any]] = []
    for cap in plan.get("captions") or []:
        nc = dict(cap)
        t0 = rmap(float(cap["t0"]))
        t1 = rmap(float(cap["t1"]))
        if t1 <= t0 + 0.04:
            continue
        nc["t0"] = t0
        nc["t1"] = t1
        remapped_caps.append(nc)
    out["captions"] = remapped_caps

    # Remap fact_cards
    remapped_cards: list[dict[str, Any]] = []
    for card in plan.get("fact_cards") or []:
        nc = dict(card)
        t0 = rmap(float(card["t0"]))
        t1 = rmap(float(card["t1"]))
        if t1 <= t0 + 0.04:
            continue
        nc["t0"] = t0
        nc["t1"] = t1
        remapped_cards.append(nc)
    out["fact_cards"] = remapped_cards

    # Remap face_track
    if plan.get("face_track"):
        ft: list[list[float]] = []
        for row in plan["face_track"]:
            nt = rmap(float(row[0]))
            if ft and nt <= ft[-1][0] + 1e-4:
                ft[-1] = [ft[-1][0], float(row[1]), float(row[2])]
            else:
                ft.append([nt, float(row[1]), float(row[2])])
        if ft:
            ft[0][0] = 0.0
        out["face_track"] = ft

    # Remap end_cta
    if isinstance(plan.get("end_cta"), dict):
        ecta = dict(plan["end_cta"])
        if "start_s" in ecta:
            ecta["start_s"] = min(max(0.0, rmap(float(ecta["start_s"]))), max(0.0, new_total - 0.1))
        out["end_cta"] = ecta

    # Remap memory_points items
    if isinstance(plan.get("memory_points"), dict):
        mp = dict(plan["memory_points"])
        if isinstance(mp.get("items"), list):
            mp["items"] = [
                {**dict(it), "t0": min(max(0.0, rmap(float(it["t0"]))), max(0.0, new_total - 0.1))}
                for it in mp["items"]
                if isinstance(it, dict) and "t0" in it
            ]
        out["memory_points"] = mp

    # Remap headline_panel pages, words and squares
    if headline_panel.is_enabled(plan):
        out["headline_panel"] = headline_panel.remap_panel(plan["headline_panel"], rmap, plan.get("shots") or [])

    # Remap qa.preview_picks
    if isinstance(plan.get("qa"), dict):
        qa_copy = dict(plan["qa"])
        if isinstance(qa_copy.get("preview_picks"), list):
            qa_copy["preview_picks"] = [
                [round(min(max(0.1, rmap(float(p[0]))), max(0.1, new_total - 0.1)), 2), str(p[1])]
                for p in qa_copy["preview_picks"]
            ]
        out["qa"] = qa_copy

    return out


TAIL_FADE_GAIN = 0.25  # -12 dB: room noise goes under the next line, it never drops to dead silence


def fade_tail(segment: np.ndarray, fade_samples: int, handle_samples: int) -> np.ndarray:
    """Bring down the room noise left after the last word of a piece. handle_samples: the part that overlaps the next piece."""
    out = np.array(segment, dtype=np.float32)
    end = max(0, len(out) - max(0, handle_samples))
    start = max(0, end - fade_samples)
    if fade_samples <= 0 or start >= end:
        return out
    ease = 0.5 * (1.0 - np.cos(np.linspace(0.0, np.pi, end - start, dtype=np.float32)))
    out[start:end] *= 1.0 - (1.0 - TAIL_FADE_GAIN) * ease
    out[end:] *= TAIL_FADE_GAIN
    return out


def crossfade_pcm_segments(
    segments: list[np.ndarray],
    crossfade_samples: int,
    edge_fade_samples: int = 480,
) -> np.ndarray:
    """Join mono float32 segments with equal-power crossfades across symmetric handles (0-sample drift).

    Segment i (for i > 0) must include `pre_h = crossfade_samples // 2` leading handle samples;
    segment i (for i < len-1) must include `post_h = crossfade_samples - pre_h` trailing handle samples.
    The resulting array length equals the exact sum of nominal segment lengths with zero A/V drift.
    """
    if not segments:
        return np.zeros(0, dtype=np.float32)

    xf = max(0, int(crossfade_samples))
    if len(segments) == 1 or xf == 0:
        joined = np.concatenate([np.asarray(s, dtype=np.float32) for s in segments])
    else:
        total_len = sum(len(s) for s in segments) - xf * (len(segments) - 1)
        joined = np.zeros(max(0, total_len), dtype=np.float32)

        # Equal-power quarter-sine curve keeps uncorrelated room-tone RMS flat across the cut
        angles = np.linspace(0.0, math.pi * 0.5, xf, endpoint=False, dtype=np.float32)
        fade_out = np.cos(angles)
        fade_in = np.sin(angles)

        cursor = 0
        for idx, raw_seg in enumerate(segments):
            seg = np.asarray(raw_seg, dtype=np.float32)
            seg_len = len(seg)
            if idx == 0:
                joined[:seg_len] = seg
                cursor = seg_len
            else:
                ov = min(xf, cursor, seg_len)
                if ov > 0:
                    if ov == xf:
                        fo, fi = fade_out, fade_in
                    else:
                        a = np.linspace(0.0, math.pi * 0.5, ov, endpoint=False, dtype=np.float32)
                        fo, fi = np.cos(a), np.sin(a)
                    joined[cursor - ov : cursor] = joined[cursor - ov : cursor] * fo + seg[:ov] * fi
                rem = seg_len - ov
                if rem > 0:
                    joined[cursor : cursor + rem] = seg[ov:]
                    cursor += rem
        joined = joined[:cursor]

    # Gentle outer edge fades to avoid start/end clicks
    ef = min(max(0, int(edge_fade_samples)), len(joined) // 4)
    if ef > 0:
        ramp = np.linspace(0.0, 1.0, ef, dtype=np.float32)
        joined[:ef] *= ramp
        joined[-ef:] *= ramp[::-1]

    return joined
