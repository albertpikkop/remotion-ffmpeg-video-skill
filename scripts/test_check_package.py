#!/usr/bin/env python3
"""Tests for scripts/check_package.py: python3 scripts/test_check_package.py (from the repo root).
Builds packages from the working tree in a temp folder: one clean, and one per kind of owner
data that must never ship. The clean one must pass and every other one must be refused."""
import json
import os
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

T = "remotion-ffmpeg-video/template/reel-basic/"
R = "remotion-ffmpeg-video/template/raw-to-reel/"
E = "remotion-ffmpeg-video/engine/"
files = [f for f in subprocess.run(["git", "ls-files", "-co", "--exclude-standard", "skills/remotion-ffmpeg-video"],
                                   capture_output=True, text=True, check=True).stdout.split() if "/evals/" not in f]
tmp = Path(tempfile.mkdtemp())
# A made-up marker in a denylist of our own: the tests never read the real private one.
MARKER = "zebra orchid 42"
(tmp / "denylist.txt").write_text("# test denylist\n" + MARKER + "\n")
env = {**os.environ, "CLIENT_DENYLIST": str(tmp / "denylist.txt")}
no_deny = {k: v for k, v in env.items() if k != "CLIENT_DENYLIST"}


def build(name, extra=None, replace=None):
    path = tmp / f"{name}.zip"
    with zipfile.ZipFile(path, "w") as z:
        for f in files:
            arc = f[len("skills/"):]
            z.writestr(arc, (replace or {}).get(arc, Path(f).read_bytes()))
        for k, v in (extra or {}).items():
            z.writestr(k, v)
    return path


reel = json.loads(Path("skills/" + T + "reel.json").read_text())
heard = json.loads(json.dumps(reel)); heard["shots"][0]["heard"] = "words from a real recording"
said = json.loads(json.dumps(reel)); said["shots"][0]["said"] = True
cases = {
    "clean": (build("clean"), 0),
    "new mp4 in preview": (build("a", {T + "preview/owner.mp4": b"\0" * 100}), 1),
    "new jpg in preview": (build("b", {T + "preview/owner.jpg": b"\xff\xd8x"}), 1),
    "transcript json": (build("c", {T + "public/captions/3a.json": b'[{"text":"hi"}]'}), 1),
    "heard in reel.json": (build("d", replace={T + "reel.json": json.dumps(heard).encode()}), 1),
    "heard in both reel files": (build("e", replace={T + "reel.json": json.dumps(heard).encode(),
                                                   T + "scripts/smoke-reel.json": json.dumps(heard).encode()}), 1),
    "said in both reel files": (build("f", replace={T + "reel.json": json.dumps(said).encode(),
                                                  T + "scripts/smoke-reel.json": json.dumps(said).encode()}), 1),
    "sample reel replaced": (build("g", replace={T + "preview/sample-reel.mp4": b"other footage"}), 1),
    "wav": (build("h", {T + "public/captions/a.wav": b"RIFF"}), 1),
    "text file in out/": (build("j", {T + "out/notes.txt": b"render notes"}), 1),
    "text file in raw/": (build("k", {T + "raw/script.md": b"owner script"}), 1),
    "clip manifest": (build("l", {T + "public/clips/clips.json": b"{}"}), 1),
    "smoke-reel.json changed in both places": (build("m", replace={T + "reel.json": json.dumps({**reel, "cta": {"text": "Other words"}}).encode(),
                                                                  T + "scripts/smoke-reel.json": json.dumps({**reel, "cta": {"text": "Other words"}}).encode()}), 1),
    "client marker in a README": (build("n", replace={T + "README.md": ("Intro\nSay ZEBRA  orchid 42 here\n").encode()}), 1),
    "client marker in a code comment": (build("o", {T + "src/extra.ts": b"// zebra orchid 42\nexport {};\n"}), 1),
    "subtitle file in the template": (build("p", {T + "public/captions/clip.srt": b"1\n00:00:01,000 --> 00:00:02,000\nhello\n"}), 1),
    "cue timestamps in a template text file": (build("q", {T + "notes.md": b"00:00:01.000 --> 00:00:02.500 words\n"}), 1),
    "raw-to-reel spine in public": (build("r1", {R + "public/spine.mp4": b"\0" * 100}), 1),
    "raw-to-reel clip": (build("r2", {R + "public/clips/broll-1.mp4": b"\0" * 100}), 1),
    "raw-to-reel edit notes in work/": (build("r3", {R + "work/notes.md": b"owner notes"}), 1),
    "raw-to-reel words json": (build("r4", {R + "words.json": b'[{"text":"hi","start":0,"end":1}]'}), 1),
    "raw-to-reel transcript in edit.example.json": (build("r5", replace={R + "edit.example.json": b'{"heard":"x","startMs":1}'}), 1),
    "engine cache file": (build("e1", {E + ".cache/node_modules/pkg/index.js": b"module.exports = {};\n"}), 1),
    "engine pycache file": (build("e2", {E + "__pycache__/schema.cpython-312.pyc": b"\0\0"}), 1),
    "engine work intake json": (build("e3", {E + "work/intake.json": b"{}"}), 1),
    "engine clip in public/clips": (build("e4", {E + "template/public/clips/broll.mp4": b"\0" * 100}), 1),
    "engine font replaced": (build("e5", replace={E + "template/public/fonts/Inter-Bold.ttf": b"not-inter"}), 1),
    "caption index filled": (build("i", replace={T + "public/captions/index.json": b'{"1.mp4": []}'}), 1),
}
failed = 0
cases["clean, but no denylist set"] = (cases["clean"][0], 1, no_deny)
for name, case in cases.items():
    path, want = case[0], case[1]
    r = subprocess.run([sys.executable, "scripts/check_package.py", str(path)], capture_output=True, text=True,
                       env=case[2] if len(case) > 2 else env)
    ok = r.returncode == want and MARKER not in r.stdout.lower()
    failed += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {name}: exit {r.returncode}")
sys.exit(1 if failed else 0)
