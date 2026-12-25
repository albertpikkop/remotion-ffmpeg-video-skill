"""A rehearsal of the plan before the long render: whatever the finished video would fail on is found here, in seconds.

Without the files only what stands in the plan can be checked. With them the pauses are really taken out, the sound is
really made and measured, every clip is compared with its place, and faces are looked for. For the finished video only
that is left what nothing else can show: what Whisper hears in it, and that every picture was drawn.
"""
from __future__ import annotations

import importlib.util
import math
import re
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, NamedTuple

import caption_letters
import cut_plan
import end_card
import faces
import first_pictures
import headline_panel
import qa
import screen_place
import sound
from color_convert import ONLY_ON_A_MAC, apple_converter_available, apple_tools_available
from privacy_blur import MATTE_SWIFT
from schema import resolve_asset_path
from spine import _build_aroll_vf, probe_video

STILL_S = 0.5  # a picture that stands still for so long counts as frozen in the final check
CLIPS_AT_ONCE = 4


class Found(NamedTuple):
    errors: list[str]
    warnings: list[str]


class Files(NamedTuple):
    """Everything the plan points to on this disk."""

    recording: Path
    info: dict[str, Any]
    clips: dict[str, dict[str, Any]]  # what the plan asks of every clip
    clip_paths: dict[str, Path]
    clip_info: dict[str, dict[str, Any]]


def _fps(plan: dict[str, Any]) -> int:
    return int(plan.get("fps", 30))


# ---------- what the plan alone shows ----------

def _card_frame(plan: dict[str, Any]) -> int | None:
    card = end_card.card_of(plan)
    return screen_place.frame_at(card["start_s"], _fps(plan)) if card is not None and end_card.is_full_card(plan) else None


def _page_errors(plan: dict[str, Any]) -> list[str]:
    """Pages that run into the end card, and words that come up too late to be read."""
    fps, card, errors = _fps(plan), _card_frame(plan), []
    for i, page in enumerate(plan["headline_panel"]["pages"]):
        end = float(page["t1"])
        if card is not None and screen_place.frame_at(end, fps) > card + 1:
            errors.append(f"headline_panel.pages[{i}] stays until {end:.3f}s, but the end card covers it from {card / fps:.3f}s on. End it there.")
        last_look = math.ceil(end * fps - 2 - 1e-6)
        late = [str(w["text"]) for w in [*(page.get("items") or []), *(page.get("words") or [])] if round(float(w["t"]) * fps) + 1 > last_look]
        if late:
            errors.append(f"headline_panel.pages[{i}]: {', '.join(late)} comes up less than {3 / fps:.2f}s before the page ends. Nobody could read it.")
    return errors


def _caption_errors(plan: dict[str, Any]) -> list[str]:
    fade = int((plan.get("qa") or {}).get("max_caption_fade_in_frames", 3))
    theme = plan.get("theme") or {}
    odd = [f"theme.{key} ({theme[key]!r}) must be a colour like #FFE56B: the captions are looked for in exactly that colour."
           for key in caption_letters.COLOURS if theme.get(key) is not None and not caption_letters.HEX.match(str(theme[key]))]
    return [*odd, *caption_letters.strange_letters(plan), *caption_letters.never_readable(plan, fade)]


def _changes(plan: dict[str, Any]) -> list[float]:
    """Every moment at which something comes up or goes away on top of the picture."""
    panel = plan["headline_panel"] if headline_panel.is_enabled(plan) else {}
    pages = panel.get("pages") or []
    timed = [*(plan.get("captions") or []), *(plan.get("fact_cards") or []), *pages, *((panel.get("tag") or {}).get("parts") or [])]
    words = [w for page in pages for w in [*(page.get("items") or []), *(page.get("words") or [])]]
    card = end_card.card_of(plan)
    return sorted([float(x[k]) for x in timed for k in ("t0", "t1")] + [float(w[k]) for w in words for k in ("t", "tick_t") if w.get(k) is not None]
                  + ([float(card["start_s"])] if card else []))


