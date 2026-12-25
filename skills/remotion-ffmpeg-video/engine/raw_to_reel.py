#!/usr/bin/env python3
"""Raw-to-Reel Engine: reusable JSON-driven video reel CLI (zero custom TSX/Python per reel).

Subcommands:
  probe-transcribe  Inspect raw video + Whisper large-v3 + 10ms RMS -> intake.json + intake-grid.png
  validate-plan     Everything the finished video would fail on, found in seconds: words, places, cuts, clips, faces, sound
  preview-sheet     The same preparation as the render, then single pictures of the video on one sheet
  check-again       Only the final check of the last render, after a change of the qa settings
  render            Deterministic A-roll spine + optional privacy blur + B-roll + Remotion + QA + freeze
"""
from __future__ import annotations

import argparse
import importlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

ENGINE_DIR = Path(__file__).resolve().parent
MOST_STILLS = 30  # a preview shows every page of words once
RENDERED_TIMELINE = "rendered-timeline.json"  # the times of the last render
RENDERED_NOTE = "rendered.json"  # what the last render was made from, for check-again


OLDEST_PYTHON = (3, 10)
PACKAGES = {"numpy": "numpy", "PIL": "Pillow", "faster_whisper": "faster-whisper"}  # what is imported, and what it is called
WITHOUT_WHISPER = ("make-plan", "validate-plan", "preview-sheet")


def _takes_text_off_a_screen(args: argparse.Namespace) -> bool:
    """Whether this run needs OpenCV: for still_screen, unless the plan is checked on paper only."""
    plan = getattr(args, "short", None) or getattr(args, "plan", None)
    if not plan or getattr(args, "skip_file_check", False):
        return False
    try:
        still = json.loads(Path(plan).expanduser().read_text(encoding="utf-8")).get("still_screen")
    except (OSError, ValueError, AttributeError):
        return False  # the plan check says what is wrong with this file
    return isinstance(still, dict) and bool(still.get("enabled", bool(getattr(args, "short", None))))  # in a short plan it is on when it is there


def _missing(args: argparse.Namespace) -> list[str]:
    """What this Python lacks for the command, by the names a reader can look up."""
    missing = [] if sys.version_info >= OLDEST_PYTHON else ["Python {}.{}".format(*OLDEST_PYTHON)]
    for module, package in PACKAGES.items():
        if module == "faster_whisper" and args.command in WITHOUT_WHISPER:
            continue
        try:
            importlib.import_module(module)
        except ImportError:
            missing = [*missing, package]
    without_opencv = _takes_text_off_a_screen(args) and importlib.util.find_spec("cv2") is None
    return [*missing, *(["OpenCV (opencv-python-headless)"] if without_opencv else [])]


def _place(python: str | Path) -> str:
    """Where a Python lies. Its own link is not followed: the one in a venv leads to the Python it was made from, which has other packages."""
    path = Path(python)
    return str(path.parent.resolve() / path.name)


