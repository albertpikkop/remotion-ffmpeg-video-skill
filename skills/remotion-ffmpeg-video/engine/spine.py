"""Deterministic A-roll spine builder, B-roll prep, Remotion render, and final bt709 mux."""
from __future__ import annotations

import hashlib
import json
import math
import shutil
import subprocess
from pathlib import Path
from typing import Any

import cut_plan
import end_card
import faces
import headline_panel
import ink_choice
import sound
import first_pictures
from color_convert import ONLY_ON_A_MAC, apple_converter_available, convert_to_sdr
from privacy_blur import run_privacy_blur
from remotion_env import prepare_remotion_workspace
from still_screen import take_text_off
from schema import (
    caption_top,
    compute_timeline,
    is_valid_crop_coord,
    is_valid_slug,
    map_timeline_to_source,
    resolve_asset_path,
)

ENGINE_DIR = Path(__file__).resolve().parent
SDR_FOLDER = "sdr"  # full-size converted copies inside work/, removed again once a render passes
MAX_COPY_FPS = 120
# Rendered frames are full range; the 10-bit step rounds instead of cutting off, so brand colours stay where they are.
FINAL_COLOR_FILTER = (
    "scale=in_range=full:out_color_matrix=bt709:out_range=tv:flags=bicubic+accurate_rnd+full_chroma_int,"
    "format=yuv420p10le,format=yuv420p"
)

HDR_RUN_UP_S = 0.5