def _still_for(plan: dict[str, Any], start: float, end: float) -> float:
    """The longest time between start and end in which nothing on top of the picture changes."""
    edges = [start, *(t for t in _changes(plan) if start < t < end), end]
    return max(b - a for a, b in zip(edges, edges[1:]))


def _end_errors(plan: dict[str, Any], timeline: dict[str, Any]) -> list[str]:
    """After his last word his last picture is held. Without any movement the final check calls it frozen."""
    fps, card = timeline["fps"], _card_frame(plan)
    first = timeline["total_frames"] - timeline["end_hold_frames"]
    last = timeline["total_frames"] if card is None else min(card, timeline["total_frames"])
    for n, shot in enumerate(plan["shots"]):
        start, end = max(first, screen_place.frame_at(shot["t0"], fps)), min(last, screen_place.frame_at(shot["t1"], fps))
        zoom = screen_place.zoom_range(shot)
        if shot["kind"] not in ("talking", "end_hold") or abs(zoom[1] - zoom[0]) > 1e-3 or start >= end:
            continue
        held = _still_for(plan, start / fps, end / fps)
        if held > STILL_S - 1.5 / fps:
            return [f"The video stands still for {held:.1f}s at its end: after his last word his last picture is held (shots[{n}]). Give that shot a slow zoom "
                    f"(scaleFrom and a different scaleTo), end_hold_s below {STILL_S}, or let a scene or the end card begin there."]
    return []


def _gap_errors(plan: dict[str, Any], fps: int) -> list[str]:
    """Black pictures before the last card: the footage is gone, and the card does not cover the screen yet."""
    timing = end_card.timing(plan)
    if not timing:
        return []
    covers, last_shot = timing["coversFrame"], screen_place.frame_at(plan["shots"][-1]["t1"], fps)
    footage = min(last_shot, timing["footageUntil"]) if headline_panel.is_enabled(plan) else last_shot
    return [] if footage >= covers else [f"The video would be black from {footage / fps:.2f}s to {covers / fps:.2f}s: the footage is gone, and the last card (end_cta) "
                                         "does not cover the picture yet. The footage has to stay under the card until then."]


def _strange_words(plan: dict[str, Any]) -> list[str]:
    """Letters another font would have to stand in for: they come out uneven, and no check could look for them."""
    card = end_card.card_of(plan) or {}
    texts = [*(headline_panel.panel_texts(plan) if headline_panel.is_enabled(plan) else []),
             *((f"end_cta.{key}", str(card[key])) for key in ("badge", "title", "tagline", "sub", "url", "phone", "handle") if card.get(key))]
    odd = [(name, text, caption_letters.cannot_draw(text)) for name, text in texts]
    return [f"{name} ({text!r}): the font has no {letters!r}. Write it in Roman letters." for name, text, letters in odd if letters]


def _short_card(plan: dict[str, Any], timeline: dict[str, Any]) -> list[str]:
    """In an ad the last card has to stand long enough to be read and tapped."""
    if plan.get("placement") != "ad" or not end_card.is_full_card(plan):
        return []
    stands = timeline["total_seconds"] - float(end_card.card_of(plan)["start_s"])
    return [] if stands >= end_card.LEAST_S - 0.5 / _fps(plan) else [
        f"The last card stands for {stands:.1f}s, in an ad it needs at least {end_card.LEAST_S:g}s. Make end_hold_s longer (in a short plan: card_s)."]


def _on_paper(plan: dict[str, Any], timeline: dict[str, Any]) -> list[str]:
    """Everything that can be worked out without a picture. plan: with the pauses taken out, where the recording is there."""
    area = qa.evaluate_safe_area(plan, width=int(plan.get("width", 1080)), height=int(plan.get("height", 1920)))
    outside = [found for found in area["violations"] if found not in area["face_clearance"]["not_looked_at"]]  # scenes are looked at later, with the files
    pages = _page_errors(plan) if headline_panel.is_enabled(plan) else []
    return [*outside, *pages, *_strange_words(plan), *_caption_errors(plan), *end_card.colour_errors(plan), *_short_card(plan, timeline), *_gap_errors(plan, timeline["fps"]), *_end_errors(plan, timeline)]


