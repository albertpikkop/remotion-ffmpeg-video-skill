"""Deterministic A-roll spine builder, B-roll prep, Remotion render, and final bt709 mux."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from audio_cuts import (
    compute_rms_db,
    crossfade_pcm_segments,
    extract_mono_f32,
    extract_mono_segment_f32,
    remap_plan_to_timeline,
    tighten_pieces_from_waveform,
)
from privacy_blur import run_privacy_blur
from remotion_env import prepare_remotion_workspace
from schema import compute_timeline, is_valid_crop_coord, is_valid_slug, map_timeline_to_source, resolve_asset_path


def run_cmd(cmd: list[str], cwd: Path | None = None) -> tuple[str, str]:
    res = subprocess.run(cmd, cwd=str(cwd) if cwd else None, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(
            f"Command failed (exit {res.returncode}): {' '.join(cmd[:12])}\n"
            f"STDERR:\n{res.stderr[-2500:]}\nSTDOUT:\n{res.stdout[-1000:]}"
        )
    return res.stdout, res.stderr


def _parse_fps(rate_str: str | None) -> float:
    if not rate_str or rate_str == "0/0":
        return 30.0
    if "/" in rate_str:
        num, den = rate_str.split("/", 1)
        d = float(den)
        return round(float(num) / d, 3) if d else 30.0
    return round(float(rate_str), 3)


def probe_video(path: Path) -> dict[str, Any]:
    """Probe resolution, upright dimensions, fps, duration, HDR/HLG, GPS tags, and audio metadata."""
    out, _ = run_cmd([
        "ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path),
    ])
    data = json.loads(out)
    streams = data.get("streams", [])
    vstream = next((s for s in streams if s.get("codec_type") == "video"), None)
    astream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if vstream is None:
        raise RuntimeError(f"No video stream found in {path}")

    width = int(vstream["width"])
    height = int(vstream["height"])
    rotation = 0
    for sd in vstream.get("side_data_list") or []:
        if "rotation" in sd:
            rotation = int(round(float(sd["rotation"])))
            break
    if rotation == 0 and "rotate" in (vstream.get("tags") or {}):
        rotation = int(round(float(vstream["tags"]["rotate"])))

    upright_w, upright_h = (height, width) if abs(rotation) in (90, 270) else (width, height)

    color_space = (vstream.get("color_space") or "").lower()
    color_transfer = (vstream.get("color_transfer") or "").lower()
    color_primaries = (vstream.get("color_primaries") or "").lower()
    is_hdr = (
        color_transfer in ("arib-std-b67", "smpte2084")
        or "bt2020" in color_space
        or color_primaries == "bt2020"
    )

    fmt_tags = (data.get("format") or {}).get("tags") or {}
    gps_keys = [
        k for k in fmt_tags.keys()
        if any(tok in k.lower() for tok in ("location", "iso6709", "gps", "latitude", "longitude"))
    ]

    dur = float(vstream.get("duration") or (data.get("format") or {}).get("duration") or 0.0)
    return {
        "path": str(path),
        "width": width,
        "height": height,
        "rotation": rotation,
        "upright_width": upright_w,
        "upright_height": upright_h,
        "fps": _parse_fps(vstream.get("r_frame_rate") or vstream.get("avg_frame_rate")),
        "duration_s": round(dur, 4),
        "codec": vstream.get("codec_name"),
        "pix_fmt": vstream.get("pix_fmt"),
        "color_space": color_space or None,
        "color_transfer": color_transfer or None,
        "color_primaries": color_primaries or None,
        "is_hdr": is_hdr,
        "has_gps": len(gps_keys) > 0,
        "gps_tags": gps_keys,
        "audio": {
            "codec": astream.get("codec_name") if astream else None,
            "sample_rate": int(astream["sample_rate"]) if astream and astream.get("sample_rate") else None,
            "channels": int(astream["channels"]) if astream and astream.get("channels") else None,
        },
    }


def _find_quiet_room_tone_window(raw_path: Path, dur_s: float, win_s: float = 0.24) -> tuple[float, float]:
    """Find the quietest contiguous room-tone slice in raw audio using a 10ms RMS envelope."""
    import numpy as np

    raw_bytes = subprocess.check_output([
        "ffmpeg", "-v", "error", "-i", str(raw_path),
        "-map", "0:a:0", "-vn", "-ac", "1", "-ar", "16000", "-f", "f32le", "-",
    ])
    x = np.frombuffer(raw_bytes, dtype=np.float32)
    step = 160  # 10ms
    n = len(x) // step
    if n < 30:
        return (0.0, min(win_s, max(0.05, dur_s)))
    rms = np.sqrt(np.mean(x[: n * step].reshape(n, step) ** 2, axis=1) + 1e-12)
    win_steps = max(10, int(round(win_s * 100)))
    # Exclude first/last 0.15s edge clicks
    lo = min(15, n // 4)
    hi = max(lo + win_steps + 1, n - 15)
    best_i = lo
    best_val = float("inf")
    for i in range(lo, hi - win_steps):
        val = float(np.max(rms[i : i + win_steps]))
        if val < best_val:
            best_val = val
            best_i = i
    t0 = round(best_i / 100.0, 3)
    t1 = round((best_i + win_steps) / 100.0, 3)
    return (t0, t1)


def _build_aroll_vf(
    width: int,
    height: int,
    fps: int,
    is_hdr: bool,
    crop: dict[str, Any] | None,
    unsharp: bool,
    grade: dict[str, Any],
) -> str:
    filters: list[str] = []
    if is_hdr:
        filters.append("colorspace=all=bt709:iall=bt2020:fast=0")
    if crop is not None:
        if not is_valid_crop_coord(crop.get("x")) or not is_valid_crop_coord(crop.get("y")):
            raise ValueError(f"Disallowed FFmpeg crop coordinate expression: {crop!r}")
        cx = str(crop["x"]).strip()
        cy = str(crop["y"]).strip()
        cw = int(crop["w"])
        ch = int(crop["h"])
        if cw <= 0 or ch <= 0:
            raise ValueError(f"Invalid crop size: {cw}x{ch}")
        x_expr = f"'{cx}'" if not cx.lstrip("-").isdigit() else cx
        y_expr = f"'{cy}'" if not cy.lstrip("-").isdigit() else cy
        filters.append(f"crop={cw}:{ch}:{x_expr}:{y_expr}")
        filters.append(f"scale={width}:{height}:flags=lanczos")
    else:
        filters.append(
            f"scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos,crop={width}:{height}"
        )
    if unsharp:
        filters.append("unsharp=5:5:0.45:5:5:0.0")
    contrast = float(grade.get("contrast", 1.06))
    saturation = float(grade.get("saturation", 1.08))
    gamma = float(grade.get("gamma", 0.95))
    if abs(contrast - 1.0) > 1e-3 or abs(saturation - 1.0) > 1e-3 or abs(gamma - 1.0) > 1e-3:
        filters.append(f"eq=contrast={contrast:.3f}:saturation={saturation:.3f}:gamma={gamma:.3f}")
    filters.append(f"setsar=1,format=yuv420p,fps={fps}")
    return ",".join(filters)


def _prepare_broll_clip(
    src: Path,
    dst: Path,
    speed: float,
    width: int,
    height: int,
    fps: int,
    start_s: float | None = None,
    max_in_s: float | None = None,
    focus_x: float = 0.5,
    focus_y: float = 0.5,
) -> None:
    info = probe_video(src)
    fx = max(0.0, min(1.0, float(focus_x)))
    fy = max(0.0, min(1.0, float(focus_y)))
    vf_parts: list[str] = []
    if info["is_hdr"]:
        vf_parts.append("colorspace=all=bt709:iall=bt2020:fast=0")
    vf_parts.extend([
        f"setpts=PTS/{speed:.4f}",
        f"fps={fps}",
        f"scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos",
        f"crop={width}:{height}:(iw-{width})*{fx:.4f}:(ih-{height})*{fy:.4f}",
        "setsar=1",
        "format=yuv420p",
    ])
    cmd = ["ffmpeg", "-v", "error", "-y"]
    if start_s is not None and start_s > 0:
        cmd += ["-ss", f"{start_s:.4f}"]
    if max_in_s is not None and max_in_s > 0:
        cmd += ["-t", f"{max_in_s:.4f}"]
    cmd += [
        "-i", str(src), "-an",
        "-vf", ",".join(vf_parts),
        "-c:v", "libx264", "-preset", "fast", "-crf", "14",
        "-pix_fmt", "yuv420p",
        "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709",
        "-map_metadata", "-1",
        "-movflags", "+faststart",
        str(dst),
    ]
    run_cmd(cmd)


def build_and_render(
    plan: dict[str, Any],
    plan_dir: Path,
    workdir: Path,
    assets_dir: Path | None = None,
    concurrency: int = 2,
    crf: int = 18,
    preview_only: bool = False,
) -> dict[str, Any]:
    """Execute the full deterministic render pipeline from validated edit-plan.json."""
    workdir = workdir.resolve()
    work = workdir / "work"
    work.mkdir(parents=True, exist_ok=True)

    reel_dir = prepare_remotion_workspace(workdir)
    public_dir = reel_dir / "public"
    clips_dir = public_dir / "clips"
    clips_dir.mkdir(parents=True, exist_ok=True)

    fps = int(plan.get("fps", 30))
    width = int(plan.get("width", 1080))
    height = int(plan.get("height", 1920))
    name = str(plan["name"])
    if not is_valid_slug(name):
        raise ValueError(f"Invalid plan name slug: {name!r}")

    src_cfg = plan["source"]
    raw_path = resolve_asset_path(str(src_cfg["path"]), plan_dir, assets_dir)
    src_info = probe_video(raw_path)

    hdr_mode = src_cfg.get("hdr", "auto")
    is_hdr = src_info["is_hdr"] if hdr_mode == "auto" else bool(hdr_mode)
    grade = src_cfg.get("color_grade") or {}
    audio_cfg = src_cfg.get("audio_polish") or {}
    pt_cfg = src_cfg.get("pause_tightening") or plan.get("pause_tightening") or {}

    orig_timeline = compute_timeline(plan)
    effective_plan = plan
    pause_tightening_report: list[dict[str, Any]] = []
    if isinstance(pt_cfg, dict) and pt_cfg.get("enabled", False):
        src_16k = extract_mono_f32(raw_path, sample_rate=16000)
        rms_db, floor_db = compute_rms_db(src_16k, sample_rate=16000, frame_ms=10)
        tightened_pieces, pause_tightening_report = tighten_pieces_from_waveform(
            pieces=plan["pieces"],
            rms_db=rms_db,
            floor_db=floor_db,
            fps=fps,
            config=pt_cfg,
            source_duration_s=src_info["duration_s"],
        )
        tight_plan_tmp = dict(plan)
        tight_plan_tmp["pieces"] = tightened_pieces
        timeline = compute_timeline(tight_plan_tmp)
        effective_plan = remap_plan_to_timeline(plan, orig_timeline, timeline, tightened_pieces)
        saved_s = round(orig_timeline["total_seconds"] - timeline["total_seconds"], 3)
        splits = sum(len(r.get("internal_pauses_split") or []) for r in pause_tightening_report)
        print(
            f"[pause-tighten] {len(plan['pieces'])} -> {len(tightened_pieces)} pieces "
            f"({splits} internal pause splits, trimmed {saved_s:.3f}s dead air)",
            flush=True,
        )
    else:
        timeline = orig_timeline

    total_frames = timeline["total_frames"]
    total_s = timeline["total_seconds"]
    end_hold_frames = timeline["end_hold_frames"]
    tail_dur = end_hold_frames / fps

    print(
        f"[spine] Building {name}: {len(timeline['pieces'])} pieces, {total_frames}f ({total_s:.3f}s) "
        f"@ {fps}fps | HDR->SDR={is_hdr}",
        flush=True,
    )

    import numpy as np

    sr_audio = 48000
    xfade_ms = float(audio_cfg.get("crossfade_ms", 20.0))
    xfade_samples = int(round(max(0.0, min(60.0, xfade_ms)) * (sr_audio / 1000.0)))
    pre_h_samples = xfade_samples // 2
    post_h_samples = xfade_samples - pre_h_samples
    pre_h_s = pre_h_samples / float(sr_audio)
    post_h_s = post_h_samples / float(sr_audio)

    vlist: list[str] = []
    audio_segments: list[np.ndarray] = []

    seen_pids: set[str] = set()
    num_pieces = len(timeline["pieces"])
    for idx, p in enumerate(timeline["pieces"]):
        if not is_valid_slug(p["id"]) or p["id"] in seen_pids:
            raise ValueError(f"Invalid or duplicate piece id: {p['id']!r}")
        seen_pids.add(p["id"])
        dur = p["frames"] / fps
        vout = work / f"{p['id']}_v.mp4"
        vf = _build_aroll_vf(
            width=width,
            height=height,
            fps=fps,
            is_hdr=is_hdr,
            crop=p.get("crop"),
            unsharp=p.get("unsharp", False),
            grade=grade,
        )

        # Piece-by-piece ffmpeg (-ss/-to BEFORE -i for frame-accurate fast seek)
        run_cmd([
            "ffmpeg", "-v", "error", "-y",
            "-ss", f"{p['src_start']:.6f}",
            "-to", f"{p['src_end'] + 0.15:.6f}",
            "-i", str(raw_path),
            "-map", "0:v:0", "-an",
            "-vf", vf,
            "-frames:v", str(p["frames"]),
            "-c:v", "libx264", "-preset", "fast", "-crf", "12",
            "-pix_fmt", "yuv420p",
            "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709",
            "-map_metadata", "-1",
            str(vout),
        ])
        nf_out, _ = run_cmd([
            "ffprobe", "-v", "error", "-count_frames", "-select_streams", "v:0",
            "-show_entries", "stream=nb_read_frames", "-of", "csv=p=0", str(vout),
        ])
        nf = int(nf_out.strip().rstrip(","))
        if nf != p["frames"]:
            raise RuntimeError(f"Piece {p['id']} frame count mismatch: got {nf}, expected {p['frames']}")
        vlist.append(f"file '{vout.name}'")

        # Extract audio with symmetric crossfade handles (0-sample A/V drift across joins)
        has_prev = idx > 0
        has_next = (idx < num_pieces - 1) or (end_hold_frames > 0)
        seg_pre_s = pre_h_s if has_prev else 0.0
        seg_post_s = post_h_s if has_next else 0.0
        nom_samples = int(round(dur * sr_audio))
        want_samples = nom_samples + (pre_h_samples if has_prev else 0) + (post_h_samples if has_next else 0)
        seg_pcm = extract_mono_segment_f32(
            raw_path,
            start_s=p["src_start"] - seg_pre_s,
            dur_s=want_samples / float(sr_audio),
            sample_rate=sr_audio,
        )
        if len(seg_pcm) < want_samples:
            seg_pcm = np.pad(seg_pcm, (0, want_samples - len(seg_pcm)))
        else:
            seg_pcm = seg_pcm[:want_samples]
        audio_segments.append(seg_pcm)
        print(f"  piece {p['id']}: {p['src_start']:.3f}..{p['src_end']:.3f}s ({p['frames']}f)", flush=True)

    # Room-tone end hold (with leading crossfade handle into final speech piece)
    if end_hold_frames > 0:
        rt_win = src_cfg.get("room_tone_window")
        if isinstance(rt_win, (list, tuple)) and len(rt_win) == 2 and float(rt_win[1]) > float(rt_win[0]):
            rt0, rt1 = float(rt_win[0]), float(rt_win[1])
        else:
            rt0, rt1 = _find_quiet_room_tone_window(raw_path, src_info["duration_s"])
            print(f"  auto room-tone window: {rt0:.3f}..{rt1:.3f}s", flush=True)

        tail_with_handle = tail_dur + (pre_h_s if num_pieces > 0 else 0.0)
        seg_len = max(0.08, rt1 - rt0)
        loop_samples = max(1024, int(round(seg_len * sr_audio)))
        loop_count = max(2, int(tail_with_handle / seg_len) + 3)
        fade_out_d = min(0.5, tail_dur * 0.6)
        tail_wav = work / "tail_a.wav"
        run_cmd([
            "ffmpeg", "-v", "error", "-y",
            "-ss", f"{rt0:.4f}", "-to", f"{rt1:.4f}", "-i", str(raw_path),
            "-map", "0:a:0", "-vn",
            "-af", (
                f"aloop=loop={loop_count}:size={loop_samples},atrim=0:{tail_with_handle:.6f},"
                f"afade=t=out:st={max(0.0, tail_with_handle - fade_out_d):.6f}:d={fade_out_d:.4f}"
            ),
            "-ar", str(sr_audio), "-ac", "1", "-c:a", "pcm_s24le",
            str(tail_wav),
        ])
        tail_want = int(round(tail_dur * sr_audio)) + (pre_h_samples if num_pieces > 0 else 0)
        tail_pcm = extract_mono_f32(tail_wav, sample_rate=sr_audio)
        if len(tail_pcm) < tail_want:
            tail_pcm = np.pad(tail_pcm, (0, tail_want - len(tail_pcm)))
        else:
            tail_pcm = tail_pcm[:tail_want]
        audio_segments.append(tail_pcm)

    # Concat video spine
    (work / "vlist.txt").write_text("\n".join(vlist) + "\n", encoding="utf-8")
    pblur_cfg = plan.get("privacy_blur") or {}
    use_pblur = bool(pblur_cfg.get("enabled", False))
    spine_pre_blur = work / "spine_unblurred.mp4" if use_pblur else public_dir / "spine.mp4"

    concat_vf = (
        f"tpad=stop_mode=clone:stop_duration={tail_dur + 0.1:.3f},fps={fps}"
        if end_hold_frames > 0
        else f"fps={fps}"
    )
    run_cmd([
        "ffmpeg", "-v", "error", "-y",
        "-f", "concat", "-safe", "0", "-i", str(work / "vlist.txt"),
        "-vf", concat_vf,
        "-frames:v", str(total_frames),
        "-c:v", "libx264", "-preset", "medium", "-crf", "12",
        "-pix_fmt", "yuv420p",
        "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709",
        "-map_metadata", "-1",
        "-movflags", "+faststart",
        str(spine_pre_blur),
    ])

    # Optional Apple Vision person-matte privacy blur strictly behind person
    spine_final = public_dir / "spine.mp4"
    if use_pblur:
        run_privacy_blur(
            src_mp4=spine_pre_blur,
            dst_mp4=spine_final,
            work_dir=work,
            config=pblur_cfg,
            width=width,
            height=height,
            fps=fps,
        )

    # Join dry audio with centered equal-power crossfades + voice polish + two-pass -14.0 LUFS loudnorm
    joined_pcm = crossfade_pcm_segments(
        audio_segments,
        crossfade_samples=xfade_samples,
        edge_fade_samples=int(round(0.010 * sr_audio)),
    )
    target_total_samples = int(round(total_s * sr_audio))
    if len(joined_pcm) < target_total_samples:
        joined_pcm = np.pad(joined_pcm, (0, target_total_samples - len(joined_pcm)))
    else:
        joined_pcm = joined_pcm[:target_total_samples]

    dry_wav = work / "dry_spine.wav"
    proc = subprocess.run(
        [
            "ffmpeg", "-v", "error", "-y",
            "-f", "f32le", "-ar", str(sr_audio), "-ac", "1", "-i", "pipe:0",
            "-c:a", "pcm_s24le", str(dry_wav),
        ],
        input=joined_pcm.astype(np.float32).tobytes(),
        capture_output=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Failed writing crossfaded dry_spine.wav:\n{proc.stderr.decode('utf-8', 'ignore')[-2000:]}")

    ch_wav = work / "ch_spine.wav"
    if audio_cfg.get("enabled", True):
        ch_filter = (
            "highpass=f=85,"
            "afftdn=nr=7:nf=-44:tn=1,"
            "equalizer=f=240:t=q:w=1.2:g=-1.5,"
            "equalizer=f=3600:t=q:w=1.4:g=1.8,"
            "acompressor=threshold=-22dB:ratio=2.3:attack=8:release=140:makeup=2.2,"
            "alimiter=limit=0.82:attack=3:release=60:level=false"
        )
        run_cmd(["ffmpeg", "-v", "error", "-y", "-i", str(dry_wav), "-af", ch_filter, "-ar", "48000", "-c:a", "pcm_s24le", str(ch_wav)])
    else:
        ch_wav = dry_wav

    target_i = float(audio_cfg.get("target_lufs", -14.0))
    target_tp = float(audio_cfg.get("true_peak_db", -1.5))
    target_lra = float(audio_cfg.get("lra", 9.0))
    ln = f"loudnorm=I={target_i}:TP={target_tp}:LRA={target_lra}"
    _, ln_err = run_cmd(["ffmpeg", "-hide_banner", "-nostats", "-i", str(ch_wav), "-af", ln + ":print_format=json", "-f", "null", "-"])
    m = json.loads(ln_err[ln_err.rindex("{") : ln_err.rindex("}") + 1])

    fade_out_end = min(0.5, max(0.05, tail_dur * 0.6)) if end_hold_frames > 0 else 0.05
    second_af = (
        f"{ln}:measured_I={m['input_i']}:measured_TP={m['input_tp']}:measured_LRA={m['input_lra']}"
        f":measured_thresh={m['input_thresh']}:offset={m['target_offset']}:linear=true,"
        f"aresample=48000,atrim=0:{total_s:.6f},afade=t=out:st={max(0.0, total_s - fade_out_end):.6f}:d={fade_out_end:.4f}"
    )
    final_wav = work / "final_audio.wav"
    run_cmd(["ffmpeg", "-v", "error", "-y", "-i", str(ch_wav), "-af", second_af, "-ar", "48000", "-ac", "2", "-c:a", "pcm_s24le", str(final_wav)])

    _, eb_err = run_cmd(["ffmpeg", "-hide_banner", "-nostats", "-i", str(final_wav), "-af", "ebur128=peak=true", "-f", "null", "-"])
    eb_tail = eb_err[eb_err.rindex("Summary:") :]
    integrated_lufs = float(re.search(r"I:\s+(-?[\d.]+) LUFS", eb_tail).group(1))
    true_peak_dbfs = float(re.search(r"Peak:\s+(-?[\d.]+) dBFS", eb_tail).group(1))
    print(f"[audio] Normalized: {integrated_lufs:.1f} LUFS, TP {true_peak_dbfs:.1f} dBFS", flush=True)

    # Prep referenced B-roll clips
    seen_bids: set[str] = set()
    for b in plan.get("broll") or []:
        bid = str(b["id"])
        if not is_valid_slug(bid) or bid in seen_bids:
            raise ValueError(f"Invalid or duplicate broll id: {bid!r}")
        seen_bids.add(bid)
        bsrc = resolve_asset_path(str(b["path"]), plan_dir, assets_dir)
        bdst = clips_dir / f"{bid}.mp4"
        spd = float(b.get("speed", 0.7))
        _prepare_broll_clip(
            src=bsrc,
            dst=bdst,
            speed=spd,
            width=width,
            height=height,
            fps=fps,
            start_s=float(b["start_s"]) if b.get("start_s") is not None else None,
            max_in_s=float(b["max_in_s"]) if b.get("max_in_s") is not None else None,
            focus_x=float(b.get("focus_x", 0.5)),
            focus_y=float(b.get("focus_y", 0.5)),
        )
        print(f"[broll] Prepped {bid}.mp4 ({spd}x -> {fps}fps)", flush=True)

    # Optional: auto-extract ungraded raw clip for any raw_vs_edited_wipe shot
    shots_for_props: list[dict[str, Any]] = []
    for idx, s in enumerate(effective_plan["shots"]):
        sc = dict(s)
        if sc.get("kind") == "raw_vs_edited_wipe" and not sc.get("rawClip"):
            raw_clip_name = f"raw_wipe_{idx}"
            raw_clip_dst = clips_dir / f"{raw_clip_name}.mp4"
            src_t0 = map_timeline_to_source(float(sc["t0"]), timeline)
            dur_w = float(sc["t1"]) - float(sc["t0"])
            vf_raw = _build_aroll_vf(
                width=width,
                height=height,
                fps=fps,
                is_hdr=is_hdr,
                crop=None,
                unsharp=False,
                grade={"contrast": 1.0, "saturation": 1.0, "gamma": 1.0},
            )
            run_cmd([
                "ffmpeg", "-v", "error", "-y",
                "-ss", f"{src_t0:.4f}", "-t", f"{dur_w + 0.15:.4f}",
                "-i", str(raw_path), "-map", "0:v:0", "-an",
                "-vf", vf_raw,
                "-frames:v", str(max(1, int(round(dur_w * fps)))),
                "-c:v", "libx264", "-preset", "fast", "-crf", "14",
                "-pix_fmt", "yuv420p",
                "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709",
                "-map_metadata", "-1",
                str(raw_clip_dst),
            ])
            sc["rawClip"] = raw_clip_name
        shots_for_props.append(sc)

    # Copy optional brand_logo and end_cta logo assets into Remotion public/
    brand_logo_props: dict[str, Any] | None = None
    brand_logo_cfg = effective_plan.get("brand_logo")
    if isinstance(brand_logo_cfg, dict) and brand_logo_cfg.get("enabled", False):
        logo_src = resolve_asset_path(str(brand_logo_cfg["path"]), plan_dir, assets_dir)
        ext = logo_src.suffix.lower() or ".png"
        logo_name = f"brand-logo{ext}"
        shutil.copy2(logo_src, public_dir / logo_name)
        brand_logo_props = {
            "enabled": True,
            "file": logo_name,
            "position": str(brand_logo_cfg.get("position", "top_left")),
            "width": int(brand_logo_cfg.get("width", 220)),
            "top": int(brand_logo_cfg.get("top", 120)),
            "marginX": int(brand_logo_cfg.get("margin_x", 44)),
            "opacity": float(brand_logo_cfg.get("opacity", 0.96)),
            "borderRadius": int(brand_logo_cfg.get("border_radius", 0)),
        }

    end_cta_props: dict[str, Any] | None = None
    end_cta_cfg = effective_plan.get("end_cta")
    end_card_start_s: float | None = None
    if isinstance(end_cta_cfg, dict) and end_cta_cfg.get("enabled", True):
        end_cta_props = dict(end_cta_cfg)
        end_cta_props["mode"] = str(end_cta_cfg.get("mode", "top_card"))
        for snake_k, camel_k in (
            ("logo_width", "logoWidth"),
            ("bg_color", "bgColor"),
            ("text_color", "textColor"),
            ("accent_color", "accentColor"),
        ):
            if snake_k in end_cta_cfg and camel_k not in end_cta_props:
                end_cta_props[camel_k] = end_cta_cfg[snake_k]
        if end_cta_cfg.get("logo_path"):
            cta_logo_src = resolve_asset_path(str(end_cta_cfg["logo_path"]), plan_dir, assets_dir)
            cta_ext = cta_logo_src.suffix.lower() or ".png"
            cta_logo_name = f"end-cta-logo{cta_ext}"
            shutil.copy2(cta_logo_src, public_dir / cta_logo_name)
            end_cta_props["logoFile"] = cta_logo_name
        elif brand_logo_props is not None:
            end_cta_props["logoFile"] = brand_logo_props["file"]
        if end_cta_props["mode"] == "end_card":
            end_card_start_s = float(end_cta_props["start_s"])

    memory_points_props: dict[str, Any] | None = None
    mp_cfg = effective_plan.get("memory_points")
    if isinstance(mp_cfg, dict) and mp_cfg.get("enabled", False):
        mp_layout = str(mp_cfg.get("layout", "top_band"))
        default_top = 90 if mp_layout == "top_band" else (166 if mp_layout == "overlay_plain" else 220)
        default_muted = 0.84 if mp_layout == "overlay_plain" else 0.58
        memory_points_props = {
            "enabled": True,
            "layout": mp_layout,
            "bandHeight": int(mp_cfg.get("band_height", 468)),
            "videoShiftY": int(mp_cfg.get("video_shift_y", 280)),
            "top": int(mp_cfg.get("top", default_top)),
            "side": str(mp_cfg.get("side", "left")),
            "width": int(mp_cfg.get("width", 360)),
            "marginX": int(mp_cfg.get("margin_x", 44)),
            "rightSafeMargin": int(mp_cfg.get("right_safe_margin", 140)),
            "fontSize": int(mp_cfg.get("font_size", 35 if mp_layout == "top_band" else 28)),
            "lineHeight": int(mp_cfg.get("line_height", 36)),
            "bulletStyle": str(mp_cfg.get("bullet_style", "number")),
            "accentNumbers": bool(mp_cfg.get("accent_numbers", False)),
            "mutedOpacity": float(mp_cfg.get("muted_opacity", default_muted)),
            "bgColor": str(mp_cfg.get("bg_color", "#FAF1E4")),
            "textColor": str(mp_cfg.get("text_color", "#FAF1E4" if mp_layout == "overlay_plain" else "#0E1014")),
            "accentColor": str(mp_cfg.get("accent_color", "#E78B2F")),
            "items": [
                {"t0": float(it["t0"]), "text": str(it["text"])}
                for it in (mp_cfg.get("items") or [])
            ],
        }

    # Save timeline_map.json
    timeline_map = {
        **timeline,
        "name": name,
        "source": src_info,
        "overlay_mode": effective_plan.get("overlay_mode", "standard"),
        "brand_logo_enabled": brand_logo_props is not None,
        "memory_points_enabled": memory_points_props is not None,
        "memory_points_layout": memory_points_props["layout"] if memory_points_props else None,
        "end_card_start_s": end_card_start_s,
        "privacy_blur_enabled": use_pblur,
        "audio_crossfade_ms": round(xfade_samples / (sr_audio / 1000.0), 2),
        "pause_tightening": pause_tightening_report,
        "audio": {"integrated_lufs": integrated_lufs, "true_peak_dbfs": true_peak_dbfs},
    }
    tmap_path = work / "timeline_map.json"
    tmap_path.write_text(json.dumps(timeline_map, indent=2), encoding="utf-8")

    qa_sa = (effective_plan.get("qa") or {}).get("safe_area") or {}
    caption_right_margin = (
        int(qa_sa.get("right_px", 130)) + 8
        if isinstance(qa_sa, dict) and qa_sa.get("enabled", False)
        else 40
    )

    # Build Remotion inputProps JSON
    reel_props = {
        "fps": fps,
        "width": width,
        "height": height,
        "durationInFrames": total_frames,
        "spineFile": "spine.mp4",
        "overlayMode": effective_plan.get("overlay_mode", "standard"),
        "brandLogo": brand_logo_props,
        "memoryPoints": memory_points_props,
        "captionY": int(effective_plan.get("caption_y", 1255)),
        "captionScale": float(effective_plan.get("caption_scale", 1.0)),
        "captionStyle": str(effective_plan.get("caption_style", "pill")),
        "captionEmphasisScale": float(effective_plan.get("caption_emphasis_scale", 1.0)),
        "captionAnimation": str(effective_plan.get("caption_animation", "pop")),
        "captionWeight": int(effective_plan.get("caption_weight", 900)),
        "captionRightMargin": caption_right_margin,
        "faceTrack": effective_plan.get("face_track") or [[0.0, width / 2.0, height * 0.44]],
        "shots": shots_for_props,
        "factCards": effective_plan.get("fact_cards") or [],
        "captions": effective_plan.get("captions") or [],
        "endCta": end_cta_props,
        "theme": effective_plan.get("theme") or None,
    }
    props_path = work / "reel_props.json"
    props_path.write_text(json.dumps(reel_props, indent=2, ensure_ascii=False), encoding="utf-8")

    # Render via locked Remotion composition
    remotion_bin = reel_dir / "node_modules" / ".bin" / "remotion"
    if preview_only:
        return {
            "final_mp4": None,
            "reel_dir": reel_dir,
            "remotion_bin": remotion_bin,
            "timeline_map_path": tmap_path,
            "reel_props_path": props_path,
            "timeline_map": timeline_map,
            "effective_plan": effective_plan,
        }

    video_only = work / "video_only.mp4"
    print(f"[remotion] Rendering {total_frames} frames (concurrency={concurrency})...", flush=True)
    run_cmd(
        [
            str(remotion_bin), "render", "src/index.ts", "Reel", str(video_only),
            f"--props={props_path}",
            f"--concurrency={concurrency}",
            "--crf=14",
            "--pixel-format=yuv420p",
        ],
        cwd=reel_dir,
    )

    # Final mux: crisp TV-range bt709 H.264 High + 192k AAC + faststart + stripped metadata/GPS
    final_mp4 = work / f"{name}-final.mp4"
    print(f"[mux] Muxing final bt709 MP4 -> {final_mp4.name}...", flush=True)
    run_cmd([
        "ffmpeg", "-v", "error", "-y",
        "-i", str(video_only),
        "-i", str(final_wav),
        "-map", "0:v:0", "-map", "1:a:0",
        "-vf", "scale=in_range=full:out_range=tv,format=yuv420p",
        "-c:v", "libx264", "-preset", "medium", "-crf", str(crf),
        "-profile:v", "high", "-pix_fmt", "yuv420p",
        "-color_range", "tv",
        "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709",
        "-x264-params", "colorprim=bt709:transfer=bt709:colormatrix=bt709",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
        "-shortest",
        "-map_metadata", "-1",
        "-movflags", "+faststart",
        str(final_mp4),
    ])

    return {
        "final_mp4": final_mp4,
        "timeline_map_path": tmap_path,
        "reel_props_path": props_path,
        "timeline_map": timeline_map,
        "effective_plan": effective_plan,
    }
