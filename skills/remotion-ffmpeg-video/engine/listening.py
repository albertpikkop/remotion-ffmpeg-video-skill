"""What is said in a recording, kept so that nobody listens twice, and written down line by line for the one who picks the takes."""
from __future__ import annotations

import hashlib
import json
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

ENGINE_DIR = Path(__file__).resolve().parent
KEPT = ENGINE_DIR / ".cache" / "listen"
JOIN_S = 0.45  # a shorter pause belongs to the line
LEAD_S, TAIL_S = 0.07, 0.30  # what is kept of the quiet before and after a line; the engine trims it to a natural beat
ALIKE = 0.55  # how much two stretches must have in common to be two tries of the same line
SHORTEST_S = 0.25
LISTEN_JOIN_S, LISTEN_EDGE_S = 1.2, 0.3  # what is listened to in one go, and the quiet around it
MODELS = ("mobiuslabsgmbh/faster-whisper-large-v3-turbo", "large-v3")
QUIET_FRAMES = 5  # of 10 ms: a pause between two words


def kept_file(recording: Path, *settings: Any, folder: Path = KEPT) -> Path:
    """The name comes from the recording itself, not from where it lies."""
    digest = hashlib.sha256()
    with open(recording, "rb") as file:
        while block := file.read(1 << 22):
            digest.update(block)
    digest.update(json.dumps(settings, ensure_ascii=False).encode("utf-8"))
    return folder / f"{digest.hexdigest()[:24]}.json"


def grouped(islands: list[dict[str, float]], join_s: float) -> list[list[float]]:
    """The times he speaks, without the short pauses between them."""
    joined: list[list[float]] = []
    for island in islands:
        if joined and island["s"] - joined[-1][1] < join_s:
            joined = [*joined[:-1], [joined[-1][0], island["e"]]]
        else:
            joined = [*joined, [island["s"], island["e"]]]
    return [j for j in joined if j[1] - j[0] >= SHORTEST_S]


def quickest_model() -> tuple[str, Any]:
    """Its name and the model. The quick model where it is on this machine. Tried on a real recording it was also nearer to his word starts than the large one."""
    from qa import load_whisper_model
    for name in MODELS[:-1]:
        try:
            return name, load_whisper_model(name, cpu_threads=8)
        except Exception as problem:  # not on this machine: the last one says what to do
            print(f"[intake] {name} is not here ({type(problem).__name__}): going on with the next", flush=True)
    return MODELS[-1], load_whisper_model(MODELS[-1], cpu_threads=8)


def hear(model: Any, sound: Any, islands: list[dict[str, float]], language: str, prompt: str, rate: int = 16000) -> dict[str, list[dict[str, Any]]]:
    """Every stretch on its own: over a whole recording with long pauses Whisper leaves out lines and moves words to the wrong place."""
    words: list[dict[str, Any]] = []
    segments: list[dict[str, Any]] = []
    for start, end in grouped(islands, LISTEN_JOIN_S):
        begins = max(0.0, start - LISTEN_EDGE_S)
        heard, _ = model.transcribe(sound[int(begins * rate):int((end + LISTEN_EDGE_S) * rate)], language=language, word_timestamps=True, beam_size=5,
                                    vad_filter=False, condition_on_previous_text=False, initial_prompt=prompt or None)
        heard = list(heard)
        segments = [*segments, *({"s": round(float(part.start) + begins, 3), "e": round(float(part.end) + begins, 3), "text": part.text.strip()} for part in heard)]
        words = [*words, *({"s": round(float(w.start) + begins, 3), "e": round(float(w.end) + begins, 3), "w": w.word.strip()}
                           for part in heard for w in (part.words or []))]
    return {"segments": segments, "words": words}


