#!/usr/bin/env bash
# Release a new version of the remotion-ffmpeg-video skill.
#   scripts/release.sh 0.3.0 "one line on what changed"
#   scripts/release.sh --check        only package the last commit and check it; changes nothing
# The package is made from committed files only (git archive), never from the working folder,
# so footage, renders, recordings and transcripts in a used template cannot get in. It refuses
# a tree with uncommitted or untracked files, a changelog without the section, an em or en
# dash, and any package that fails scripts/check_package.py (an allowlist: pinned sample assets,
# code and documents, and the template's JSON, checked; plus the client text guard, which needs
# CLIENT_DENYLIST set to the private denylist). The archive is built in a temp folder
# and reaches dist/ only after that check passes.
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

package() { # $1 = final zip path. The skill folder at HEAD, without evals, built in a temp
  # folder and checked there; it is moved to $1 only after the check passes.
  local tmp; tmp="$(mktemp -d)"
  git archive --format=zip -o "$tmp/pkg.skill" HEAD:skills -- remotion-ffmpeg-video ':(exclude)remotion-ffmpeg-video/evals'
  if python3 scripts/check_package.py "$tmp/pkg.skill"; then
    mv -f "$tmp/pkg.skill" "$1"; rmdir "$tmp"
  else
    rm -rf "$tmp"; return 1
  fi
}

python3 scripts/test_check_package.py > /dev/null || { echo "Refused: the package check's own tests fail (python3 scripts/test_check_package.py)"; exit 1; }
python3 scripts/test_client_guard.py > /dev/null || { echo "Refused: the client text guard's tests fail (python3 scripts/test_client_guard.py)"; exit 1; }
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