# ---------- the files ----------

def _pair(value: Any) -> tuple[float, float] | None:
    try:
        start, end = (float(v) for v in value)
    except (TypeError, ValueError):
        return None
    return (start, end) if 0 <= start < end else None


def _crop_errors(plan: dict[str, Any], info: dict[str, Any]) -> list[str]:
    wide, tall, errors = info["upright_width"], info["upright_height"], []
    for i, piece in enumerate(plan["pieces"]):
        crop = piece.get("crop")
        if not crop:
            continue
        x, y = (float(crop[k]) if re.fullmatch(r"-?\d+(\.\d+)?", str(crop[k]).strip()) else 0.0 for k in ("x", "y"))
        if x < 0 or y < 0 or x + int(crop["w"]) > wide or y + int(crop["h"]) > tall:
            errors.append(f"pieces[{i}].crop reaches outside the recording ({wide}x{tall}).")
    return errors


def _screen_errors(plan: dict[str, Any], length: float) -> list[str]:
    """What the two steps need that take a screen behind him out of the picture."""
    errors: list[str] = []
    still = plan.get("still_screen") or {}
    if still.get("enabled") and importlib.util.find_spec("cv2") is None:
        errors.append("still_screen needs OpenCV (the Python package opencv-python-headless), and it is not installed here.")
    if still.get("enabled") and float(still["empty_at"]) > length - 0.1:
        errors.append(f"still_screen.empty_at ({still['empty_at']}) lies after the end of the recording ({length:.2f}s).")
    blurred = [name for name, cfg in [("privacy_blur", plan.get("privacy_blur")), *((f"broll '{b.get('id')}' privacy_blur", b.get("privacy_blur")) for b in plan.get("broll") or [])]
               if isinstance(cfg, dict) and cfg.get("enabled")]
    if blurred and not apple_tools_available(MATTE_SWIFT):
        errors.append(f"{', '.join(blurred)}: finding the person uses Apple Vision and runs on a Mac only.")
    return errors


def _recording_errors(plan: dict[str, Any], info: dict[str, Any], name: str) -> list[str]:
    length, errors = float(info["duration_s"]), []
    if not info["audio"]["codec"]:
        errors.append(f"{name} has no sound: the cuts, the loudness and the final check all need his voice.")
    if info["is_hdr"] and not apple_converter_available():
        errors.append(f"{name} {ONLY_ON_A_MAC}")
    for i, piece in enumerate(plan["pieces"]):
        end = float(piece["start"]) + int(piece["frames"]) / _fps(plan) if piece.get("frames") is not None else float(piece["end"])
        if end > length + 0.5 / _fps(plan):
            errors.append(f"pieces[{i}] ends at {end:.3f}s, but the recording is only {length:.3f}s long.")
    window = plan["source"].get("room_tone_window")
    if window is not None and ((asked := _pair(window)) is None or asked[1] > length):
        errors.append(f"source.room_tone_window ({window!r}) must be [start, end] in seconds of the recording ({length:.2f}s long).")
    if any(len(row) != 3 or not all(isinstance(v, (int, float)) for v in row) if isinstance(row, (list, tuple)) else True for row in plan.get("face_track") or []):
        errors.append("face_track must be a list of [time, x, y].")
    return [*errors, *_crop_errors(plan, info), *_screen_errors(plan, length)]


def _logo_errors(plan: dict[str, Any], plan_dir: Path, assets_dir: Path | None) -> list[str]:
    """Every logo the video takes: it has to be there, and it has to be a picture."""
    card, corner = end_card.card_of(plan) or {}, plan.get("brand_logo") or {}
    large = (plan["headline_panel"].get("logo") or {}) if headline_panel.is_enabled(plan) else {}
    wanted = {"end_cta.logo_path": card.get("logo_path"), "brand_logo.path": corner.get("path") if corner.get("enabled") else None,
              "headline_panel.logo.path": large.get("path"), "headline_panel.logo.dark_path": large.get("dark_path")}
    errors: list[str] = []
    for name, asked in wanted.items():
        path = resolve_asset_path(str(asked), plan_dir, assets_dir) if asked else None
        if path is None:
            continue
        try:
            end_card.picture_ratio(path)
        except (OSError, ValueError, ZeroDivisionError) as error:
            errors.append(f"{name} file not found: {path}" if not path.is_file() else f"{name} ({path.name}) cannot be used as a logo: {error}")
    return errors


