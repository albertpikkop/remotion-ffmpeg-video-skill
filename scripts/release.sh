#!/usr/bin/env bash
# Release a new version of the remotion-ffmpeg-video skill.
#   scripts/release.sh 0.3.0 "one line on what changed"
#   scripts/release.sh --check        only package the last commit and check it; changes nothing
# The package is made from committed files only (git archive), never from the working folder,
# so footage, renders, recordings and transcripts in a used template cannot get in. It refuses:
# a tree with uncommitted or untracked files, a changelog without the section, an em or en
# dash, and a package holding any WAV, clip, render, or a caption index that is not empty.
set -euo pipefail
cd "$(dirname "$0")/.."
CHECK=0
if [ "${1:-}" = "--check" ]; then CHECK=1; else
  V="${1:?version like 0.3.0, or --check}"; NOTE="${2:?one line on what changed}"
fi

[ -z "$(git status --porcelain --untracked-files=all)" ] || {
  echo "Refused: the tree is not clean. Commit or remove these first:"; git status --short --untracked-files=all; exit 1; }
if [ "$CHECK" = 0 ]; then
  grep -q "## v$V" CHANGELOG.md || { echo "add a '## v$V' section to CHANGELOG.md first"; exit 1; }
fi
git grep -q -E "—|–" -- skills/remotion-ffmpeg-video CHANGELOG.md && { echo "em or en dash found in the skill; the method bans them"; exit 1; }

package() { # $1 = zip path; the skill folder at HEAD, without evals
  rm -f "$1"
  git archive --format=zip -o "$1" HEAD:skills -- remotion-ffmpeg-video ':(exclude)remotion-ffmpeg-video/evals'
  python3 - "$1" <<'PY'
import json, sys, zipfile
z = zipfile.ZipFile(sys.argv[1]); names = z.namelist(); bad = []
T = "remotion-ffmpeg-video/template/reel-basic/"
for n in names:
    low = n.lower()
    if low.endswith(".wav"): bad.append(f"{n}: a sound recording")
    if any(n.startswith(T + d) for d in ("raw/", "out/", "smoke-test/", "whisper/", "node_modules/")): bad.append(f"{n}: a working folder")
    if n.startswith(T + "public/clips/") and not n.endswith(("/", ".gitkeep")): bad.append(f"{n}: a prepared clip or its manifest")
idx = T + "public/captions/index.json"
if idx not in names: bad.append(f"{idx} is missing")
elif json.loads(z.read(idx)) != {}: bad.append(f"{idx} holds transcripts; ship it as {{}}")
if bad:
    print("Refused, the package would contain:\n  " + "\n  ".join(bad)); sys.exit(1)
print(f"Package checked: {len(names)} entries, no recordings, clips or renders, empty caption index.")
PY
}

mkdir -p dist
if [ "$CHECK" = 1 ]; then package dist/check.skill; echo "dist/check.skill made from $(git rev-parse --short HEAD); nothing committed or pushed."; exit 0; fi

package dist/remotion-ffmpeg-video.skill   # before touching anything
python3 - "$V" <<'PY'
import json, sys
p = ".claude-plugin/plugin.json"; d = json.load(open(p)); d["version"] = sys.argv[1]
json.dump(d, open(p, "w"), indent=2); open(p, "a").write("\n")
PY
git add .claude-plugin/plugin.json; git commit -q -m "remotion-ffmpeg-video v$V: $NOTE"
package dist/remotion-ffmpeg-video.skill || { echo "The version commit is local only: undo it with git reset --hard HEAD~1"; exit 1; }
git tag -a "v$V" -m "v$V: $NOTE"; git push -q origin main; git push -q origin "v$V"
gh release create "v$V" dist/remotion-ffmpeg-video.skill --title "remotion-ffmpeg-video v$V" --notes "$NOTE. Full notes in CHANGELOG.md."
echo "released v$V. Students update with: claude plugin marketplace update ashishpunj && claude plugin install remotion-ffmpeg-video@ashishpunj"