def _ensure_venv_if_needed(args: argparse.Namespace) -> None:
    """Start again under a configured local Python where this one cannot do the job, and say so. Without any, say what is missing."""
    missing = _missing(args)
    if not missing:
        return
    lacks = " and ".join(missing)
    here = f"{sys.executable}, Python {'.'.join(map(str, sys.version_info[:3]))}"
    env_py = os.environ.get("RAW_TO_REEL_PYTHON")
    candidates = [
        *([Path(env_py).expanduser()] if env_py else []),
        ENGINE_DIR / ".venv" / "bin" / "python",
        ENGINE_DIR / "venv" / "bin" / "python",
        ENGINE_DIR / ".cache" / "venv" / "bin" / "python",
        Path.home() / ".cache" / "raw-to-reel" / "venv" / "bin" / "python",
    ]
    again = os.environ.get("_RAW_TO_REEL_REEXEC") == "1"
    for venv_py in candidates if not again else []:
        if venv_py.exists() and _place(venv_py) != _place(sys.executable):
            print(f"[python] {args.command} needs {lacks}, which {here} does not have: going on with {venv_py}", file=sys.stderr, flush=True)
            os.execve(str(venv_py), [str(venv_py), *sys.argv], {**os.environ, "_RAW_TO_REEL_REEXEC": "1"})

    print(
        f"ERROR: {args.command} needs {lacks}, which {here} does not have. "
        "Start raw_to_reel.py with a Python that has it, or set RAW_TO_REEL_PYTHON=/path/to/venv/bin/python.",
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
    input_path: Path, dur_s: float, out_png: Path, tmp_dir: Path, num_frames: int = 9, is_hdr: bool = False, note: str = ""
) -> Path:
    """Build 1 single 6-9 frame intake grid PNG with timestamp labels and subtle 200px ruler ticks."""
    from PIL import Image, ImageDraw, ImageFont

    from color_convert import ONLY_ON_A_MAC, sdr_stills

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
    true_stills = sdr_stills(input_path, tmp_dir / "sdr", times) if is_hdr else None
    if is_hdr and true_stills is None:
        raise RuntimeError(f"{input_path.name} {ONLY_ON_A_MAC}")

    for idx, ts in enumerate(times):
        fp = tmp_dir / f"intake_{idx + 1}.png"
        frame_in = ["-i", str(true_stills[idx])] if true_stills else ["-ss", f"{ts:.3f}", "-i", str(input_path)]
        subprocess.run(
            [
                "ffmpeg", "-v", "error", "-y", *frame_in,
                "-vf", f"{note + ',' if note else ''}scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920",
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
    import listening
    import notes
    from color_convert import sdr_stills
    from sound import quiet_window
    from spine import colour_note, probe_video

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

    raw_f32 = subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(wav_16k), "-f", "f32le", "-"])
    x = np.frombuffer(raw_f32, dtype=np.float32)
    rms_db, floor_db_raw = compute_rms_db(x, sample_rate=16000, frame_ms=10)
    floor_db = round(floor_db_raw, 2)

    speech_mask, core_db, edge_db = detect_speech_mask(rms_db, floor_db_raw, frame_ms=10)
    speech_islands = [
        {"s": round(a, 3), "e": round(b, 3), "dur_s": round(b - a, 3)}
        for a, b in find_speech_islands(speech_mask, frame_ms=10)
    ]
    kept = listening.kept_file(wav_16k, listening.MODELS, args.language, args.prompt)
    heard = notes.read(kept)
    if heard is not None and {"segments", "words"} <= set(heard):
        print("[intake] This recording was listened to before: using what was heard then", flush=True)
    else:
        print("[intake] Listening to every stretch he speaks...", flush=True)
        listener, model = listening.quickest_model()
        heard = {"listener": listener, **listening.hear(model, x, speech_islands, args.language, args.prompt)}
        notes.write(kept, heard)
    print(f"[intake] Listened with {heard.get('listener', 'a model nobody wrote down')}", flush=True)
    segments, words = heard["segments"], listening.on_his_voice(heard["words"], rms_db, core_db)
    waveform_pauses = find_silences_between_speech(
        rms_db, floor_db_raw, frame_ms=10, min_silence_ms=300, speech_mask=speech_mask
    )

    cut_candidates = _detect_cut_candidates(words, rms_db, floor_db, min_gap_ms=150)
    room_tone = list(quiet_window(inp, meta["duration_s"]))

    grid_png = out_dir / "intake-grid.png"
    _build_intake_grid(
        inp, meta["duration_s"], grid_png, out_dir / "_intake_tiles", num_frames=args.frames, is_hdr=meta["is_hdr"], note=colour_note(meta)
    )

    intake = {
        "source": meta,
        "language": args.language,
        "listener": heard.get("listener"),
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

    found = listening.stretches(intake)
    (out_dir / "lines.txt").write_text(listening.as_text(found), encoding="utf-8")
    labels = listening.looks(found)
    times = [second for _, second in labels]
    stills = sdr_stills(inp, out_dir / "_intake_tiles" / "line", times) if meta["is_hdr"] and labels else None
    if stills is None:
        stills = [out_dir / "_intake_tiles" / f"line_{n}.png" for n, _ in labels]
        for picture, second in zip(stills, times):
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{second:.2f}", "-i", str(inp), "-frames:v", "1", str(picture)], check=True)
    if labels:
        listening.draw_sheet(stills, labels, out_dir / "lines-sheet.png")
    print(f"[intake] What he says, line by line -> {out_dir / 'lines.txt'}, a picture of each -> {out_dir / 'lines-sheet.png'}", flush=True)
    return 0


def cmd_make_plan(args: argparse.Namespace) -> int:
    """The short plan becomes the full plan, and the full plan is checked at once."""
    import short_plan
    from spine import probe_video

    short_path = Path(args.short).expanduser().resolve()
    try:
        short = json.loads(short_path.read_text(encoding="utf-8"))
        short_plan.check(short)
        recording = Path(short["recording"]).expanduser()
        recording = recording if recording.is_absolute() else short_path.parent / recording
        if not recording.is_file():
            raise short_plan.ShortPlanError(f"the recording is not there: {recording}")
        meta = probe_video(recording)
        plan = short_plan.build(short, short_path.parent, (int(meta["upright_width"]), int(meta["upright_height"])), short_path.parent / "heads.json")
    except (OSError, json.JSONDecodeError, short_plan.ShortPlanError) as problem:
        print(f"ERROR in {short_path.name}: {problem}", file=sys.stderr)
        return 2
    plan_path = Path(args.plan).expanduser().resolve() if args.plan else short_path.with_name("edit-plan.json")
    plan_path.write_text(json.dumps(plan, indent=1, ensure_ascii=False), encoding="utf-8")
    print(short_plan.table(plan))
    print(f"-> {plan_path}\nThe check:", flush=True)
    return cmd_validate_plan(argparse.Namespace(plan=str(plan_path), assets_dir=None, skip_file_check=args.skip_file_check))


def cmd_validate_plan(args: argparse.Namespace) -> int:
    from qa import whisper_problem
    from checked import check
    from schema import load_plan, validate_plan

    plan_path = Path(args.plan).expanduser().resolve()
    if not plan_path.is_file():
        print(f"ERROR: plan file not found: {plan_path}", file=sys.stderr)
        return 2

    plan = load_plan(plan_path)
    assets_dir = Path(args.assets_dir).expanduser().resolve() if args.assets_dir else None
    res = validate_plan(plan, plan_path.parent, assets_dir=assets_dir, check_files=False) if args.skip_file_check else check(plan, plan_path.parent, assets_dir)
    later = None if args.skip_file_check else whisper_problem()

    payload = {
        "ok": res.ok,
        "plan": str(plan_path),
        "summary": res.summary,
        "warnings": [*res.warnings, *([f"The render will not start here: {later}"] if later else [])],
        "errors": res.errors,
    }
    print(json.dumps(payload, indent=2, ensure_ascii=False))
    return 0 if res.ok else 1


def cmd_preview_sheet(args: argparse.Namespace) -> int:
    from qa import _default_preview_picks, evaluate_safe_area, spread_picks, stitch_preview_tiles
    from checked import check
    from schema import load_plan
    from first_pictures import SceneFlashes
    from spine import build_and_render, run_cmd

    plan_path = Path(args.plan).expanduser().resolve()
    if not plan_path.is_file():
        print(f"ERROR: plan file not found: {plan_path}", file=sys.stderr)
        return 2

    plan = load_plan(plan_path)
    assets_dir = Path(args.assets_dir).expanduser().resolve() if args.assets_dir else None

    val = check(plan, plan_path.parent, assets_dir)
    if not val.ok:
        print("VALIDATION FAILED: aborting preview sheet:", file=sys.stderr)
        for err in val.errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    out_dir = Path(args.out).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    try:
        prep = build_and_render(plan=plan, plan_dir=plan_path.parent, workdir=out_dir, assets_dir=assets_dir, preview_only=True)
    except SceneFlashes as flash:
        print(f"ERROR: {flash}", file=sys.stderr)
        return 1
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
        picks = [(float(p[0]), str(p[1])) for p in spread_picks(raw_picks, MOST_STILLS)]
    else:
        picks = _default_preview_picks(eff_plan, dur_s)

    qc_dir = out_dir / "qc"
    tiles_dir = qc_dir / "preview_stills"
    tiles_dir.mkdir(parents=True, exist_ok=True)
    remotion_bin = prep["remotion_bin"]
    reel_dir = prep["reel_dir"]
    props_path = prep["reel_props_path"]

    def draw_still(job: tuple[int, tuple[float, str]]) -> tuple[Path, float, str]:
        idx, (ts, label) = job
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
        return out_tile, ts, label

    with ThreadPoolExecutor(max_workers=4) as pool:  # four browsers at a time keeps the Mac usable
        tile_entries = list(pool.map(draw_still, enumerate(picks)))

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
    import notes
    from qa import whisper_problem
    from checked import check
    from schema import load_plan
    from first_pictures import SceneFlashes
    from spine import build_and_render

    plan_path = Path(args.plan).expanduser().resolve()
    if not plan_path.is_file():
        print(f"ERROR: plan file not found: {plan_path}", file=sys.stderr)
        return 2

    plan = load_plan(plan_path)
    assets_dir = Path(args.assets_dir).expanduser().resolve() if args.assets_dir else None

    # Fail-fast validation before spending any render time
    val = check(plan, plan_path.parent, assets_dir)
    if not val.ok:
        print("VALIDATION FAILED: aborting before render:", file=sys.stderr)
        for err in val.errors:
            print(f"  - {err}", file=sys.stderr)
        return 1
    for w in val.warnings:
        print(f"[warn] {w}", flush=True)
    no_transcript = whisper_problem()
    if no_transcript:
        print(f"ERROR: the finished video could not be checked. {no_transcript}", file=sys.stderr)
        return 2

    out_dir = Path(args.out).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    freeze_dir = Path(args.freeze_dir).expanduser().resolve() if args.freeze_dir else None

    try:
        render_res = build_and_render(plan=plan, plan_dir=plan_path.parent, workdir=out_dir, assets_dir=assets_dir, concurrency=args.concurrency, crf=args.crf)
    except SceneFlashes as flash:
        print(f"ERROR: {flash}", file=sys.stderr)
        return 1

    rendered = render_res.get("effective_plan") or plan
    timeline = out_dir / RENDERED_TIMELINE  # a later preview writes over the one in work/
    shutil.copyfile(render_res["timeline_map_path"], timeline)
    notes.write(out_dir / RENDERED_NOTE, {
        "asked": _picture_and_sound(plan), "effective_plan": rendered, "mp4": str(render_res["final_mp4"]), "timeline_map": str(timeline),
        "sha256": {"mp4": notes.fingerprint(render_res["final_mp4"]), "timeline_map": notes.fingerprint(timeline)}})
    return _final_check(rendered, render_res["final_mp4"], timeline, out_dir, freeze_dir)


def _picture_and_sound(plan: dict[str, Any]) -> dict[str, Any]:
    """The plan without the settings of the check."""
    return {key: value for key, value in plan.items() if key != "qa"}


def cmd_check_again(args: argparse.Namespace) -> int:
    """The final check alone, on the video of the last render. For a changed setting of the check, never for a changed picture or sound."""
    import notes
    from checked import check
    from schema import load_plan

    out_dir, plan_path = Path(args.out).expanduser().resolve(), Path(args.plan).expanduser().resolve()
    note, plan = notes.read(out_dir / RENDERED_NOTE), load_plan(plan_path)
    if note is None:
        print(f"ERROR: nothing was rendered into {out_dir} yet.", file=sys.stderr)
        return 2
    changed = [name for name in ("mp4", "timeline_map") if not Path(note[name]).is_file() or (note.get("sha256") or {}).get(name) != notes.fingerprint(Path(note[name]))]
    if changed:
        print(f"ERROR: {' and '.join(Path(note[name]).name for name in changed)} is not what the last render made. Render again.", file=sys.stderr)
        return 1
    allowed = check(plan, plan_path.parent, Path(args.assets_dir).expanduser().resolve() if args.assets_dir else None)
    if not allowed.ok:
        print("ERROR: the plan check refuses this plan:\n" + "\n".join(f"  - {error}" for error in allowed.errors), file=sys.stderr)
        return 1
    if json.loads(json.dumps(_picture_and_sound(plan))) != note["asked"]:
        print("ERROR: the plan has changed in more than its qa settings since the render. Render again.", file=sys.stderr)
        return 1
    freeze_dir = Path(args.freeze_dir).expanduser().resolve() if args.freeze_dir else None
    return _final_check({**note["effective_plan"], "qa": plan.get("qa") or {}}, Path(note["mp4"]), Path(note["timeline_map"]), out_dir, freeze_dir)


def _final_check(plan: dict[str, Any], mp4: Path, timeline_map: Path, out_dir: Path, freeze_dir: Path | None) -> int:
    from qa import run_qa
    from spine import SDR_FOLDER

    qa_report = run_qa(mp4_path=mp4, timeline_map_path=timeline_map, plan=plan, out_dir=out_dir, freeze_dir=freeze_dir)
    if qa_report["passed"]:
        shutil.rmtree(out_dir / "work" / SDR_FOLDER, ignore_errors=True)  # gigabytes, rebuilt in seconds

    summary = {
        "status": qa_report["status"],
        "checks": qa_report["checks"],
        "warnings": qa_report["warnings"],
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
        "caption_opacity": qa_report.get("caption_opacity"),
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
    p_probe.add_argument("--prompt", default="", help="Words to expect. Leave it out: with his script as a prompt Whisper leaves out lines")
    p_probe.add_argument("--frames", type=int, default=9, help="Frames in intake-grid.png (6..9, default 9)")

    p_make = sub.add_parser("make-plan", help="Turn a short plan (lines, words, clips) into the full edit-plan.json and check it. See SHORT-PLAN.md")
    p_make.add_argument("--short", required=True, help="Path to the short plan")
    p_make.add_argument("--plan", default=None, help="Where to write the full plan (default: edit-plan.json beside the short plan)")
    p_make.add_argument("--skip-file-check", action="store_true", help="Check on paper only")

    p_val = sub.add_parser("validate-plan", help="Check the plan and everything it points to, in seconds: words, places, cuts, clip lengths, faces, sound")
    p_val.add_argument("--plan", required=True, help="Path to edit-plan.json")
    p_val.add_argument("--assets-dir", default=None, help="Optional base directory for relative source/broll paths")
    p_val.add_argument("--skip-file-check", action="store_true", help="Check the plan on paper only: no files are opened, so clips, faces and sound are not looked at")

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

    p_again = sub.add_parser("check-again", help="Repeat only the final check of the last render, after a change of the plan's qa settings")
    p_again.add_argument("--plan", required=True, help="Path to edit-plan.json")
    p_again.add_argument("--out", required=True, help="Output working directory of the render")
    p_again.add_argument("--assets-dir", default=None, help="As in render")
    p_again.add_argument("--freeze-dir", default=None, help="As in render")
    return p


def main() -> int:
    # Ensure engine dir is importable regardless of cwd
    if str(ENGINE_DIR) not in sys.path:
        sys.path.insert(0, str(ENGINE_DIR))

    parser = build_parser()
    args = parser.parse_args()
    _ensure_venv_if_needed(args)

    if args.command == "probe-transcribe":
        return cmd_probe_transcribe(args)
    if args.command == "make-plan":
        return cmd_make_plan(args)
    if args.command == "validate-plan":
        return cmd_validate_plan(args)
    if args.command == "preview-sheet":
        return cmd_preview_sheet(args)
    if args.command == "render":
        return cmd_render(args)
    if args.command == "check-again":
        return cmd_check_again(args)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
