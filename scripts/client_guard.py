#!/usr/bin/env python3
"""Keep client words and transcripts out of this public repo.

Two rules:
  1. No added line, commit message or packaged text may match a private denylist of client
     markers (names, file names, phrases heard in a client's clip). The denylist lives OUTSIDE
     the repo, in the file named by the CLIENT_DENYLIST environment variable: this repo holds the
     checker, never the words. One marker per line, matched case-insensitively with runs of
     spaces collapsed; a line starting with "re:" is a regular expression; "#" starts a comment.
     A match is reported by file, line and denylist entry number only, never the words.
  2. No transcript-like file under a template folder (skills/*/template/): subtitle files
     (.srt, .vtt, .ass, .ssa, .lrc, .sbv), cue timestamps ("00:00:01.000 --> ..."), or JSON
     holding word timings or heard text (startMs, endMs, transcription, offsets, heard).

    python3 scripts/client_guard.py --staged             pre-commit: staged changes
    python3 scripts/client_guard.py --message FILE       commit-msg: the message being written
    python3 scripts/client_guard.py --range BASE..HEAD   CI: every commit in the range, messages included
Add --no-denylist-ok to run only rule 2 when no denylist is available (CI on a fork's pull
request). Without it, a missing denylist is a refusal: the guard fails closed.
Exit 0 when clean; otherwise every problem, and exit 1.
"""
import json
import os
import re
import subprocess
import sys
from pathlib import PurePosixPath

SETUP = ("Set CLIENT_DENYLIST to the path of the private client denylist (kept outside this repo), "
         "for example: export CLIENT_DENYLIST=~/.config/growtricity/client-denylist.txt. "
         "See README.md, 'Client text guard'.")
SUBTITLE_EXT = {".srt", ".vtt", ".ass", ".ssa", ".lrc", ".sbv"}
CUE = re.compile(r"\b\d{1,2}:\d{2}:\d{2}[.,]\d{3}\s*-->\s*\d{1,2}:\d{2}:\d{2}[.,]\d{3}")
TRANSCRIPT_KEYS = {"startms", "endms", "transcription", "offsets", "heard"}
TEMPLATE = re.compile(r"(^|/)template/")


def load_denylist(path=None):
    """The markers as (entry number, compiled pattern). None when no denylist is set or found."""
    path = path or os.environ.get("CLIENT_DENYLIST", "")
    if not path:
        return None
    path = os.path.expanduser(path)
    if not os.path.isfile(path):
        return None
    out = []
    with open(path, encoding="utf-8") as f:
        for i, raw in enumerate(f, 1):
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("re:"):
                pat = re.compile(line[3:], re.IGNORECASE)
            else:
                words = [re.escape(w) for w in line.split()]
                pat = re.compile(r"\s+".join(words), re.IGNORECASE)
            out.append((i, pat))
    return out


def marker_hits(text, deny):
    """(line number in text, denylist entry) for every line of text that matches a marker."""
    hits = []
    for n, line in enumerate(text.splitlines(), 1):
        for entry, pat in deny:
            if pat.search(line):
                hits.append((n, entry))
                break
    return hits


def _keys(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield k
            yield from _keys(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _keys(v)


def is_template_path(path):
    return bool(TEMPLATE.search(path))


def transcript_problem(path, data):
    """Why a file under a template folder looks like a transcript, or None."""
    if not is_template_path(path):
        return None
    p = PurePosixPath(path)
    if p.suffix.lower() in SUBTITLE_EXT:
        return "a subtitle file (transcripts never go in a template)"
    try:
        text = data.decode("utf-8") if isinstance(data, bytes) else data
    except UnicodeDecodeError:
        return None
    if CUE.search(text):
        return "holds subtitle cue timestamps (a transcript)"
    if p.suffix.lower() == ".json":
        try:
            found = sorted({k for k in _keys(json.loads(text)) if str(k).lower() in TRANSCRIPT_KEYS})
        except ValueError:
            return None
        if found:
            return f"JSON with transcript fields ({', '.join(found)})"
    return None


def git(*args):
    return subprocess.run(["git", *args], capture_output=True, text=True, check=True).stdout


def added_lines(diff):
    """{path: [(new line number, text)]} for the added lines of a unified diff with -U0."""
    out, path, n = {}, None, 0
    for line in diff.splitlines():
        if line.startswith("+++ "):
            path = line[6:] if line.startswith("+++ b/") else None
        elif line.startswith("@@"):
            m = re.search(r"\+(\d+)", line)
            n = int(m.group(1)) if m else 0
        elif line.startswith("+") and path:
            out.setdefault(path, []).append((n, line[1:]))
            n += 1
    return out


def check_diff(diff, read, deny, where=""):
    """Problems in one diff. `read(path)` gives a changed file's full new content (bytes)."""
    bad = []
    for path, lines in added_lines(diff).items():
        if deny:
            for n, text in lines:
                for _, entry in marker_hits(text, deny):
                    bad.append(f"{where}{path}:{n}: added line matches private denylist entry {entry} (text not shown)")
        if is_template_path(path):
            why = transcript_problem(path, read(path))
            if why:
                bad.append(f"{where}{path}: {why}")
    return bad


def check_message(text, deny, where="commit message"):
    if not deny:
        return []
    return [f"{where}, line {n}: matches private denylist entry {e} (text not shown)" for n, e in marker_hits(text, deny)]


def main(argv):
    allow_missing = "--no-denylist-ok" in argv
    argv = [a for a in argv if a != "--no-denylist-ok"]
    if not argv or argv[0] not in ("--staged", "--message", "--range"):
        print(__doc__)
        return 2
    deny = load_denylist()
    if deny is None and not allow_missing:
        print("Refused: no client denylist. " + SETUP)
        return 1
    if deny is None:
        print("NOTE  no client denylist available: only the transcript rule ran.")
    bad = []
    mode = argv[0]
    if mode == "--staged":
        diff = git("diff", "--cached", "-U0", "--no-color", "--diff-filter=ACMR")
        bad = check_diff(diff, lambda p: subprocess.run(["git", "show", f":{p}"], capture_output=True).stdout, deny)
    elif mode == "--message":
        with open(argv[1], encoding="utf-8", errors="replace") as f:
            text = "\n".join(l for l in f.read().splitlines() if not l.startswith("#"))
        bad = check_message(text, deny)
    else:
        rng = argv[1]
        for sha in git("rev-list", "--no-merges", rng).split():
            short = sha[:7]
            bad += check_message(git("log", "-1", "--format=%B", sha), deny, f"commit {short} message")
            diff = git("show", "-U0", "--no-color", "--format=", "--diff-filter=ACMR", sha)
            bad += check_diff(diff, lambda p, s=sha: subprocess.run(["git", "show", f"{s}:{p}"], capture_output=True).stdout,
                              deny, f"commit {short}: ")
    if bad:
        print("Refused, client text or a transcript would enter this public repo:\n  " + "\n  ".join(bad))
        print("Remove it (invent neutral example words instead). The words themselves are never printed here.")
        return 1
    print("Client text guard: clean" + ("" if deny else " (transcript rule only)") + ".")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
