"""Freeze the final file by its hash, so the file you watched is the file that ships.

    python3 tools/freeze.py out/reel-<date>.mp4 frozen

Copies it to frozen/<name>-<first 8 characters of its SHA-256>.mp4, makes the copy read-only,
and prints the full SHA-256. Never render again to a path anyone has opened: a new render is a
new file with a new hash, and it needs a new look before it is published.
"""
import hashlib
import os
import shutil
import stat
import sys
from pathlib import Path


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def freeze(src, dest_dir):
    digest = sha256(src)
    dest = Path(dest_dir) / f"{src.stem}-{digest[:8]}{src.suffix}"
    if dest.exists():
        if sha256(dest) != digest:
            sys.exit(f"{dest} exists with different content. Nothing changed.")
        return dest, digest, False
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dest)
    os.chmod(dest, stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)
    return dest, digest, True


def main(argv):
    if len(argv) != 2:
        print(__doc__)
        return 2
    src = Path(argv[0])
    if not src.is_file():
        sys.exit(f"{src}: not found")
    dest, digest, new = freeze(src, argv[1])
    print(f"{'frozen' if new else 'already frozen'}: {dest}\nsha256 {digest}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
