#!/usr/bin/env python3
"""Tests for scripts/check_package.py: python3 scripts/test_check_package.py (from the repo root).
Builds packages from the working tree in a temp folder: one clean, and one per kind of owner
data that must never ship. The clean one must pass and every other one must be refused."""
import json
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

T = "remotion-ffmpeg-video/template/reel-basic/"
files = [f for f in subprocess.run(["git", "ls-files", "-co", "--exclude-standard", "skills/remotion-ffmpeg-video"],
                                   capture_output=True, text=True, check=True).stdout.split() if "/evals/" not in f]
tmp = Path(tempfile.mkdtemp())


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
    "caption index filled": (build("i", replace={T + "public/captions/index.json": b'{"1.mp4": []}'}), 1),
}
failed = 0
for name, (path, want) in cases.items():
    r = subprocess.run([sys.executable, "scripts/check_package.py", str(path)], capture_output=True, text=True)
    ok = r.returncode == want
    failed += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {name}: exit {r.returncode}")
sys.exit(1 if failed else 0)
