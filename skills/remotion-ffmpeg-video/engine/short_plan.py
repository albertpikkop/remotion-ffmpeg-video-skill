"""A short plan for an ad with large words: the lines he keeps, the words shown and the clips. Everything else is the ready look.

All seconds in it are seconds of the recording. This module turns it into the full edit-plan.json: places, sizes, cuts between
two sizes of him, the row with the logo, the last card and the checks. His face is looked for in the recording itself.
How to write one: SHORT-PLAN.md.
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import median
from typing import Any, Callable

import faces
import notes
from caption_letters import cannot_draw
from end_card import LEAST_S
from schema import compute_timeline, map_source_to_timeline

FPS, WIDTH, HEIGHT = 30, 1080, 1920
SIZES = {"wide": (1.0, 1.018), "close": (1.2, 1.22)}  # two sizes that are clearly two sizes: less looks like a twitch at a cut
CHIN = 968  # his chin stays above this line, and the words begin under it
CHIN_AFTER_CROP = 930
WORDS, LIST_ROW, SENTENCE_ROW = [65, 985, 1015, 1178], [65, 985, 1015, 1062], [65, 1070, 1015, 1178]
ROW_LOGO, ROW_TAG = [65, 1193, 283, 55], {"size": 38, "y": 1236}
MAX_SIZE, SCENE_WORD_LEAD_S = 104, 0.07
LOOKS_PER_S = 2.5
CARD = {"enabled": True, "mode": "end_card", "style": "dark", "tagline_size": 42, "title_size": 144, "button": False, "logo_width": 540,
        "bg_color": "#0A1C14", "text_color": "#FAF1E4", "accent_color": "#E78B2F"}
KNOWN = {"name", "title", "recording", "logo", "lines", "scenes", "row", "card", "card_s", "still_screen", "spoken", "banned_terms", "language", "more"}
KNOWN_LINE = {"id", "from", "to", "size", "cut_at", "runs_on", "beat_ms", "show"}
KNOWN_SWAP = {"how", "to", "tone", "hit_t", "land_t", "push"}
KNOWN_PAGE = {"show", "at", "list", "ticks", "note", "swap", "max_size", "box"}
KNOWN_SCENE = {"clip", "clip_from", "from", "to", "speed", "hide_row", "face", "focus_x", "focus_y", "zoom", "blur_regions", "privacy_blur"}


class ShortPlanError(ValueError):
    """Something in the short plan that he who wrote it has to change."""


# ---------- words ----------

def words_of(said: str) -> list[dict[str, Any]]:
    """'One@8.95 ==free==@9.2 / <hour>@9.6': every word with its second. ==key==, <red>, {green}, / a new line."""
    out: list[dict[str, Any]] = []
    key = False
    for raw in said.split():
        if raw == "/":
            if not out:
                raise ShortPlanError(f"a page cannot begin with '/': {said!r}")
            out = [*out[:-1], {**out[-1], "br": True}]
            continue
        text, _, second = raw.rpartition("@")
        try:
            at = float(second)
        except ValueError:
            raise ShortPlanError(f"{raw!r} has no second. Write every word as word@12.34 (seconds of the recording): {said!r}") from None
        key = key or text.startswith("==")
        tone = {"<": "bad", "{": "good"}.get(text[:1])
        out = [*out, {"text": text.strip("<>{}").replace("==", "").replace("_", " "), "t": at, "key": key, **({"tone": tone} if tone else {})}]
        key = key and not text.rstrip(".,?!").endswith("==")
    if not out:
        raise ShortPlanError("a page without words")
    return out


def _unknown(entry: dict[str, Any], known: set[str], where: str) -> None:
    odd = sorted(set(entry) - known)
    if odd:
        raise ShortPlanError(f"{where}: {', '.join(odd)} is not a setting (known: {', '.join(sorted(known))}).")


def _seconds(value: Any, where: str) -> float:
    """A number, or a message that says which one is none."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ShortPlanError(f"{where} has to be a number of seconds without quotation marks, not {value!r}.")
    return float(value)


