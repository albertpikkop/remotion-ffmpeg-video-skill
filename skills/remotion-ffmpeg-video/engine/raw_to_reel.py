#!/usr/bin/env python3
"""Raw-to-Reel Engine: reusable JSON-driven video reel CLI (zero custom TSX/Python per reel).

Subcommands:
  probe-transcribe  Inspect raw video + Whisper large-v3 + 10ms RMS -> intake.json + intake-grid.png
  validate-plan     Fail-fast schema, asset, timing, safe-zone & banned-term validation (< 1s)
  render            Deterministic A-roll spine + optional privacy blur + B-roll + Remotion + QA + freeze
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

ENGINE_DIR = Path(__file__).resolve().parent


def _ensure_venv_if_needed(subcommand: str) -> None:
    """Auto re-exec under a configured local Python venv if heavy deps are missing."""
    if subcommand == "validate-plan":
        return
    if os.environ.get("_RAW_TO_REEL_REEXEC") == "1":
        return
    try:
        import faster_whisper  # noqa: F401
        import numpy  # noqa: F401
        from PIL import Image  # noqa: F401
        return
    except ImportError:
        pass

    candidates: list[Path] = []
    env_py = os.environ.get("RAW_TO_REEL_PYTHON")
    if env_py:
        candidates.append(Path(env_py).expanduser())
    candidates.extend([
        ENGINE_DIR / ".venv" / "bin" / "python",
        ENGINE_DIR / "venv" / "bin" / "python",
        ENGINE_DIR / ".cache" / "venv" / "bin" / "python",
        Path.home() / ".cache" / "raw-to-reel" / "venv" / "bin" / "python",
    ])

    cur = Path(sys.executable).resolve()
    for venv_py in candidates:
        if venv_py.exists() and venv_py.resolve() != cur:
            env = dict(os.environ)
            env["_RAW_TO_REEL_REEXEC"] = "1"
            os.execve(str(venv_py), [str(venv_py), *sys.argv], env)

    print(
        "ERROR: faster-whisper, numpy, and Pillow are required for this command.\n"
        "Run raw_to_reel.py with your Python venv (e.g. /path/to/venv/bin/python raw_to_reel.py ...)\n"
        "or set RAW_TO_REEL_PYTHON=/path/to/venv/bin/python.",
        file=sys.stderr,
    )
    raise SystemExit(2)


def _detect_cut_candidates(
    words: list[dict[str, Any]],
    rms_db: Any,
    floor_db: float,
    min_gap_ms: int = 150,
) -> list[dict[str, Any]]:
    """Find natural silence cut candidates >= min_gap_ms from Whisper word gaps + 10ms RMS."""
    candidates: list[dict[str, Any]] = []
    for i in range(len(words) - 1):
        w_prev = words[i]
        w_next = words[i + 1]
        gap_s = float(w_next["s"]) - float(w_prev["e"])
        gap_ms = int(round(gap_s * 1000))
        if gap_ms >= min_gap_ms:
            i0 = max(0, int(float(w_prev["e"]) * 100))
            i1 = min(len(rms_db), max(i0 + 1, int(float(w_next["s"]) * 100)))
            quiet_steps = int((rms_db[i0:i1] < floor_db + 8.0).sum()) if len(rms_db) > 0 else 0
            # Safe cut point: at least 165ms after prev word end (or 60% into gap if longer)
            safe_cut = round(min(float(w_next["s"]) - 0.02, max(float(w_prev["e"]) + 0.165, float(w_prev["e"]) + gap_s * 0.6)), 3)
            candidates.append({
                "after_word": w_prev["w"],
                "before_word": w_next["w"],
                "gap_start_s": round(float(w_prev["e"]), 3),
                "gap_end_s": round(float(w_next["s"]), 3),
                "gap_ms": gap_ms,
                "acoustic_quiet_ms": quiet_steps * 10,
                "safe_cut_s": safe_cut,
            })
    return candidates


def _build_intake_grid(
    input_path: Path, dur_s: float, out_png: Path, tmp_dir: Path, num_frames: int = 9, is_hdr: bool = False
) -> Path:
    """Build 1 single 6-9 frame intake grid PNG with timestamp labels and subtle 200px ruler ticks."""
    from PIL import Image, ImageDraw, ImageFont

    font_bold = ENGINE_DIR / "template" / "public" / "fonts" / "Inter-Bold.ttf"
    font_black = ENGINE_DIR / "template" / "public" / "fonts" / "Inter-Black.ttf"

    n = max(6, min(9, int(num_frames)))
    cols = 3
    rows = (n + cols - 1) // cols
    tile_w, tile_h = 360, 640
    pad = 20
    header_h = 74
    label_h = 44
    W = pad * (cols + 1) + tile_w * cols
    H = header_h + pad * rows + (tile_h + label_h) * rows + pad

    canvas = Image.new("RGB", (W, H), (18, 20, 24))
    draw = ImageDraw.Draw(canvas)
    f_head = ImageFont.truetype(str(font_black), 26)
    f_lbl = ImageFont.truetype(str(font_bold), 18)
    f_tick = ImageFont.truetype(str(font_bold), 12)

    draw.text(
        (pad, 22),
        f"INTAKE GRID · {input_path.name} ({dur_s:.2f}s · 1080x1920 reference ticks every 200px)",
        fill=(248, 246, 240),
        font=f_head,
    )

    tmp_dir.mkdir(parents=True, exist_ok=True)
    t_lo = min(0.3, dur_s * 0.05)
    t_hi = max(t_lo + 0.1, dur_s - 0.3)
    times = [round(t_lo + (t_hi - t_lo) * (i / max(1, n - 1)), 2) for i in range(n)]
    hdr_prefix = "colorspace=all=bt709:iall=bt2020:fast=0," if is_hdr else ""

    for idx, ts in enumerate(times):
        fp = tmp_dir / f"intake_{idx + 1}.png"
        subprocess.run(
            [
                "ffmpeg", "-v", "error", "-y", "-ss", f"{ts:.3f}", "-i", str(input_path),
                "-vf", f"{hdr_prefix}scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920",
                "-frames:v", "1", str(fp),
            ],
            check=True,
        )
        im = Image.open(fp).resize((tile_w, tile_h), Image.LANCZOS)
        row = idx // cols
        col = idx % cols
        x = pad + col * (tile_w + pad)
        y = header_h + row * (tile_h + label_h + pad)
        canvas.paste(im, (x, y))

        # Subtle reference ruler ticks along left edge (y=200..1800 in 1080x1920 coords) for fast box reading
        for ry in range(200, 1900, 200):
            ty = y + int(round(ry * (tile_h / 1920.0)))
            draw.line([(x, ty), (x + 12, ty)], fill=(255, 229, 107), width=2)
            draw.text((x + 15, ty - 7), f"y{ry}", fill=(255, 229, 107), font=f_tick)

        mm = int(ts // 60)
        ss = ts - mm * 60
        draw.text((x + 4, y + tile_h + 10), f"{mm:02d}:{ss:05.2f}  ({ts:.2f}s)", fill=(255, 229, 107), font=f_lbl)

    canvas.save(out_png, optimize=True)
    return out_png


def cmd_probe_transcribe(args: argparse.Namespace) -> int:
    import numpy as np
    from audio_cuts import compute_rms_db, detect_speech_mask, find_silences_between_speech, find_speech_islands
    from qa import load_whisper_model
    from spine import _find_quiet_room_tone_window, probe_video

    inp = Path(args.input).expanduser().resolve()
    if not inp.is_file():
        print(f"ERROR: input video not found: {inp}", file=sys.stderr)
        return 2

    out_dir = Path(args.out).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    print(f"[intake] Probing {inp.name}...", flush=True)
    meta = probe_video(inp)

    wav_16k = out_dir / "source_16k.wav"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-i", str(inp), "-map", "0:a:0", "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(wav_16k)],
        check=True,
    )

    print("[intake] Transcribing with faster-whisper large-v3...", flush=True)
    model = load_whisper_model("large-v3", cpu_threads=6)
    segs, info = model.transcribe(
        str(wav_16k),
        language=args.language,
        word_timestamps=True,
        beam_size=2,
        vad_filter=False,
        condition_on_previous_text=False,
        initial_prompt=args.prompt or None,
    )

    segments: list[dict[str, Any]] = []
    words: list[dict[str, Any]] = []
    for seg in segs:
        segments.append({"s": round(float(seg.start), 3), "e": round(float(seg.end), 3), "text": seg.text.strip()})
        for w in (seg.words or []):
            words.append({"s": round(float(w.start), 3), "e": round(float(w.end), 3), "w": w.word.strip()})

    raw_f32 = subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(wav_16k), "-f", "f32le", "-"])
    x = np.frombuffer(raw_f32, dtype=np.float32)
    rms_db, floor_db_raw = compute_rms_db(x, sample_rate=16000, frame_ms=10)
    floor_db = round(floor_db_raw, 2)

    speech_mask, core_db, edge_db = detect_speech_mask(rms_db, floor_db_raw, frame_ms=10)
    speech_islands = [
        {"s": round(a, 3), "e": round(b, 3), "dur_s": round(b - a, 3)}
        for a, b in find_speech_islands(speech_mask, frame_ms=10)
    ]
    waveform_pauses = find_silences_between_speech(
        rms_db, floor_db_raw, frame_ms=10, min_silence_ms=300, speech_mask=speech_mask
    )

    cut_candidates = _detect_cut_candidates(words, rms_db, floor_db, min_gap_ms=150)
    room_tone = list(_find_quiet_room_tone_window(inp, meta["duration_s"]))

    grid_png = out_dir / "intake-grid.png"
    _build_intake_grid(
        inp, meta["duration_s"], grid_png, out_dir / "_intake_tiles", num_frames=args.frames, is_hdr=meta["is_hdr"]
    )

    intake = {
        "source": meta,
        "language": info.language,
        "rms_floor_db": floor_db,
        "speech_core_thresh_db": core_db,
        "speech_edge_thresh_db": edge_db,
        "recommended_room_tone": room_tone,
        "intake_grid": str(grid_png),
        "speech_islands": speech_islands,
        "waveform_pauses_ge_300ms": waveform_pauses,
        "segments": segments,
        "words": words,
        "cut_candidates_ge_150ms": cut_candidates,
    }
    intake_path = out_dir / "intake.json"
    intake_path.write_text(json.dumps(intake, indent=2, ensure_ascii=False), encoding="utf-8")

    print(
        f"[intake] Done -> {intake_path} ({len(words)} words, {len(cut_candidates)} silence cut candidates >=150ms, "
        f"HDR={meta['is_hdr']}, GPS={meta['has_gps']})",
        flush=True,
    )
    print(f"[intake] Visual grid -> {grid_png}", flush=True)
    return 0


def cmd_validate_plan(args: argparse.Namespace) -> int:
    from schema import load_plan, validate_plan

    plan_path = Path(args.plan).expanduser().resolve()
    if not plan_path.is_file():
        print(f"ERROR: plan file not found: {plan_path}", file=sys.stderr)
        return 2

    plan = load_plan(plan_path)
    assets_dir = Path(args.assets_dir).expanduser().resolve() if args.assets_dir else None
    res = validate_plan(plan, plan_path.parent, assets_dir=assets_dir, check_files=not args.skip_file_check)

    payload = {
        "ok": res.ok,
        "plan": str(plan_path),
        "summary": res.summary,
        "warnings": res.warnings,
        "errors": res.errors,
    }
    print(json.dumps(payload, indent=2, ensure_ascii=False))
    return 0 if res.ok else 1


def cmd_preview_sheet(args: argparse.Namespace) -> int:
    from qa import _default_preview_picks, evaluate_safe_area, stitch_preview_tiles
    from schema import load_plan, validate_plan
    from spine import build_and_render, run_cmd

    plan_path = Path(args.plan).expanduser().resolve()
    if not plan_path.is_file():
        print(f"ERROR: plan file not found: {plan_path}", file=sys.stderr)
        return 2

    plan = load_plan(plan_path)
    assets_dir = Path(args.assets_dir).expanduser().resolve() if args.assets_dir else None

    val = validate_plan(plan, plan_path.parent, assets_dir=assets_dir, check_files=True)
    if not val.ok:
        print("VALIDATION FAILED: aborting preview sheet:", file=sys.stderr)
        for err in val.errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    out_dir = Path(args.out).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    prep = build_and_render(
        plan=plan,
        plan_dir=plan_path.parent,
        workdir=out_dir,
        assets_dir=assets_dir,
        preview_only=True,
    )
    eff_plan = prep["effective_plan"]
    tmap = prep["timeline_map"]
    fps = int(eff_plan.get("fps", 30))
    total_frames = int(tmap["total_frames"])
    dur_s = float(tmap["total_seconds"])
    exp_w = int(eff_plan.get("width", 1080))
    exp_h = int(eff_plan.get("height", 1920))

    sa_rep = evaluate_safe_area(eff_plan, width=exp_w, height=exp_h)

    qa_cfg = eff_plan.get("qa") or {}
    raw_picks = qa_cfg.get("preview_picks")
    if isinstance(raw_picks, list) and len(raw_picks) >= 1:
        picks = [(float(p[0]), str(p[1])) for p in raw_picks[:12]]
    else:
        picks = _default_preview_picks(eff_plan, dur_s)

    qc_dir = out_dir / "qc"
    tiles_dir = qc_dir / "preview_stills"
    tiles_dir.mkdir(parents=True, exist_ok=True)
    remotion_bin = prep["remotion_bin"]
    reel_dir = prep["reel_dir"]
    props_path = prep["reel_props_path"]

    tile_entries: list[tuple[Path, float, str]] = []
    for idx, (ts, label) in enumerate(picks):
        frame_num = max(0, min(total_frames - 1, int(round(ts * fps))))
        out_tile = tiles_dir / f"still_{idx + 1:02d}_f{frame_num}.png"
        run_cmd(
            [
                str(remotion_bin), "still", "src/index.ts", "Reel", str(out_tile),
                f"--frame={frame_num}",
                f"--props={props_path}",
            ],
            cwd=reel_dir,
        )
        tile_entries.append((out_tile, ts, label))

    name = str(eff_plan["name"])
    title_prefix = str(eff_plan.get("title") or name)
    out_png = Path(args.png).expanduser().resolve() if args.png else (qc_dir / f"{name}-preview-sheet.png")
    header = f"{title_prefix} (Preview Sheet · {dur_s:.1f} s · {exp_w}x{exp_h})"
    stitch_preview_tiles(tile_entries, out_png, header, tile_w=540, tile_h=960)

    payload = {
        "ok": bool(sa_rep["passed"]),
        "preview_png": str(out_png),
        "frames_rendered": len(tile_entries),
        "duration_s": dur_s,
        "safe_area": sa_rep,
    }
    print(json.dumps(payload, indent=2, ensure_ascii=False))
    return 0 if sa_rep["passed"] else 1


def cmd_render(args: argparse.Namespace) -> int:
    from qa import run_qa
    from schema import load_plan, validate_plan
    from spine import build_and_render

    plan_path = Path(args.plan).expanduser().resolve()
    if not plan_path.is_file():
        print(f"ERROR: plan file not found: {plan_path}", file=sys.stderr)
        return 2

    plan = load_plan(plan_path)
    assets_dir = Path(args.assets_dir).expanduser().resolve() if args.assets_dir else None

    # Fail-fast validation before spending any render time
    val = validate_plan(plan, plan_path.parent, assets_dir=assets_dir, check_files=True)
    if not val.ok:
        print("VALIDATION FAILED: aborting before render:", file=sys.stderr)
        for err in val.errors:
            print(f"  - {err}", file=sys.stderr)
        return 1
    for w in val.warnings:
        print(f"[warn] {w}", flush=True)

    out_dir = Path(args.out).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    freeze_dir = Path(args.freeze_dir).expanduser().resolve() if args.freeze_dir else None

    render_res = build_and_render(
        plan=plan,
        plan_dir=plan_path.parent,
        workdir=out_dir,
        assets_dir=assets_dir,
        concurrency=args.concurrency,
        crf=args.crf,
    )

    qa_report = run_qa(
        mp4_path=render_res["final_mp4"],
        timeline_map_path=render_res["timeline_map_path"],
        plan=render_res.get("effective_plan") or plan,
        out_dir=out_dir,
        freeze_dir=freeze_dir,
    )

    summary = {
        "status": qa_report["status"],
        "checks": qa_report["checks"],
        "mp4": qa_report["mp4"],
        "frozen_mp4": qa_report["frozen_mp4"],
        "preview_png": qa_report["preview_png"],
        "qa_report": str(out_dir / "qa-report.json"),
        "sha256_8": qa_report["sha256_8"],
        "size_mb": qa_report["size_mb"],
        "duration_s": qa_report["video"]["duration_s"],
        "lufs": qa_report["audio"]["integrated_lufs"],
        "true_peak_dbfs": qa_report["audio"]["true_peak_dbfs"],
        "longest_silence_ms": qa_report["longest_silence_ms"],
        "longest_silence_window_s": qa_report["longest_silence_window_s"],
        "safe_area": qa_report.get("safe_area"),
        "cuts": [
            {
                "cut": c["cut"],
                "cut_time_s": c["cut_time_s"],
                "whisper_gap_ms": c["whisper_gap_ms"],
                "acoustic_pre_gap_ms": c["acoustic_pre_gap_ms"],
                "acoustic_post_gap_ms": c["acoustic_post_gap_ms"],
                "acoustic_total_gap_ms": c["acoustic_total_gap_ms"],
                "pass": c["pass"],
            }
            for c in qa_report["cuts"]
        ],
        "end_tail_whisper_s": qa_report["end_tail_whisper_s"],
    }
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0 if qa_report["passed"] else 1


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="raw_to_reel.py",
        description="Reusable JSON-driven Raw-to-Reel CLI engine (zero custom TSX/Python per reel).",
    )
    sub = p.add_subparsers(dest="command", required=True)

    p_probe = sub.add_parser("probe-transcribe", help="Probe raw video, transcribe with Whisper large-v3, emit intake.json + intake-grid.png")
    p_probe.add_argument("--input", required=True, help="Path to raw video (.mov/.mp4)")
    p_probe.add_argument("--out", required=True, help="Output working directory")
    p_probe.add_argument("--language", default="en", help="Whisper language code (default: en for Romanized captions)")
    p_probe.add_argument("--prompt", default="", help="Optional Whisper domain initial_prompt")
    p_probe.add_argument("--frames", type=int, default=9, help="Frames in intake-grid.png (6..9, default 9)")

    p_val = sub.add_parser("validate-plan", help="Fail-fast schema, asset, timing & banned-term validation (< 1s)")
    p_val.add_argument("--plan", required=True, help="Path to edit-plan.json")
    p_val.add_argument("--assets-dir", default=None, help="Optional base directory for relative source/broll paths")
    p_val.add_argument("--skip-file-check", action="store_true", help="Skip checking whether asset files exist on disk")

    p_prev = sub.add_parser("preview-sheet", help="Prep spine/B-roll and render large preview sheet PNG via Remotion stills before full render")
    p_prev.add_argument("--plan", required=True, help="Path to edit-plan.json")
    p_prev.add_argument("--out", required=True, help="Output working directory")
    p_prev.add_argument("--assets-dir", default=None, help="Optional base directory for relative source/broll paths")
    p_prev.add_argument("--png", default=None, help="Optional explicit output PNG path")

    p_ren = sub.add_parser("render", help="Render reel deterministically from edit-plan.json + run full QA + optional freeze")
    p_ren.add_argument("--plan", required=True, help="Path to edit-plan.json")
    p_ren.add_argument("--out", required=True, help="Output working directory")
    p_ren.add_argument("--assets-dir", default=None, help="Optional base directory for relative source/broll paths")
    p_ren.add_argument("--freeze-dir", default=None, help="If QA passes, copy final MP4 here as <name>-<8sha>.mp4 with chmod 444")
    p_ren.add_argument("--concurrency", type=int, default=2, help="Remotion render concurrency (default: 2)")
    p_ren.add_argument("--crf", type=int, default=18, help="Final H.264 CRF quality (default: 18)")
    return p


def main() -> int:
    # Ensure engine dir is importable regardless of cwd
    if str(ENGINE_DIR) not in sys.path:
        sys.path.insert(0, str(ENGINE_DIR))

    parser = build_parser()
    args = parser.parse_args()
    _ensure_venv_if_needed(args.command)

    if args.command == "probe-transcribe":
        return cmd_probe_transcribe(args)
    if args.command == "validate-plan":
        return cmd_validate_plan(args)
    if args.command == "preview-sheet":
        return cmd_preview_sheet(args)
    if args.command == "render":
        return cmd_render(args)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