def on_his_voice(words: list[dict[str, Any]], loud_db: Any, quiet_below_db: float, frame_s: float = 0.01) -> list[dict[str, Any]]:
    """Whisper lets a word begin where the one before ended. Where that is a pause, it begins with his voice instead."""
    out: list[dict[str, Any]] = []
    for word in words:
        first, last = int(word["s"] / frame_s), min(int(word["e"] / frame_s), len(loud_db))
        voiced = [bool(v >= quiet_below_db) for v in loud_db[first:last]]
        gaps = [i for i in range(len(voiced)) if not any(voiced[max(0, i - QUIET_FRAMES + 1):i + 1]) and i + 1 >= min(QUIET_FRAMES, first + 1)]
        early = [i for i in gaps if i <= len(voiced) * 0.75]
        begins = early[-1] + 1 if early else next((i for i, v in enumerate(voiced) if v), 0)
        out = [*out, {**word, "s": round(max(word["s"], (first + begins) * frame_s if begins else word["s"]), 3)}]
    return out


def stretches(intake: dict[str, Any]) -> list[dict[str, Any]]:
    """Everything he says between two clear pauses, with safe edges, its words, and the earlier stretch it repeats."""
    joined = grouped(intake["speech_islands"], JOIN_S)
    out: list[dict[str, Any]] = []
    for n, (start, end) in enumerate(joined):
        before = joined[n - 1][1] if n else 0.0
        after = joined[n + 1][0] if n + 1 < len(joined) else float(intake["source"]["duration_s"])
        words = [w for w in intake["words"] if nearest(joined, (w["s"] + w["e"]) / 2) == n]
        text = " ".join(w["w"] for w in words)
        twins = [(SequenceMatcher(None, o["text"].lower(), text.lower()).ratio(), o["n"]) for o in out if len(text) > 8 and len(o["text"]) > 8]
        like = max(twins, default=(0.0, 0))
        out = [*out, {"n": n + 1, "from": round(max(start - LEAD_S, (before + start) / 2), 2), "to": round(min(end + TAIL_S, (end + after) / 2), 2),
                      "text": text, "words": words, "again": like[1] if like[0] >= ALIKE else None}]
    return out


def nearest(joined: list[list[float]], moment: float) -> int:
    return min(range(len(joined)), key=lambda n: max(joined[n][0] - moment, moment - joined[n][1], 0.0))


def as_text(found: list[dict[str, Any]]) -> str:
    """One line for every stretch: number, from, to, and every word with its second, ready to be copied into a short plan."""
    head = ["Every stretch he speaks. from/to are safe edges for a cut. Words as they were heard, with their second in the recording: word@second."]
    rows = [f"{s['n']:3}  from {s['from']:.2f} to {s['to']:.2f}" + (f"  (again, like {s['again']})" if s["again"] else "") + "\n     "
            + " ".join(f"{w['w'].replace(' ', '')}@{w['s']:.2f}" for w in s["words"]) for s in found]
    return "\n".join([*head, *rows]) + "\n"


def looks(found: list[dict[str, Any]], most: int = 40) -> list[tuple[int, float]]:
    """One moment of every stretch that has words, for the sheet of pictures: its number and its second."""
    said = [s for s in found if s["words"]]
    step = max(1, -(-len(said) // most))
    return [(s["n"], round((s["from"] + s["to"]) / 2, 2)) for s in said[::step]]


def draw_sheet(pictures: list[Path], labels: list[tuple[int, float]], out: Path, columns: int = 8) -> Path:
    from PIL import Image, ImageDraw, ImageFont

    wide, tall, foot = 240, 427, 26
    rows = -(-len(pictures) // columns)
    sheet = Image.new("RGB", (columns * (wide + 6), rows * (tall + foot + 6)), (18, 20, 24))
    pen, font = ImageDraw.Draw(sheet), ImageFont.truetype(str(ENGINE_DIR / "template/public/fonts/Inter-Bold.ttf"), 18)
    for i, (picture, (n, second)) in enumerate(zip(pictures, labels)):
        x, y = (i % columns) * (wide + 6), (i // columns) * (tall + foot + 6)
        im = Image.open(picture).convert("RGB")
        cut = min(im.width, im.height * wide / tall), min(im.height, im.width * tall / wide)
        left, top = (im.width - cut[0]) / 2, (im.height - cut[1]) / 2
        sheet.paste(im.crop((round(left), round(top), round(left + cut[0]), round(top + cut[1]))).resize((wide, tall), Image.LANCZOS), (x, y))
        pen.text((x + 4, y + tall + 2), f"{n}: {second:.1f} s", fill=(255, 229, 107), font=font)
    sheet.save(out)
    return out