def _rising(words: list[dict[str, Any]], where: str) -> None:
    """Two words may come up together, but none before the one to its left."""
    for before, after in zip(words, words[1:]):
        if after["t"] < before["t"]:
            raise ShortPlanError(f"{where}: {after['text']!r} at {after['t']} stands after {before['text']!r} at {before['t']}. Write the words in the order he says them.")


def _letters(text: Any, where: str) -> None:
    odd = cannot_draw(str(text))
    if odd:
        raise ShortPlanError(f"{where}: the font has no {odd!r} ({str(text)!r}). Write it in Roman letters, the way he spells it.")


def _check_swap(swap: Any, words: list[dict[str, Any]], where: str) -> None:
    if not isinstance(swap, dict):
        raise ShortPlanError(f"{where}.swap has to look like {{\"to\": \"CLOSED\", \"tone\": \"bad\", \"hit_t\": 11.2, \"land_t\": 11.4, \"push\": [760, -30]}}.")
    _unknown(swap, KNOWN_SWAP, f"{where}.swap")
    missing = [key for key in ("to", "hit_t", "land_t", "push") if key not in swap]
    if missing:
        raise ShortPlanError(f"{where}.swap needs {', '.join(missing)}: the new word, when his hand passes, when the new word lands, and [right, down] in pixels.")
    if swap.get("how", "knock") != "knock":
        raise ShortPlanError(f"{where}.swap: a short plan only knows how: knock.")
    hit, land = (_seconds(swap[key], f"{where}.swap.{key}") for key in ("hit_t", "land_t"))
    if not hit < land:
        raise ShortPlanError(f"{where}.swap: land_t ({land}) has to come after hit_t ({hit}).")
    if not (isinstance(swap["push"], list) and len(swap["push"]) == 2):
        raise ShortPlanError(f"{where}.swap.push has to be [right, down] in pixels.")
    for value in swap["push"]:
        _seconds(value, f"{where}.swap.push")
    if not words:
        raise ShortPlanError(f"{where}.swap needs words in show: the last one gives way.")


def _check_page(page: dict[str, Any], words: list[dict[str, Any]], items: list[dict[str, Any]], where: str) -> None:
    for text in (*(w["text"] for w in [*items, *words]), page.get("note") or "", (page["swap"].get("to") or "") if isinstance(page.get("swap"), dict) else ""):
        _letters(text, where)
    _rising(words, where)
    _rising(items, f"{where}.list")
    ticks = page.get("ticks")
    if ticks is not None:
        if not isinstance(ticks, list) or len(ticks) != len(items):
            raise ShortPlanError(f"{where}: {len(ticks) if isinstance(ticks, list) else 'no list of'} ticks for {len(items)} things in the list. Every thing needs its own tick.")
        for tick in ticks:
            _seconds(tick, f"{where}.ticks")
    if items and page.get("box"):
        raise ShortPlanError(f"{where}: box goes only with words. A list has its own place.")
    if items and page.get("swap"):
        raise ShortPlanError(f"{where}: swap goes only with words, not beside a list.")
    if page.get("swap") is not None:
        _check_swap(page["swap"], words, where)


def pages_of(short: dict[str, Any]) -> list[dict[str, Any]]:
    """Every page with the second of the recording at which it begins. The first page of a line begins with the line."""
    out: list[dict[str, Any]] = []
    for n, line in enumerate(short["lines"]):
        shown = line.get("show") or []
        for i, page in enumerate([shown] if isinstance(shown, (str, dict)) else shown):
            page = {"show": page} if isinstance(page, str) else page
            _unknown(page, KNOWN_PAGE, f"lines[{n}].show[{i}]")
            words = words_of(page["show"]) if page.get("show") else []
            items = words_of(page["list"]) if page.get("list") else []
            if not words and not items:
                raise ShortPlanError(f"lines[{n}].show[{i}] needs show or list.")
            _check_page(page, words, items, f"lines[{n}].show[{i}]")
            first = min(w["t"] for w in [*words, *items])
            for w in [*words, *items]:
                if not line["from"] - 0.05 <= w["t"] <= line["to"] + 0.05:
                    raise ShortPlanError(f"lines[{n}].show[{i}]: {w['text']!r} at {w['t']} is outside its line ({line['from']} to {line['to']}).")
            begins = page.get("at", line["from"] if i == 0 else max(line["from"], first - SCENE_WORD_LEAD_S))
            out = [*out, {**page, "begins": begins, "words": words, "items": items}]
    if not out:
        raise ShortPlanError("no line shows any words.")
    return out


