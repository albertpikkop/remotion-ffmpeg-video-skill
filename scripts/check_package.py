#!/usr/bin/env python3
"""Check a .skill archive before it may be released. Used by scripts/release.sh.

    python3 scripts/check_package.py <archive.zip>

Allowlist, not a blocklist: every file in the archive must be one of
  - a sample asset pinned by name and SHA-256 in scripts/release-assets.sha256 (the sample
    reel, the sample cover, the font, scripts/smoke-reel.json): a new or replaced picture,
    video, sound or sample reel fails;
  - a text file with a known code or document extension, valid UTF-8;
  - one of the template's known JSON files, each checked: the caption index must be {},
    reel.json must equal scripts/smoke-reel.json (the made-up sample), name only the sample
    clips, and hold no "heard" text, "said" mark or test labels.
Beside the allowlist, the old working-folder rules still apply to every file, text or not: nothing
from raw/, out/, smoke-test/, whisper/ or node_modules/, no prepared clip or clip manifest in
public/clips/ (only .gitkeep), and no WAV anywhere.
The client text guard (scripts/client_guard.py) also runs on every text file: no line may match
the private client denylist named by CLIENT_DENYLIST (refused when it is not set: fail closed),
and no file under the template may look like a transcript.
Exit 0 and one summary line when it passes; otherwise every problem, and exit 1.
"""
import hashlib
import json
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import client_guard  # noqa: E402

T = "remotion-ffmpeg-video/template/reel-basic/"
R = "remotion-ffmpeg-video/template/raw-to-reel/"
E = "remotion-ffmpeg-video/engine/"
TEXT_EXT = {".md", ".mjs", ".js", ".py", ".ts", ".tsx", ".sh", ".txt", ".yaml", ".yml", ".swift"}
TEXT_NAMES = {".gitignore", ".gitkeep"}
client_guard_text = TEXT_EXT | {".json", ".srt", ".vtt", ".csv", ".tsv"}
JSON_FILES = {T + "package.json", T + "package-lock.json", T + "tsconfig.json", T + "reel.json",
              T + "scripts/smoke-reel.json", T + "public/captions/index.json",
              R + "package.json", R + "tsconfig.json", R + "edit.example.json",
              E + "examples/sample-reel-plan.json",
              E + "template/package.json", E + "template/tsconfig.json"}
WORK_DIRS = ("raw/", "out/", "smoke-test/", "whisper/", "node_modules/")
R_WORK_DIRS = ("raw/", "out/", "work/", "frozen/", "node_modules/")
E_WORK_DIRS = (".cache/", ".venv/", "venv/", "__pycache__/", "work/", "out/", "qc/", "frozen/",
               "node_modules/", "template/node_modules/")
SAMPLE_CLIPS = {"1.mp4", "2.mp4", "3a.mp4", "3b.mp4", "4.mp4", "5.mp4"}


def keys(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield k
            yield from keys(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from keys(v)


def main():
    z = zipfile.ZipFile(sys.argv[1])
    pins = {}
    for line in (Path(__file__).parent / "release-assets.sha256").read_text().splitlines():
        if line.strip():
            digest, name = line.split(None, 1)
            pins[name.strip()] = digest
    bad, files = [], [i for i in z.infolist() if not i.is_dir()]
    deny = client_guard.load_denylist()
    if deny is None:
        bad.append("no client denylist: " + client_guard.SETUP)
    names = {i.filename for i in files}
    for name in sorted(pins):
        if name not in names:
            bad.append(f"{name}: pinned sample asset missing")
    for info in files:
        n, data = info.filename, z.read(info)
        p = Path(n)
        if any(n.startswith(T + d) for d in WORK_DIRS):
            bad.append(f"{n}: from a working folder ({n[len(T):].split('/')[0]}/ holds an owner's footage, renders or tools)")
            continue
        if any(n.startswith(R + d) for d in R_WORK_DIRS):
            bad.append(f"{n}: from a working folder ({n[len(R):].split('/')[0]}/ holds an owner's footage, renders or tools)")
            continue
        if any(n.startswith(E + d) for d in E_WORK_DIRS) or "__pycache__/" in n or p.suffix.lower() == ".pyc":
            bad.append(f"{n}: from a working or cache folder in the engine")
            continue
        if n.startswith((T + "public/clips/", R + "public/clips/", R + "public/fonts/", E + "template/public/clips/")) and p.name != ".gitkeep":
            bad.append(f"{n}: a clip, manifest or copied font in a working public folder")
            continue
        if p.suffix.lower() == ".wav":
            bad.append(f"{n}: a sound recording")
            continue
        why = client_guard.transcript_problem(n, data)
        if why:
            bad.append(f"{n}: {why}")
            continue
        if deny and (n in JSON_FILES or p.suffix.lower() in client_guard_text or p.name in TEXT_NAMES):
            try:
                hits = client_guard.marker_hits(data.decode("utf-8"), deny)
            except UnicodeDecodeError:
                hits = []
            bad += [f"{n}:{ln}: matches private client denylist entry {e} (text not shown)" for ln, e in hits]
        if n in pins:
            if hashlib.sha256(data).hexdigest() != pins[n]:
                bad.append(f"{n}: not the pinned sample (its SHA-256 changed). If the sample was remade on purpose, update scripts/release-assets.sha256")
            continue
        if n in JSON_FILES:
            try:
                json.loads(data)
            except ValueError as e:
                bad.append(f"{n}: not valid JSON ({e})")
            continue
        if p.suffix.lower() in TEXT_EXT or p.name in TEXT_NAMES:
            try:
                data.decode("utf-8")
            except UnicodeDecodeError:
                bad.append(f"{n}: not a text file")
            if p.name == ".gitkeep" and data.strip():
                bad.append(f"{n}: should be empty")
            continue
        bad.append(f"{n}: not on the release allowlist (only the pinned samples, code, documents and the template's own JSON may ship)")

    def load(n):
        try:
            return json.loads(z.read(n)) if n in names else None
        except ValueError:
            return None
    idx = load(T + "public/captions/index.json")
    if idx != {}:
        bad.append(f"{T}public/captions/index.json: must ship as {{}} (it holds transcripts after use)")
    reel, sample = load(T + "reel.json"), load(T + "scripts/smoke-reel.json")
    for n, r in ((T + "reel.json", reel), (T + "scripts/smoke-reel.json", sample)):
        if not isinstance(r, dict):
            bad.append(f"{n}: missing or not a reel")
            continue
        found = sorted({k for k in keys(r) if k in ("heard", "said")})
        if found:
            bad.append(f"{n}: holds {', '.join(found)} (transcript text or an owner's confirmation from a used template)")
        clips = {s.get("clip") for s in r.get("shots", [])} | {(r.get("cover") or {}).get("clip")}
        if not clips <= SAMPLE_CLIPS:
            bad.append(f"{n}: names clips other than the stand-in samples: {', '.join(sorted(str(c) for c in clips - SAMPLE_CLIPS))}")
        if r.get("guide"):
            bad.append(f'{n}: "guide" is on')
    if isinstance(reel, dict) and isinstance(sample, dict) and reel != sample:
        bad.append(f"{T}reel.json: differs from scripts/smoke-reel.json; the template must ship the made-up sample")
    if bad:
        print("Refused, the package fails the release check:\n  " + "\n  ".join(bad))
        sys.exit(1)
    print(f"Package checked: {len(files)} files, all on the allowlist; pinned samples match; empty caption index; sample reel.json.")


if __name__ == "__main__":
    main()