def run_cmd(cmd: list[str], cwd: Path | None = None) -> tuple[str, str]:
    res = subprocess.run(cmd, cwd=str(cwd) if cwd else None, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(
            f"Command failed (exit {res.returncode}): {' '.join(cmd[:12])}\n"
            f"STDERR:\n{res.stderr[-2500:]}\nSTDOUT:\n{res.stdout[-1000:]}"
        )
    return res.stdout, res.stderr


def _recipe(parts: list[Any], inputs: list[Path]) -> str:
    """Fingerprint of everything that decides how a prepared clip looks: settings, input files, engine code."""
    files = [f"{p}|{p.stat().st_size}|{p.stat().st_mtime_ns}" for p in inputs]
    code = [
        hashlib.sha256((ENGINE_DIR / name).read_bytes()).hexdigest()
        for name in ("spine.py", "color_convert.py", "hdr_to_sdr.swift", "privacy_blur.py", "matte.swift", "still_screen.py")
    ]
    return hashlib.sha256(json.dumps([parts, files, code, apple_converter_available()], default=str).encode("utf-8")).hexdigest()


def _already_made(clip: Path, recipe: str) -> bool:
    """True when the clip on disk came from exactly this recipe, so a text-only change re-uses it."""
    note = clip.with_name(f"{clip.name}.recipe")
    if clip.is_file() and clip.stat().st_size > 0 and note.is_file() and note.read_text(encoding="utf-8") == recipe:
        return True
    note.unlink(missing_ok=True)
    return False


def _mark_made(clip: Path, recipe: str) -> None:
    clip.with_name(f"{clip.name}.recipe").write_text(recipe, encoding="utf-8")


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


def colour_note(info: dict[str, Any]) -> str:
    """For an HD clip that does not say how its colours are stored: a note that they are what every HD clip has (bt709).

    Without it ffmpeg takes the old TV standard for granted and moves every colour. Nothing in the picture is changed, a
    clip that does say it keeps its own note, and small clips (SD) are left alone: the old standard is right for them.
    """
    short, long = sorted((info["width"], info["height"]))
    told = {"colorspace": info["color_space"], "color_primaries": info["color_primaries"], "color_trc": info["color_transfer"]}
    silent = [key for key, value in told.items() if value in (None, "", "unknown", "unspecified")]
    others = {value for key, value in told.items() if key not in silent}
    if info["is_hdr"] or not silent or others - {"bt709"} or not (long >= 1280 or short > 576):
        return ""
    return "setparams=" + ":".join(f"{key}=bt709" for key in silent)


def _build_aroll_vf(
    width: int,
    height: int,
    fps: int,
    crop: dict[str, Any] | None = None,
    note: str = "",
) -> str:
    """Filter chain for one talking piece: size and frame rate only. The colours stay as they were filmed. note: see colour_note."""
    filters: list[str] = [note] if note else []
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
    blur_regions: list[dict[str, Any]] | None = None,
    sdr_dir: Path | None = None,
) -> None:
    info = probe_video(src)
    if info["is_hdr"]:
        # Keep every frame the phone filmed: a 60 fps clip slowed to half speed needs all 60
        copy_fps = min(MAX_COPY_FPS, max(fps, math.ceil(float(info["fps"]) - 0.01)))
        begin = float(start_s or 0.0)
        at_the_start = begin < 1 / copy_fps  # nothing lies before it: then the second picture stands in for the first
        begin = max(begin, 1 / copy_fps)
        room = max(0.1, float(info["duration_s"]) - begin)
        window = room if max_in_s is None or max_in_s <= 0 else min(float(max_in_s), room)
        # Where Apple's converter starts inside a recording its first frame is far too light: it starts earlier, and that part is dropped
        early = min(begin, HDR_RUN_UP_S)
        sdr = convert_to_sdr(src, sdr_dir or dst.with_name(f"{dst.stem}-sdr"), copy_fps, begin - early, window + early + 2 / copy_fps)
        if sdr is None:
            raise RuntimeError(f"{src.name} {ONLY_ON_A_MAC}")
        src, start_s = sdr, early - 0.25 / copy_fps  # a quarter of a frame, so that rounding never skips one
    note = colour_note(info)
    fx = max(0.0, min(1.0, float(focus_x)))
    fy = max(0.0, min(1.0, float(focus_y)))
    vf_parts = [
        *([note] if note else []),
        f"setpts=PTS/{speed:.4f}",
        f"fps={fps}",
        *(["tpad=start=1:start_mode=clone"] if info["is_hdr"] and at_the_start else []),
        f"scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos",
        f"crop={width}:{height}:(iw-{width})*{fx:.4f}:(ih-{height})*{fy:.4f}",
        "setsar=1",
        "format=yuv420p",
    ]
    cmd = ["ffmpeg", "-v", "error", "-y"]
    if start_s is not None and start_s > 0:
        cmd += ["-ss", f"{start_s:.4f}"]
    if max_in_s is not None and max_in_s > 0:
        cmd += ["-t", f"{max_in_s:.4f}"]

    clean_regions: list[tuple[int, int, int, int, float]] = []
    for br in (blur_regions or []):
        if not isinstance(br, dict):
            continue
        rx = max(0, min(width - 2, int(br.get("x", 0))))
        ry = max(0, min(height - 2, int(br.get("y", 0))))
        rx -= rx % 2
        ry -= ry % 2
        rw = max(2, min(width - rx, int(br.get("w", 0))))
        rh = max(2, min(height - ry, int(br.get("h", 0))))
        rw = max(2, (rw // 2) * 2)
        rh = max(2, (rh // 2) * 2)
        sig = max(2.0, min(80.0, float(br.get("sigma", 24.0))))
        clean_regions.append((rx, ry, rw, rh, sig))

    if clean_regions:
        graph = [f"[0:v]{','.join(vf_parts)}[b0]"]
        for r_idx, (rx, ry, rw, rh, sig) in enumerate(clean_regions):
            graph.append(f"[b{r_idx}]split=2[m{r_idx}][r{r_idx}]")
            graph.append(f"[r{r_idx}]crop={rw}:{rh}:{rx}:{ry},gblur=sigma={sig:.1f}:steps=2[bl{r_idx}]")
            graph.append(f"[m{r_idx}][bl{r_idx}]overlay={rx}:{ry}[b{r_idx + 1}]")
        graph.append(f"[b{len(clean_regions)}]format=yuv420p[vout]")
        cmd += [
            "-i", str(src), "-an",
            "-filter_complex", ";".join(graph),
            "-map", "[vout]",
        ]
    else:
        cmd += [
            "-i", str(src), "-an",
            "-vf", ",".join(vf_parts),
        ]

    cmd += [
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

    sdr_dir = work / SDR_FOLDER
    video_path = raw_path
    if src_info["is_hdr"]:  # the file itself says what it is, not the plan
        sdr_path = convert_to_sdr(raw_path, sdr_dir, fps)
        if sdr_path is None:
            raise RuntimeError(f"{raw_path.name} {ONLY_ON_A_MAC}")
        video_path = sdr_path
    note = colour_note(src_info)

    effective_plan, timeline, pause_tightening_report = cut_plan.cut(plan, raw_path, src_info["duration_s"])
    card_logo = end_card.logo_path(effective_plan)
    effective_plan = end_card.with_logo_size(effective_plan, resolve_asset_path(card_logo, plan_dir, assets_dir) if card_logo else None)
    if pause_tightening_report:
        saved_s = compute_timeline(plan)["total_seconds"] - timeline["total_seconds"]
        splits = sum(len(r.get("internal_pauses_split") or []) for r in pause_tightening_report)
        print(
            f"[pause-tighten] {len(plan['pieces'])} -> {len(timeline['pieces'])} pieces "
            f"({splits} internal pause splits, trimmed {saved_s:.3f}s dead air)",
            flush=True,
        )

    total_frames = timeline["total_frames"]
    total_s = timeline["total_seconds"]
    end_hold_frames = timeline["end_hold_frames"]
    tail_dur = end_hold_frames / fps

    print(
        f"[spine] Building {name}: {len(timeline['pieces'])} pieces, {total_frames}f ({total_s:.3f}s) "
        f"@ {fps}fps | HDR source={src_info['is_hdr']}, Apple conversion={video_path != raw_path}, colours as filmed",
        flush=True,
    )

    vlist: list[str] = []
    seen_pids: set[str] = set()
    for p in timeline["pieces"]:
        if not is_valid_slug(p["id"]) or p["id"] in seen_pids:
            raise ValueError(f"Invalid or duplicate piece id: {p['id']!r}")
        seen_pids.add(p["id"])
        vout = work / f"{p['id']}_v.mp4"
        vf = _build_aroll_vf(
            width=width,
            height=height,
            fps=fps,
            crop=p.get("crop"),
            note=note,
        )

        # Piece-by-piece ffmpeg (-ss/-to BEFORE -i for frame-accurate fast seek)
        piece_cmd = [
            "ffmpeg", "-v", "error", "-y",
            "-ss", f"{p['src_start']:.6f}",
            "-to", f"{p['src_end'] + 0.15:.6f}",
            "-i", str(video_path),
            "-map", "0:v:0", "-an",
            "-vf", vf,
            "-frames:v", str(p["frames"]),
            "-c:v", "libx264", "-preset", "fast", "-crf", "12",
            "-pix_fmt", "yuv420p",
            "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709",
            "-map_metadata", "-1",
            str(vout),
        ]
        piece_recipe = _recipe(piece_cmd, [raw_path])
        if not _already_made(vout, piece_recipe):
            run_cmd(piece_cmd, cwd=work)
            _mark_made(vout, piece_recipe)
        nf_out, _ = run_cmd([
            "ffprobe", "-v", "error", "-count_packets", "-select_streams", "v:0",  # one packet is one picture, and nothing has to be drawn
            "-show_entries", "stream=nb_read_packets", "-of", "csv=p=0", str(vout),
        ])
        nf = int(nf_out.strip().rstrip(","))
        if nf != p["frames"]:
            raise RuntimeError(f"Piece {p['id']} frame count mismatch: got {nf}, expected {p['frames']}")
        vlist.append(f"file '{vout.name}'")

        print(f"  piece {p['id']}: {p['src_start']:.3f}..{p['src_end']:.3f}s ({p['frames']}f)", flush=True)

    # Concat video spine
    (work / "vlist.txt").write_text("\n".join(vlist) + "\n", encoding="utf-8")
    pblur_cfg = plan.get("privacy_blur") or {}
    use_pblur = bool(pblur_cfg.get("enabled", False))
    screen_cfg = plan.get("still_screen") or {}
    use_screen = bool(screen_cfg.get("enabled", False))
    spine_pre_blur = work / "spine_unblurred.mp4" if use_pblur or use_screen else public_dir / "spine.mp4"

    concat_vf = (
        f"tpad=stop_mode=clone:stop_duration={tail_dur + 0.1:.3f},fps={fps}"
        if end_hold_frames > 0
        else f"fps={fps}"
    )
    join_cmd = [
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
    ]
    spine_final = public_dir / "spine.mp4"
    spine_recipe = _recipe([join_cmd, pblur_cfg, screen_cfg], [work / line.split("'")[1] for line in vlist])
    remake = not _already_made(spine_final, spine_recipe)  # finding him in every frame takes minutes: not again for a change of words
    if remake:
        run_cmd(join_cmd)
    else:
        print("[spine] Re-using his picture (no cut and no blur changed)", flush=True)

    # Optional Apple Vision person-matte privacy blur strictly behind person
    if use_pblur and remake:
        run_privacy_blur(
            src_mp4=spine_pre_blur,
            dst_mp4=spine_final,
            work_dir=work,
            config=pblur_cfg,
            width=width,
            height=height,
            fps=fps,
        )
    # Text on a screen behind him: known from one moment of the same recording without him, so no edge around him is guessed
    if use_screen and remake:
        first = timeline["pieces"][0]
        look = _build_aroll_vf(width=width, height=height, fps=fps, crop=first.get("crop"), note=note)
        take_text_off(
            src=spine_pre_blur,
            dst=spine_final,
            empty_cmd=["-ss", f"{float(screen_cfg['empty_at']):.4f}", "-i", str(video_path), "-map", "0:v:0", "-an", "-vf", look, "-frames:v", "1"],
            config=screen_cfg,
            width=width,
            height=height,
            fps=fps,
            frames=total_frames - end_hold_frames,
        )
    if remake:
        _mark_made(spine_final, spine_recipe)

    # His voice, joined, polished and set to its loudness: the same sound the plan check has measured
    voice = sound.build(effective_plan, timeline, raw_path, src_info["duration_s"], work)
    print(f"[audio] Normalized: {voice.lufs:.1f} LUFS, TP {voice.true_peak:.1f} dBFS", flush=True)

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
        b_pblur = b.get("privacy_blur")
        use_b_pblur = isinstance(b_pblur, dict) and bool(b_pblur.get("enabled", False))
        prep_dst = (work / f"broll_raw_{bid}.mp4") if use_b_pblur else bdst
        clip_recipe = _recipe([b, width, height, fps], [bsrc])
        if _already_made(bdst, clip_recipe):
            print(f"[broll] Re-using {bid}.mp4 (nothing about it changed)", flush=True)
            continue
        _prepare_broll_clip(
            src=bsrc,
            dst=prep_dst,
            speed=spd,
            width=width,
            height=height,
            fps=fps,
            start_s=float(b["start_s"]) if b.get("start_s") is not None else None,
            max_in_s=float(b["max_in_s"]) if b.get("max_in_s") is not None else None,
            focus_x=float(b.get("focus_x", 0.5)),
            focus_y=float(b.get("focus_y", 0.5)),
            blur_regions=b.get("blur_regions"),
            sdr_dir=sdr_dir,
        )
        warning = first_pictures.look(prep_dst, bid, float(b.get("start_s") or 0.0), spd, fps)
        if warning:
            print(f"[warn] {warning}", flush=True)
        if use_b_pblur:
            pb_work = work / f"broll_pblur_{bid}"
            pb_work.mkdir(parents=True, exist_ok=True)
            run_privacy_blur(
                src_mp4=prep_dst,
                dst_mp4=bdst,
                work_dir=pb_work,
                config=b_pblur,
                width=width,
                height=height,
                fps=fps,
            )
            print(f"[broll] Prepped {bid}.mp4 ({spd}x -> {fps}fps + person-matte blur)", flush=True)
        else:
            print(f"[broll] Prepped {bid}.mp4 ({spd}x -> {fps}fps)", flush=True)
        _mark_made(bdst, clip_recipe)

    # Optional: auto-extract the raw stretch for any raw_vs_edited_wipe shot
    shots_for_props: list[dict[str, Any]] = []
    for idx, s in enumerate(effective_plan["shots"]):
        sc = dict(s)
        if sc.get("kind") == "raw_vs_edited_wipe" and not sc.get("rawClip"):
            raw_clip_name = f"raw_wipe_{idx}"
            raw_clip_dst = clips_dir / f"{raw_clip_name}.mp4"
            src_t0 = map_timeline_to_source(float(sc["t0"]), timeline)
            dur_w = float(sc["t1"]) - float(sc["t0"])
            vf_raw = _build_aroll_vf(width=width, height=height, fps=fps, note=note)
            run_cmd([
                "ffmpeg", "-v", "error", "-y",
                "-ss", f"{src_t0:.4f}", "-t", f"{dur_w + 0.15:.4f}",
                "-i", str(video_path), "-map", "0:v:0", "-an",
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

    # Is a face in a scene under the words of which the plan says nothing? The final check has to know
    if headline_panel.is_enabled(effective_plan) and faces.available():
        effective_plan = faces.look(effective_plan, faces.prepared(effective_plan, public_dir / "spine.mp4", clips_dir), check_boxes=False).plan

    # Dark or light letters: looked up in the finished pieces of footage, for every page and for the logo in every shot
    effective_plan = ink_choice.fill_in(effective_plan, public_dir / "spine.mp4", clips_dir)
    for prepared, inked in zip(shots_for_props, effective_plan["shots"]):
        prepared["logoInk"] = inked.get("logoInk", "light")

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

    panel_logos: dict[str, str] = {}
    panel_logo = (effective_plan.get("headline_panel") or {}).get("logo") if headline_panel.is_enabled(effective_plan) else None
    for ink, key in (("light", "path"), ("dark", "dark_path")) if panel_logo else ():
        logo_src = resolve_asset_path(str(panel_logo[key]), plan_dir, assets_dir)
        panel_logos = {**panel_logos, ink: f"panel-logo-{ink}{logo_src.suffix.lower() or '.png'}"}
        shutil.copy2(logo_src, public_dir / panel_logos[ink])

    end_cta_props: dict[str, Any] | None = None
    end_cta_cfg = effective_plan.get("end_cta")
    end_card_start_s: float | None = None
    if isinstance(end_cta_cfg, dict) and end_cta_cfg.get("enabled", True):
        # a card is on unless the plan switches it off, and the template draws only what says so itself
        end_cta_props = {**{k: v for k, v in end_cta_cfg.items() if k != "logo_ratio"}, "enabled": True, "mode": str(end_cta_cfg.get("mode", "top_card")),
                         **end_card.timing(effective_plan)}
        for snake_k, camel_k in (
            ("logo_width", "logoWidth"),
            ("tagline_size", "taglineSize"),
            ("title_size", "titleSize"),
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
        "headline_panel_enabled": headline_panel.is_enabled(effective_plan),
        "end_card_start_s": end_card_start_s,
        "privacy_blur_enabled": use_pblur,
        "audio_crossfade_ms": voice.crossfade_ms,
        "pause_tightening": pause_tightening_report,
        "audio": {"integrated_lufs": voice.lufs, "true_peak_dbfs": voice.true_peak},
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
        "headlinePanel": headline_panel.panel_props(effective_plan, panel_logos),
        "captionY": caption_top(effective_plan),
        "captionScale": float(effective_plan.get("caption_scale", 1.0)),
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
        "-i", str(voice.wav),
        "-map", "0:v:0", "-map", "1:a:0",
        "-vf", FINAL_COLOR_FILTER,
        "-c:v", "libx264", "-preset", "medium", "-crf", str(crf),
        "-profile:v", "high", "-pix_fmt", "yuv420p",
        "-color_range", "tv",
        "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709",
        "-x264-params", "colorprim=bt709:transfer=bt709:colormatrix=bt709",
        *sound.PACKED,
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