def _clips_used(plan: dict[str, Any]) -> list[tuple[int, str]]:
    """(shot, clip) for every clip that is on the screen."""
    needed = {"letterbox_3box": ("clip", "clip2"), "raw_vs_edited_wipe": ("rawClip",)}
    return [(n, str(shot[key])) for n, shot in enumerate(plan["shots"]) for key in needed.get(shot["kind"], ("clip",)) if shot.get(key)]


def _clip_length_errors(plan: dict[str, Any], files: Files) -> list[str]:
    """A clip has to last as long as its place on the timeline, slowed down or sped up as the plan asks."""
    fps, errors = _fps(plan), []
    for n, name in _clips_used(plan):
        if name not in files.clips:
            errors.append(f"shots[{n}] uses the clip '{name}', which is not in broll.")
            continue
        asked, length = files.clips[name], float(files.clip_info[name]["duration_s"])
        start, most = float(asked.get("start_s") or 0.0), asked.get("max_in_s")
        window = max(0.0, length - start) if most is None else min(float(most), max(0.0, length - start))
        speed = float(asked.get("speed", 0.7))
        shot = plan["shots"][n]
        slot = screen_place.frame_at(shot["t1"], fps) - screen_place.frame_at(shot["t0"], fps)
        has = math.floor(window / speed * fps + 0.5)
        if has < slot - 1:
            errors.append(f"broll '{name}' is too short for shots[{n}]: it lasts {has / fps:.2f}s at speed {speed:g} (from {start:g}s, {window:.2f}s of footage), "
                          f"its place is {slot / fps:.2f}s long. Start it earlier, slow it down, or shorten the shot.")
    return errors


def _look(source: Path, start: float, seconds: float, speed: float, fps: int) -> tuple[list[tuple[float, float]], list[tuple[float, float]]]:
    """Where a stretch of a clip stands still and where it is black, in seconds of the video, by the rules of the final check."""
    said = subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostats", "-ss", f"{start:.4f}", "-t", f"{seconds:.4f}", "-i", str(source), "-an", "-vf",
         f"setpts=(PTS-STARTPTS)/{speed:.4f},fps={fps},scale=540:-2,format=yuv420p,freezedetect=n=0.003:d={STILL_S},blackdetect=d=0.1:pix_th=0.10", "-f", "null", "-"],
        capture_output=True, text=True, stdin=subprocess.DEVNULL).stderr
    ends = [float(v) for v in re.findall(r"freeze_end: ?([\d.]+)", said)] + [seconds / speed]
    still = [(float(a), b) for a, b in zip(re.findall(r"freeze_start: ?([\d.]+)", said), ends)]
    return still, [(float(a), float(b)) for a, b in re.findall(r"black_start:([\d.]+) black_end:([\d.]+)", said)]


def _clip_picture_errors(plan: dict[str, Any], files: Files) -> list[str]:
    """A scene that stands still or is black for a moment."""
    fps = _fps(plan)

    def problem(job: tuple[int, str]) -> str | None:
        n, name = job
        shot, asked = plan["shots"][n], files.clips[name]
        t0, slot, speed = float(shot["t0"]), float(shot["t1"]) - float(shot["t0"]), float(asked.get("speed", 0.7))
        still, black = _look(files.clip_paths[name], float(asked.get("start_s") or 0.0), slot * speed, speed, fps)
        if black:
            return f"broll '{name}' is black from {black[0][0]:.2f}s to {black[0][1]:.2f}s of shots[{n}]. Take another stretch of it."
        zoom = screen_place.zoom_range(shot)
        moves = not headline_panel.is_enabled(plan) or abs(zoom[1] - zoom[0]) > 1e-3  # the classic scenes always grow a little
        held = max((_still_for(plan, t0 + a, t0 + min(b, slot)) for a, b in still if a < slot), default=0.0)
        return None if moves or held < STILL_S else (f"broll '{name}' stands still for {held:.1f}s in shots[{n}]: the final check would call the video frozen. "
                                                     "Give the shot zoomFrom and a different zoomTo, or take a stretch in which something moves.")

    jobs = [(n, name) for n, name in _clips_used(plan) if plan["shots"][n]["kind"] == "broll_full"]
    with ThreadPoolExecutor(max_workers=CLIPS_AT_ONCE) as pool:
        return [found for found in pool.map(problem, jobs) if found]


