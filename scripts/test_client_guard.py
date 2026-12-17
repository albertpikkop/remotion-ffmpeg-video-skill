#!/usr/bin/env python3
"""Tests for scripts/client_guard.py and the git hooks: python3 scripts/test_client_guard.py.
Each case runs in a new throwaway git repo with a made-up denylist; the real one is never read."""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MARKER = "zebra orchid 42"
failed = 0


def new_repo():
    d = Path(tempfile.mkdtemp(prefix="guard-test-"))
    (d / "scripts").mkdir()
    shutil.copy(ROOT / "scripts" / "client_guard.py", d / "scripts" / "client_guard.py")
    shutil.copytree(ROOT / ".githooks", d / ".githooks")
    deny = d.parent / (d.name + "-denylist.txt")  # outside the repo, as in real use
    deny.write_text("# made-up markers\n" + MARKER + "\nre:\\bkite\\s*77\\b\n")
    env = {**os.environ, "CLIENT_DENYLIST": str(deny), "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}
    git = lambda *a, **k: subprocess.run(["git", *a], cwd=d, env=k.get("env", env), capture_output=True, text=True)
    git("init", "-q", "-b", "main")
    git("add", "-A")
    git("commit", "-q", "-m", "start")
    return d, env, git


def write(d, rel, text):
    p = d / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text) if isinstance(text, str) else p.write_bytes(text)


def guard(d, env, *args):
    return subprocess.run([sys.executable, "scripts/client_guard.py", *args], cwd=d, env=env, capture_output=True, text=True)


def check(name, r, want):
    global failed
    ok = r.returncode == want and MARKER not in (r.stdout + r.stderr).lower() and "kite 77" not in (r.stdout + r.stderr).lower()
    failed += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {name}: exit {r.returncode}" + ("" if ok else f"\n{r.stdout}{r.stderr}"))


def staged_case(name, files, want, env_edit=None, extra=()):
    d, env, git = new_repo()
    for rel, text in files.items():
        write(d, rel, text)
    git("add", "-A")
    e = env_edit(env) if env_edit else env
    check(name, guard(d, e, "--staged", *extra), want)


no_deny = lambda env: {k: v for k, v in env.items() if k != "CLIENT_DENYLIST"}

# Rule 1: added lines against the denylist.
staged_case("staged clean change", {"README.md": "Shop name in Town\n"}, 0)
staged_case("staged marker, other case and spacing", {"docs/notes.md": "intro\nWe heard Zebra   ORCHID 42 today\n"}, 1)
staged_case("staged regex marker", {"src/a.mjs": "const x = 'kite 77';\n"}, 1)
staged_case("no denylist set: refused (fails closed)", {"README.md": "hello\n"}, 1, no_deny)
staged_case("no denylist with --no-denylist-ok: transcript rule only", {"README.md": "hello\n"}, 0, no_deny, ("--no-denylist-ok",))

# Rule 2: transcript-like files under a template folder.
staged_case("subtitle file under a template", {"skills/s/template/t/public/a.srt": "1\n00:00:01,000 --> 00:00:02,000\nhi\n"}, 1)
staged_case("cue timestamps in a template text file", {"skills/s/template/t/notes.txt": "00:00:01.000 --> 00:00:02.000 hi\n"}, 1)
staged_case("word-timing JSON under a template", {"skills/s/template/t/public/captions/a.json": '[{"text":"hi","startMs":0,"endMs":400}]'}, 1)
staged_case("heard text in a template reel.json", {"skills/s/template/t/reel.json": '{"shots":[{"heard":"x"}]}'}, 1)
staged_case("same JSON outside a template is not a template transcript", {"tools/a.json": '[{"text":"hi","startMs":0,"endMs":400}]'}, 0)
staged_case("transcript under a template, even with no denylist", {"skills/s/template/t/a.vtt": "WEBVTT\n"}, 1, no_deny, ("--no-denylist-ok",))

# Removing client text is always allowed.
d, env, git = new_repo()
write(d, "old.md", f"keep\n{MARKER}\n")
git("add", "-A")
git("commit", "-q", "--no-verify", "-m", "old leak")
write(d, "old.md", "keep\n")
git("add", "-A")
check("deleting a marker line passes", guard(d, env, "--staged"), 0)

# Commit messages.
d, env, git = new_repo()
write(d, "msg.txt", f"Fix captions\n\nQuoted {MARKER.upper()} from the clip\n")
check("commit message with a marker", guard(d, env, "--message", "msg.txt"), 1)
write(d, "msg2.txt", "Fix captions\n\n# a git comment line: zebra orchid 42\n")
check("marker only in a git comment line is ignored", guard(d, env, "--message", "msg2.txt"), 0)

# CI: a range of commits, messages included.
d, env, git = new_repo()
base = git("rev-parse", "HEAD").stdout.strip()
write(d, "a.md", "fine\n")
git("add", "-A")
git("commit", "-q", "-m", "clean one")
check("clean range", guard(d, env, "--range", f"{base}..HEAD"), 0)
git("commit", "-q", "--allow-empty", "--no-verify", "-m", f"quote {MARKER}")
check("range with a marker in a message", guard(d, env, "--range", f"{base}..HEAD"), 1)
d, env, git = new_repo()
base = git("rev-parse", "HEAD").stdout.strip()
write(d, "b.md", "line\nkite 77\n")
git("add", "-A")
git("commit", "-q", "--no-verify", "-m", "clean words")
check("range with a marker in an added line", guard(d, env, "--range", f"{base}..HEAD"), 1)

# The hooks, through a real git commit.
d, env, git = new_repo()
git("config", "core.hooksPath", ".githooks")
write(d, "c.md", f"{MARKER}\n")
git("add", "-A")
r = git("commit", "-q", "-m", "try")
check("pre-commit hook refuses a marker", r, 1)
write(d, "c.md", "neutral\n")
git("add", "-A")
r = git("commit", "-q", "-m", f"say {MARKER}")
check("commit-msg hook refuses a marker in the message", r, 1)
r = git("commit", "-q", "-m", "neutral words")
check("hooks let a clean commit through", r, 0)

sys.exit(1 if failed else 0)
