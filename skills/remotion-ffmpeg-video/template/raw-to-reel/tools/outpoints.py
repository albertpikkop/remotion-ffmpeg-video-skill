"""Before building the spine: is every piece cut in silence in its raw take?

    python3 tools/outpoints.py plan.json

For every piece in the plan (same file as build_spine.py) it measures, in the raw take's sound:
  out: quiet_ms, the time from the last voiced 10 ms frame to the out-point, and tail_db, the
       loudest frame in the last 60 ms; clean when quiet_ms >= 150 and tail_db <= 8.
  in:  head_db, the loudest frame in the first 30 ms; clean when <= 12 (not starting mid-word).
Exit 0 when every piece is clean. The real proof is cutcheck.py on the render.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import audio  # noqa: E402

VOICE_DB = 15.0
MIN_QUIET_MS = 150
TAIL_MAX_DB = 8.0
HEAD_MAX_DB = 12.0
LOOKBACK = 150  # frames (1.5 s)


def quiet_ms(db, floor, t):
    k = int(round(t * 100))
    window = db[max(0, k - LOOKBACK):k]
    voiced = [i for i, v in enumerate(window) if v >= floor + VOICE_DB]
    return (len(window) - 1 - voiced[-1]) * 10 if voiced else LOOKBACK * 10


def measure(db, floor, piece):
    q = quiet_ms(db, floor, piece["out"])
    tail = round(audio.window_max(db, piece["out"] - 0.06, piece["out"]) - floor, 1)
    head = round(audio.window_max(db, piece["in"], piece["in"] + 0.03) - floor, 1)
    problems = []
    if q < MIN_QUIET_MS or tail > TAIL_MAX_DB:
        problems.append(f"out-point {q} ms after the voice, tail {tail} dB: move it later")
    if head > HEAD_MAX_DB:
        problems.append(f"in-point starts loud ({head} dB): it may start mid-word")
    return q, tail, head, problems


def main(argv):
    if len(argv) != 1:
        print(__doc__)
        return 2
    plan_path = Path(argv[0])
    try:
        pieces = json.loads(plan_path.read_text(encoding="utf-8"))["pieces"]
    except (OSError, ValueError, KeyError) as err:
        sys.exit(f"{plan_path}: cannot read the plan ({err})")
    cache, bad = {}, 0
    for i, p in enumerate(pieces, 1):
        src = plan_path.parent / p["source"]
        if src not in cache:
            db = audio.frame_db(audio.load_pcm(src))
            cache[src] = (db, audio.noise_floor(db))
        db, floor = cache[src]
        q, tail, head, problems = measure(db, floor, p)
        bad += bool(problems)
        print(f"piece {i}: {p['source']} {p['in']:.3f} to {p['out']:.3f}  quiet {q} ms, tail {tail} dB, head {head} dB"
              + ("" if not problems else "   NOT CLEAN: " + "; ".join(problems)))
    print("PASS" if not bad else f"FAIL: {bad} piece(s) not clean")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