def _first_pictures(plan: dict[str, Any], files: Files) -> Found:
    """A scene that begins with a flash. Not for HDR clips: those are only seen as they will be once Apple's converter made them, in the render."""
    used = sorted({name for _, name in _clips_used(plan)})

    def one(name: str) -> tuple[str | None, str | None]:
        asked = files.clips[name]
        start, speed = float(asked.get("start_s") or 0.0), float(asked.get("speed", 0.7))
        light = first_pictures.brightness(files.clip_paths[name], _fps(plan), start, speed, (float(asked.get("focus_x", 0.5)), float(asked.get("focus_y", 0.5))))
        try:
            return None, first_pictures.judge(light, name, start, speed, _fps(plan))
        except first_pictures.SceneFlashes as flash:
            return str(flash), None

    with ThreadPoolExecutor(max_workers=CLIPS_AT_ONCE) as pool:
        found = list(pool.map(one, [name for name in used if not files.clip_info[name]["is_hdr"]]))
    return Found([error for error, _ in found if error], [warning for _, warning in found if warning])


def _slow_clips(plan: dict[str, Any], files: Files) -> list[str]:
    """Slowed down so far that pictures have to be shown twice: the scene judders."""
    out: list[str] = []
    for name in sorted({name for _, name in _clips_used(plan)}):
        has, speed = float(files.clip_info[name]["fps"]), float(files.clips[name].get("speed", 0.7))
        if has * speed < _fps(plan) - 0.5:
            out.append(f"broll '{name}' judders: a clip with {has:g} pictures a second at speed {speed:g} gives only {has * speed:.0f}, the video needs {_fps(plan)}, so some stand twice. "
                       f"Take speed {min(1.0, _fps(plan) / has):.2f} or more.")
    return out


def _raw_footage(plan: dict[str, Any], timeline: dict[str, Any], files: Files) -> faces.Still:
    """Pictures of what will stand under the words, taken straight from the recordings."""
    fps, wide = _fps(plan), faces.LOOK
    tall = int(round(wide * int(plan.get("height", 1920)) / int(plan.get("width", 1080)) / 2)) * 2

    def still(index: int, frame: int, out: Path) -> None:
        shot = plan["shots"][index]
        if shot["kind"] == "broll_full":
            asked, source = files.clips[str(shot["clip"])], files.clip_paths[str(shot["clip"])]
            at = float(asked.get("start_s") or 0.0) + (frame - screen_place.frame_at(shot["t0"], fps)) / fps * float(asked.get("speed", 0.7))
            look = (f"scale={wide}:{tall}:force_original_aspect_ratio=increase,"
                    f"crop={wide}:{tall}:(iw-{wide})*{float(asked.get('focus_x', 0.5)):.4f}:(ih-{tall})*{float(asked.get('focus_y', 0.5)):.4f}")
        else:
            piece = next((p for p in timeline["pieces"] if frame / fps < p["out_end"] - 1e-4), timeline["pieces"][-1])
            source, look = files.recording, _build_aroll_vf(wide, tall, fps, piece.get("crop"))
            at = min(piece["src_end"] - 1.0 / fps, piece["src_start"] + max(0.0, frame / fps - piece["out_start"]))
        done = subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{max(0.0, at):.4f}", "-i", str(source), "-frames:v", "1", "-vf", look, str(out)],
                              stdin=subprocess.DEVNULL, capture_output=True, text=True)
        if done.returncode != 0 or not out.is_file():
            raise RuntimeError(f"No picture at {at:.2f}s of {source.name}: {done.stderr.strip()[-300:]}")

    return still


