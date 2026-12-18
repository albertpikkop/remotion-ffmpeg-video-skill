"""Never cut a sentence: check every join on the RENDERED file, not on the plan.

    python3 tools/cutcheck.py out/reel-<date>.mp4 --cuts public/spine.mp4.cuts.json --words out/heard.json

--cuts: the joins (build_spine.py writes them). --words: word times heard in the render itself
(node scripts/words.mjs out/reel-<date>.mp4 out/heard.json). For every join it prints the last
word before it, that word's end, the gap and the sound just before the join. A join passes when
  - no word runs across it (a word cut in half),
  - the gap after the last word is at least 150 ms, and
  - the voice has died away in the last 60 ms (no more than 12 dB above the room).
It also checks that at least 0.5 s follows the last word. Exit 0 when every check passes.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import audio  # noqa: E402

MIN_GAP_MS = 150
TAIL_MAX_DB = 12.0
END_TAIL_S = 0.5
SLACK_S = 0.02


def check_cut(cut, words, db, floor, min_gap_ms=MIN_GAP_MS, tail_max_db=TAIL_MAX_DB):
    """One row of the cut table."""
    across = [w for w in words if w["start"] < cut - SLACK_S and w["end"] > cut + SLACK_S]
    before = [w for w in words if w["end"] <= cut + SLACK_S]
    last = before[-1] if before else None
    gap = round((cut - last["end"]) * 1000) if last else None
    tail = round(audio.window_max(db, cut - 0.06, cut) - floor, 1)
    problems = []
    if across:
        problems.append(f'cuts the word "{across[0]["text"]}"')
    if gap is not None and gap < min_gap_ms:
        problems.append(f"only {gap} ms after the last word")
    if tail > tail_max_db:
        problems.append(f"voice still sounding ({tail} dB above the room)")
    return {"cut_s": cut, "last_word": last["text"] if last else "", "word_end_s": last["end"] if last else None,
            "gap_ms": gap, "tail_db": tail, "ok": not problems, "problems": problems}


def load_cuts(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as err:
        sys.exit(f"{path}: cannot read the joins ({err})")
    cuts = data.get("cuts", []) if isinstance(data, dict) else data
    if not all(isinstance(c, (int, float)) for c in cuts):
        sys.exit(f"{path}: joins must be numbers, in seconds")
    return sorted(float(c) for c in cuts)


def main(argv):
    ap = argparse.ArgumentParser(description="Check every join on the rendered file.")
    ap.add_argument("render")
    ap.add_argument("--cuts", required=True)
    ap.add_argument("--words", required=True)
    ap.add_argument("--min-gap-ms", type=int, default=MIN_GAP_MS)
    ap.add_argument("--json", help="also write the table here")
    a = ap.parse_args(argv)
    words, cuts = audio.load_words(a.words), load_cuts(a.cuts)
    if not words:
        sys.exit(f"{a.words}: no words. Transcribe the render first.")
    db = audio.frame_db(audio.load_pcm(a.render))
    floor = audio.noise_floor(db)
    rows = [check_cut(c, words, db, floor, a.min_gap_ms) for c in cuts]
    end_tail = round(audio.duration_of(a.render) - words[-1]["end"], 2)
    print(f"{'#':>3} {'cut s':>7} {'word end':>8} {'gap ms':>7} {'tail dB':>7}  last word / problems")
    for i, r in enumerate(rows, 1):
        end = f"{r['word_end_s']:.3f}" if r["word_end_s"] is not None else "-"
        print(f"{i:>3} {r['cut_s']:>7.3f} {end:>8} {str(r['gap_ms']):>7} {r['tail_db']:>7}  {r['last_word']}"
              + ("" if r["ok"] else "   FAIL: " + "; ".join(r["problems"])))
    end_ok = end_tail >= END_TAIL_S
    print(f"after the last word: {end_tail} s ({'ok' if end_ok else f'FAIL: keep at least {END_TAIL_S} s'})")
    if a.json:
        Path(a.json).write_text(json.dumps({"cuts": rows, "end_tail_s": end_tail}, indent=1) + "\n")
    bad = [r for r in rows if not r["ok"]]
    print("PASS" if not bad and end_ok else f"FAIL: {len(bad)} join(s)" + ("" if end_ok else " and the ending"))
    return 0 if not bad and end_ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