def _page(page: dict[str, Any], t0: float, t1: float, at: Callable[[float], float]) -> dict[str, Any]:
    timed = [{**w, "t": min(max(at(w["t"]), t0), t1)} for w in page["words"]]
    out: dict[str, Any] = {"t0": t0, "t1": t1, "ink": "light"}
    if page["items"]:
        ticks = [{"tick_t": at(float(t))} for t in page.get("ticks") or []] or [{}] * len(page["items"])
        listed = [{"text": w["text"], "t": min(max(at(w["t"]), t0), t1), **tick} for w, tick in zip(page["items"], ticks)]
        out = {**out, "kind": "stack", "columns": min(3, len(listed)), "boxes": False, "box": LIST_ROW, "items": listed, "max_size": 64,
               **({"words": timed, "words_box": SENTENCE_ROW} if timed else {})}
    else:
        out = {**out, "kind": "phrase", "box": page.get("box", WORDS), "words": timed}
    if page.get("swap"):
        out = {**out, "swap": {"how": "knock", **page["swap"], "hit_t": at(page["swap"]["hit_t"]), "land_t": at(page["swap"]["land_t"])}}
    note = {"note": page["note"], "note_above": 57} if page.get("note") else {}
    return {**out, **note, **({"max_size": page["max_size"]} if page.get("max_size") else {})}


# ---------- his face ----------

def _looks(recording: Path, start: float, end: float, folder: Path) -> list[Path]:
    """Small pictures of a stretch, cut to the shape of the video. Only for finding his face, never shown."""
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{start:.3f}", "-t", f"{max(end - start, 0.1):.3f}", "-i", str(recording), "-an", "-vf",
                    f"fps={LOOKS_PER_S},scale={faces.LOOK}:{faces.LOOK * 16 // 9}:force_original_aspect_ratio=increase,crop={faces.LOOK}:{faces.LOOK * 16 // 9}",
                    str(folder / "%04d.png")], stdin=subprocess.DEVNULL, capture_output=True, check=True)
    return sorted(folder.glob("*.png"))


def his_head(found: list[list[list[float]]]) -> list[int] | None:
    """One box around his head in every picture, in pixels of the video. Vision's box ends at the lips or the chin and leaves out the hair."""
    grown = WIDTH / faces.LOOK
    boxes = []
    for seen in found:
        large = [f for f in seen if f[2] - f[0] >= faces.SMALL * 2 * faces.LOOK]
        if large:
            x0, y0, x1, y1 = (v * grown for v in max(large, key=lambda f: f[2] - f[0]))
            tall = y1 - y0
            boxes.append((x0 - 0.05 * tall, y0 - 0.3 * tall, x1 + 0.05 * tall, y1 + 0.12 * tall))
    if not boxes:
        return None
    return [round(max(0, min(b[0] for b in boxes))), round(max(0, min(b[1] for b in boxes))),
            round(min(WIDTH, max(b[2] for b in boxes))), round(min(HEIGHT, max(b[3] for b in boxes)))]