def _face_errors(plan: dict[str, Any], timeline: dict[str, Any], files: Files) -> list[str]:
    """Look at the footage under the words: is his face where the plan says, and is one in the scenes nobody has looked at?"""
    if not headline_panel.is_enabled(plan):
        return []
    if not faces.available():
        return [f"shots[{n}]: words stand over this scene, and nobody says whether a face is under them. This machine cannot look (that needs a Mac): "
                f"give the shot a faceBox, or \"faceBox\": \"{headline_panel.NOBODY}\"." for n in headline_panel.unseen_scenes(plan)]
    seen = faces.look(plan, _raw_footage(plan, timeline, files))
    return [*seen.errors, *headline_panel.face_errors(seen.plan)]


# ---------- the sound, really made ----------

def _join_errors(heard: dict[str, Any], timeline: dict[str, Any], limits: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    for cut, before, after in zip(heard["cuts"], timeline["pieces"], timeline["pieces"][1:]):
        where = f"The join at {cut['cut_time_s']:.2f}s ('{before['id']}' to '{after['id']}', {before['src_end']:.2f}s of the recording)"
        if cut["clipped"]:
            errors.append(f"{where} cuts into his voice: {cut['acoustic_pre_gap_ms']} ms of quiet before it, {cut['acoustic_post_gap_ms']} ms after it.")
        elif cut["dead_air_excess"]:
            errors.append(f"{where} is quiet for {cut['acoustic_total_gap_ms']} ms, the most is {limits['max_cut_gap_ms']}. "
                          f"End '{before['id']}' at {before['src_end'] - (cut['acoustic_total_gap_ms'] - limits['max_cut_gap_ms'] + 20) / 1000:.2f}, or ask for the pause with beat_ms.")
    joins = [c["cut_time_s"] for c in heard["cuts"] if c["dead_air_excess"]]
    return [*errors, *(f"It is quiet for {s['duration_ms']} ms from {s['start_s']:.2f}s to {s['end_s']:.2f}s, the most is {limits['max_silence_ms']}. "
                       "Take the pause out (source.pause_tightening), or ask for it with beat_ms."
                       for s in heard["silences_over_max"] if not any(s["start_s"] - 0.02 <= t <= s["end_s"] + 0.02 for t in joins))]


def _hold_errors(heard: dict[str, Any], limits: dict[str, Any]) -> list[str]:
    if heard["end_hold_pass"]:
        return []
    most = limits["max_end_hold_s"]
    ask = f"between 0.15s and {most}s" if most is not None else "at least 0.15s"
    return [f"The end does not fit: {heard['face_tail_acoustic_s']:.2f}s between his last word and the end card or the end (needed: {ask}), and "
            f"{heard['end_tail_acoustic_s']:.2f}s until the video is over (least {limits['min_end_hold_s']}s). Change end_hold_s, or start_s of the end card."]


def _sound_errors(plan: dict[str, Any], timeline: dict[str, Any], files: Files) -> list[str]:
    """Make the sound of the finished video and put it to the same test. Only what Whisper hears has to wait for the render."""
    card = _card_frame(plan)
    limits = qa.sound_limits(plan.get("qa") or {}, {**timeline, "end_card_start_s": None if card is None else float(end_card.card_of(plan)["start_s"])})
    with tempfile.TemporaryDirectory(prefix="sound-") as folder:
        work = Path(folder)
        made = sound.build(plan, timeline, files.recording, float(files.info["duration_s"]), work)
        packed = sound.packed(made.wav, work / "final.m4a")
        lufs, peak = sound.loudness(packed)
        samples = qa.read_sound(packed, work / "final_16k.wav")
    heard = qa.evaluate_sound(samples, None, timeline["total_frames"] / timeline["fps"], limits)
    level = [] if qa.loudness_ok(lufs, peak) else [f"The sound comes out at {lufs:.1f} LUFS with peaks of {peak:.1f} dBFS. It has to be between -16 and -12.5 LUFS with "
                                                   "peaks under -1.0: change source.audio_polish (target_lufs -14, true_peak_db -1.5)."]
    return [*_join_errors(heard, timeline, limits), *_hold_errors(heard, limits), *level]


# ---------- all of it ----------

def _numbered(plan: dict[str, Any]) -> dict[str, Any]:
    """The plan with a number in every caption and card, so that two with the same words stay apart when it is cut."""
    return {**plan, **{key: [{**one, "number": i} for i, one in enumerate(plan[key])] for key in ("captions", "fact_cards") if plan.get(key)}}


def _lost(plan: dict[str, Any], cut: cut_plan.Cut) -> list[str]:
    """What the plan asks for and what is gone once the pauses are taken out. cut: made from the numbered plan."""
    errors: list[str] = []
    for key, words, advice in (("captions", "text", " Give it to the words it belongs to."), ("fact_cards", "headline", "")):
        kept = {one["number"] for one in cut.plan.get(key) or []}
        errors += [f"{key}[{i}] ({str(one[words])!r}) lies in a pause that is taken out: nobody would see it.{advice}"
                   for i, one in enumerate(plan.get(key) or []) if i not in kept]
    return errors


def _with_files(plan: dict[str, Any], plan_dir: Path, assets_dir: Path | None) -> Found:
    recording = resolve_asset_path(str(plan["source"]["path"]), plan_dir, assets_dir)
    info = probe_video(recording)
    errors = [*_recording_errors(plan, info, recording.name), *_logo_errors(plan, plan_dir, assets_dir)]
    clips = {str(b["id"]): b for b in plan.get("broll") or []}
    paths = {name: resolve_asset_path(str(b["path"]), plan_dir, assets_dir) for name, b in clips.items()}
    files = Files(recording, info, clips, paths, {name: probe_video(path) for name, path in paths.items()})
    errors += [f"{paths[name].name} {ONLY_ON_A_MAC}" for name, found in files.clip_info.items() if found["is_hdr"] and not apple_converter_available()]
    if errors:
        return Found(errors, [])
    try:
        cut = cut_plan.cut(_numbered(plan), recording, info["duration_s"])
    except ValueError as error:  # a word swap that has no time left, named by word_swap.py
        return Found([str(error)], [])
    logo = end_card.logo_path(cut.plan)
    ready = end_card.with_logo_size(cut.plan, resolve_asset_path(logo, plan_dir, assets_dir) if logo else None)
    errors = [*_lost(plan, cut), *_clip_length_errors(ready, files), *_on_paper(ready, cut.timeline)]
    if headline_panel.is_enabled(ready) and not errors:
        errors = headline_panel.validate_panel(ready, cut.timeline["total_seconds"])
    if errors:
        return Found(errors, [])
    with ThreadPoolExecutor(max_workers=3) as pool:
        beginnings = pool.submit(_first_pictures, ready, files)
        looks = [pool.submit(look, ready, cut.timeline, files) for look in (_face_errors, _sound_errors)]
        looks = [*looks, pool.submit(_clip_picture_errors, ready, files)]
        flashes, jumps = beginnings.result()
        return Found([*flashes, *(error for done in looks for error in done.result())], [*_slow_clips(ready, files), *jumps])


def run(plan: dict[str, Any], plan_dir: Path, assets_dir: Path | None = None, check_files: bool = True) -> Found:
    """plan: one that has passed every other check already."""
    if check_files:
        return _with_files(plan, plan_dir, assets_dir)
    cut = cut_plan.cut(plan)
    scenes = headline_panel.unseen_scenes(cut.plan) if headline_panel.is_enabled(plan) else []
    look = f" Nobody says whether a face is in the scenes under the words (shots {', '.join(map(str, scenes))})." if scenes else ""
    return Found(_on_paper(cut.plan, cut.timeline), ["Checked on paper only. Clip lengths, the logo, faces and the sound are checked when the files are there." + look])