def find_heads(recording: Path, spans: list[tuple[float, float]], kept: Path) -> list[list[int] | None]:
    """His head in every stretch. Kept in a small file, so that a change of words costs nothing."""
    st = recording.stat()
    name = lambda span: hashlib.sha256(f"{recording}|{st.st_size}|{st.st_mtime_ns}|{span[0]:.2f}|{span[1]:.2f}|{LOOKS_PER_S}".encode()).hexdigest()[:16]  # noqa: E731
    known = notes.read(kept) or {}
    missing = [s for s in dict.fromkeys(spans) if name(s) not in known]
    with tempfile.TemporaryDirectory(prefix="heads-") as folder:
        def one(job: tuple[int, tuple[float, float]]) -> list[Path]:
            place = Path(folder) / str(job[0])
            place.mkdir()
            return _looks(recording, *job[1], place)
        with ThreadPoolExecutor(max_workers=4) as pool:
            pictures = list(pool.map(one, enumerate(missing)))
        found = faces.find([p for group in pictures for p in group])
    for span, group in zip(missing, pictures):
        known = {**known, name(span): his_head(found[:len(group)])}
        found = found[len(group):]
    if missing:
        notes.write(kept, known)
    return [known[name(s)] for s in spans]


def crop_for(heads: list[list[int] | None], size: tuple[int, int]) -> dict[str, int] | None:
    """Where his chin usually hangs lower than the words begin, a little is taken off the top, so that he moves up. size: of the recording, upright."""
    chins = [h[3] for h in heads if h]
    if not chins or median(chins) <= CHIN - 8:
        return None
    low = median(chins)
    off = HEIGHT * (low - CHIN_AFTER_CROP) / (HEIGHT - CHIN_AFTER_CROP)
    grown = max(WIDTH / size[0], HEIGHT / size[1])  # pixels of the video for one pixel of the recording
    middle = sum((h[0] + h[2]) / 2 for h in heads if h) / len(chins)
    tall = HEIGHT - off
    wide = tall * WIDTH / HEIGHT
    left = min(max(middle - wide / 2, 0), WIDTH - wide)
    edge = ((size[0] * grown - WIDTH) / 2, (size[1] * grown - HEIGHT) / 2)
    even = lambda v: int(v // 2 * 2)  # noqa: E731
    return {"x": even((left + edge[0]) / grown), "y": even((off + edge[1]) / grown), "w": even(wide / grown), "h": even(tall / grown)}


def after_crop(head: list[int] | None, crop: dict[str, int] | None, size: tuple[int, int]) -> list[int] | None:
    if head is None or crop is None:
        return head
    grown = max(WIDTH / size[0], HEIGHT / size[1])
    edge = ((size[0] * grown - WIDTH) / 2, (size[1] * grown - HEIGHT) / 2)
    x = [((v + edge[0]) / grown - crop["x"]) * WIDTH / crop["w"] for v in (head[0], head[2])]
    y = [((v + edge[1]) / grown - crop["y"]) * HEIGHT / crop["h"] for v in (head[1], head[3])]
    return [round(max(0, x[0])), round(max(0, y[0])), round(min(WIDTH, x[1])), round(min(HEIGHT, y[1]))]


# ---------- pictures ----------

def _spans(short: dict[str, Any]) -> list[dict[str, Any]]:
    """Every picture of him: a line, or a part of one where the plan cuts inside it."""
    out: list[dict[str, Any]] = []
    for line in short["lines"]:
        edges = [line["from"], *sorted(line.get("cut_at") or []), line["to"]]
        out = [*out, *({"from": a, "to": b, "size": line.get("size") if i == 0 else None, "carry": i == 0 and bool(out) and out[-1].get("runs_on")}
                       for i, (a, b) in enumerate(zip(edges, edges[1:])))]
        out = [*out[:-1], {**out[-1], "runs_on": bool(line.get("runs_on"))}]
    return out


def _talking(span: dict[str, Any], head: list[int] | None, before: str, t0: float, t1: float) -> tuple[dict[str, Any], str]:
    size = span["size"] or ("close" if before == "wide" else "wide")
    if head and head[3] > CHIN:
        size = "close"  # held at his chin, so that the words stay free
        if span["size"] == "wide":
            print(f"[note] {span['from']:.2f}s stays close although the plan says wide: his chin hangs so low here that the words would touch it", flush=True)
    least, most = SIZES[size]
    held = 50.0
    if size == "close" and head:
        held = min(100.0, max(0.0, round((most * head[3] - CHIN) / (most - 1) / HEIGHT * 100, 1)))
    shot = {"t0": t0, "t1": t1, "kind": "talking", "scaleFrom": least, "scaleTo": most, "origin": f"50% {held}%", **({"faceBox": head} if head else {})}
    return shot, size


def _with_scenes(shots: list[dict[str, Any]], scenes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The scenes laid over the pictures of him. What is left of a picture for less than 0.3 s goes to the scene."""
    for scene in scenes:
        cut: list[dict[str, Any]] = []
        t0, t1 = scene["t0"], scene["t1"]
        for shot in shots:
            if shot["t1"] > t0 > shot["t0"] and t0 - shot["t0"] < 0.3:
                t0 = shot["t0"]
            if shot["t0"] < t1 < shot["t1"] and shot["t1"] - t1 < 0.3:
                t1 = shot["t1"]
        for shot in shots:
            if shot["t0"] < t0:
                cut = [*cut, {**shot, "t1": min(shot["t1"], t0)}]
            if shot["t1"] > t1:
                cut = [*cut, {**shot, "t0": max(shot["t0"], t1)}]
        shots = sorted([*cut, {**scene, "t0": t0, "t1": t1}], key=lambda s: s["t0"])
    return shots


def merged(plan: dict[str, Any], more: dict[str, Any]) -> dict[str, Any]:
    return {**plan, **{k: merged(plan[k], v) if isinstance(v, dict) and isinstance(plan.get(k), dict) else v for k, v in more.items()}}


# ---------- the whole plan ----------

def check(short: dict[str, Any]) -> None:
    _unknown(short, KNOWN, "the short plan")
    for key in ("name", "recording", "logo", "lines", "card"):
        if not short.get(key):
            raise ShortPlanError(f"{key} is missing.")
    if not isinstance(short["logo"], list) or len(short["logo"]) != 2:
        raise ShortPlanError("logo needs two files: [the light one, the dark one].")
    for n, line in enumerate(short["lines"]):
        _unknown(line, KNOWN_LINE, f"lines[{n}]")
        for key in ("from", "to", "beat_ms"):
            if key in line:
                _seconds(line[key], f"lines[{n}].{key}")
        for cut in line.get("cut_at") or []:
            _seconds(cut, f"lines[{n}].cut_at")
        if not 0 <= line.get("from", -1) < line.get("to", -1):
            raise ShortPlanError(f"lines[{n}] needs from and to, in seconds of the recording.")
        if line.get("size") not in (None, *SIZES):
            raise ShortPlanError(f"lines[{n}].size is wide or close.")
        if any(not line["from"] < t < line["to"] for t in line.get("cut_at") or []):
            raise ShortPlanError(f"lines[{n}].cut_at lies outside the line.")
    _check_order(short["lines"])
    pages_of(short)  # wrong words are named before his face is looked for, which takes the longest
    if _seconds(short.get("card_s", LEAST_S), "card_s") < LEAST_S:
        raise ShortPlanError(f"card_s is {short['card_s']}: the last card has to stand for at least {LEAST_S:g} seconds.")
    for key, value in short["card"].items():
        _letters(value, f"card.{key}")
    for n, part in enumerate(short.get("row") or []):
        _letters(part.get("text", ""), f"row[{n}]")
        for key in ("from", "to"):
            if key in part:
                _seconds(part[key], f"row[{n}].{key}")
    for n, scene in enumerate(short.get("scenes") or []):
        _unknown(scene, KNOWN_SCENE, f"scenes[{n}]")
        if not all(k in scene for k in ("clip", "from", "to")):
            raise ShortPlanError(f"scenes[{n}] needs clip, from and to (seconds of the recording, where he says the line).")
        for key in ("from", "to", "clip_from", "speed"):
            if key in scene:
                _seconds(scene[key], f"scenes[{n}].{key}")
        if not scene["from"] < scene["to"]:
            raise ShortPlanError(f"scenes[{n}] ends ({scene['to']}) before it begins ({scene['from']}).")


def _check_order(lines: list[dict[str, Any]]) -> None:
    """The same stretch twice would be said twice, and nobody could tell which of the two a word or a scene means."""
    for n, line in enumerate(lines):
        for m, other in enumerate(lines[:n]):
            if line["from"] < other["to"] - 0.05 and other["from"] < line["to"] - 0.05:
                raise ShortPlanError(f"lines[{n}] ({line['from']} to {line['to']}) and lines[{m}] ({other['from']} to {other['to']}) use the same stretch of the recording. He would say it twice.")


def _check_scenes(scenes: list[dict[str, Any]]) -> None:
    """scenes: with their places in the video, in the order of the short plan."""
    placed = sorted(enumerate(scenes), key=lambda one: one[1]["t0"])
    for n, scene in placed:
        if scene["t1"] - scene["t0"] < 1 / FPS:
            raise ShortPlanError(f"scenes[{n}] lies in a part of the recording that is not in the video.")
    for (n, before), (m, after) in zip(placed, placed[1:]):
        if after["t0"] < before["t1"] - 0.5 / FPS:
            raise ShortPlanError(f"scenes[{n}] and scenes[{m}] lie over each other. End the first where the second begins.")


def build(short: dict[str, Any], folder: Path, size: tuple[int, int], heads_file: Path) -> dict[str, Any]:
    """size: of the recording, upright."""
    check(short)
    path = lambda p: str(p if (p := Path(p).expanduser()).is_absolute() else (folder / p).resolve())  # noqa: E731
    lines, recording = short["lines"], Path(path(short["recording"]))
    pieces = [{"id": str(l.get("id") or f"line{n + 1}"), "start": l["from"], "end": l["to"], **{k: l[k] for k in ("runs_on", "beat_ms") if l.get(k)}}
              for n, l in enumerate(lines)]
    card_s = float(short.get("card_s", 4.7))
    line = compute_timeline({"fps": FPS, "pieces": pieces, "end_hold_s": card_s})
    at = lambda s: round(round(map_source_to_timeline(float(s), line) * FPS) / FPS, 4)  # noqa: E731
    card, total = round(line["pieces"][-1]["out_end"], 4), line["total_seconds"]

    spans = _spans(short)
    heads = find_heads(recording, [(s["from"], s["to"]) for s in spans], heads_file)
    crop = crop_for(heads, size)
    heads = [after_crop(h, crop, size) for h in heads]
    if crop:
        pieces = [{**p, "crop": crop} for p in pieces]
    shots, now = [], "wide"
    edges = [*(at(s["from"]) for s in spans), card]
    # a line begins where the one before it ends, whatever the rounding says
    starts = iter(p["out_start"] for p in line["pieces"])
    edges = [round(next(starts), 4) if any(s["from"] == l["from"] for l in lines) else e for s, e in zip(spans, edges)] + [card]
    for span, head, t0, t1 in zip(spans, heads, edges, edges[1:]):
        shot, now = _talking({**span, "size": span["size"] or (now if span["carry"] else None)}, head, now, t0, t1)
        shots = [*shots, shot]
    scenes, broll = [], []
    for n, scene in enumerate(short.get("scenes") or []):
        t0, t1, name = at(scene["from"]), at(scene["to"]), f"scene{n + 1}"
        zoom = scene.get("zoom", [1.0, 1.02])
        scenes = [*scenes, {"t0": t0, "t1": t1, "kind": "broll_full", "clip": name, "zoomFrom": zoom[0], "zoomTo": zoom[1], "origin": "50% 40%",
                            **({"faceBox": scene["face"]} if scene.get("face") else {}), **({"logoInk": "none"} if scene.get("hide_row") else {})}]
        extra = {k: scene[k] for k in ("focus_x", "focus_y", "blur_regions", "privacy_blur") if k in scene}
        broll = [*broll, {"id": name, "path": path(scene["clip"]), "start_s": float(scene.get("clip_from", 0.0)), "speed": float(scene.get("speed", 1.0)), **extra}]
    _check_scenes(scenes)
    shots = _with_scenes(shots, scenes)
    need = {s["clip"]: s["t1"] - s["t0"] for s in shots if s.get("clip")}
    broll = [{**b, "max_in_s": round((need[b["id"]] + 0.1) * b["speed"], 3)} for b in broll]

    pages = pages_of(short)
    begins = [*(at(p["begins"]) for p in pages), card]
    pages = [_page(p, t0, t1, at) for p, t0, t1 in zip(pages, begins, begins[1:])]
    row = short.get("row") or []
    parts = [{"text": r["text"], "t0": at(r["from"]) if "from" in r else 0.0, "t1": at(r["to"]) if "to" in r else None} for r in row]
    parts = [{**p, "t1": p["t1"] if p["t1"] is not None else (parts[i + 1]["t0"] if i + 1 < len(parts) else card)} for i, p in enumerate(parts)]
    picks = [[0.0, "First picture"], *([round(p["t1"] - 0.3, 2), (p.get("words") or p["items"])[-1]["text"]] for p in pages), [round(card + 2.2, 2), "Last card"]]
    spoken = short.get("spoken") or " ".join(w["text"] for p in pages for w in [*p.get("items", []), *p.get("words", [])])
    logo = [path(p) for p in short["logo"]]
    plan = {
        "name": short["name"], "title": short.get("title", short["name"]), "fps": FPS, "width": WIDTH, "height": HEIGHT, "placement": "ad",
        "source": {"path": str(recording), "hdr": "auto", "audio_polish": {"enabled": True, "crossfade_ms": 20, "target_lufs": -14.0, "true_peak_db": -1.5, "lra": 9.0},
                   "pause_tightening": {"enabled": True, "target_tail_ms": 150, "target_lead_ms": 70, "first_lead_ms": 70, "last_tail_ms": 260, "max_internal_silence_ms": 300}},
        **({"still_screen": {"enabled": True, **short["still_screen"]}} if short.get("still_screen") else {}),
        "pieces": pieces, "end_hold_s": card_s,
        "headline_panel": {"enabled": True, "look": "plain", "max_size": MAX_SIZE, "min_size": 54, "align": "center",
                           "logo": {"path": logo[0], "dark_path": logo[1], "box": ROW_LOGO}, "pages": pages,
                           **({"tag": {**ROW_TAG, "parts": parts}} if parts else {})},
        "broll": broll, "shots": [*shots, {"t0": card, "t1": total, "kind": "end_hold", "scaleFrom": 1.0, "scaleTo": 1.0}],
        "captions": [], "fact_cards": [], "end_cta": {**CARD, "logo_path": logo[0], "start_s": card, **short["card"]},
        "banned_terms": short.get("banned_terms") or [],
        "qa": {"language": short.get("language", "hi"), "whisper_prompt": spoken, "preview_picks": picks,
               "min_cut_gap_ms": 150, "max_cut_gap_ms": 350, "max_silence_ms": 350, "min_end_hold_s": 0.20, "max_end_hold_s": 0.65,
               "safe_area": {"enabled": True, "top_px": 285, "bottom_px": 672, "right_px": 65, "left_px": 65}},
    }
    return merged(plan, short.get("more") or {})


def table(plan: dict[str, Any]) -> str:
    """What stands where, one line for every page and every picture, with the numbers the checks use."""
    rows = [f"page {i:2} {p['t0']:6.2f}-{p['t1']:6.2f}  " + " | ".join(filter(None, (" / ".join(w["text"] for w in p.get("items", [])), " ".join(w["text"] for w in p.get("words", [])))))
            for i, p in enumerate(plan["headline_panel"]["pages"])]
    what = lambda s: s.get("clip") or ("card" if s["kind"] == "end_hold" else "close" if s["scaleFrom"] > 1.1 else "wide")  # noqa: E731
    rows += [f"shot {i:2} {s['t0']:6.2f}-{s['t1']:6.2f}  {what(s)}" + (f"  head {s['faceBox']}" if s.get("faceBox") else "") for i, s in enumerate(plan["shots"])]
    return "\n".join([*rows, f"length {plan['shots'][-1]['t1']:.2f} s, card from {plan['end_cta']['start_s']:.2f} s, crop {plan['pieces'][0].get('crop')}"])
