"""Locate local Remotion node_modules and clone into a render workspace (APFS copy-on-write on macOS)."""
from __future__ import annotations

import os
import platform
import shutil
import subprocess
from pathlib import Path

ENGINE_DIR = Path(__file__).resolve().parent


def _has_remotion(nm: Path) -> bool:
    return (nm / ".bin" / "remotion").exists() and (nm / "remotion").is_dir()


def find_local_remotion_node_modules() -> Path:
    """Locate an already-installed Remotion node_modules directory without running npm install."""
    candidates: list[Path] = []

    env_nm = os.environ.get("RAW_TO_REEL_NODE_MODULES")
    if env_nm:
        candidates.append(Path(env_nm).expanduser())

    home = Path.home()
    candidates.extend([
        ENGINE_DIR / "template" / "node_modules",
        ENGINE_DIR / ".cache" / "node_modules",
        home / ".cache" / "raw-to-reel" / "node_modules",
    ])

    # Walk up from current working directory for a local project node_modules
    cwd = Path.cwd().resolve()
    for ancestor in (cwd, *list(cwd.parents)[:4]):  # before Python 3.10 these cannot be sliced themselves
        candidates.append(ancestor / "node_modules")

    for c in candidates:
        if _has_remotion(c):
            return c.resolve()

    # Optional user-configured search roots (colon-separated)
    extra_roots = os.environ.get("RAW_TO_REEL_SEARCH_ROOTS", "")
    for raw_root in extra_roots.split(os.pathsep):
        if not raw_root.strip():
            continue
        root = Path(raw_root).expanduser()
        if not root.is_dir():
            continue
        for pat in ("*/node_modules", "*/*/node_modules", "*/*/reel/node_modules"):
            for p in root.glob(pat):
                if _has_remotion(p):
                    return p.resolve()

    raise FileNotFoundError(
        "No pre-installed local Remotion node_modules found. "
        "Set RAW_TO_REEL_NODE_MODULES=/path/to/node_modules or copy node_modules into "
        f"{ENGINE_DIR / '.cache' / 'node_modules'}."
    )


def prepare_remotion_workspace(workdir: Path) -> Path:
    """Copy locked template/ into <workdir>/reel and clone local Remotion node_modules."""
    template_dir = ENGINE_DIR / "template"
    reel_dir = workdir / "reel"
    reel_dir.mkdir(parents=True, exist_ok=True)

    for rel in ("package.json", "remotion.config.ts", "tsconfig.json"):
        shutil.copy2(template_dir / rel, reel_dir / rel)

    src_dst = reel_dir / "src"
    if src_dst.exists():
        shutil.rmtree(src_dst)
    shutil.copytree(template_dir / "src", src_dst)

    fonts_dst = reel_dir / "public" / "fonts"
    fonts_dst.mkdir(parents=True, exist_ok=True)
    for font in (template_dir / "public" / "fonts").glob("*.ttf"):
        shutil.copy2(font, fonts_dst / font.name)

    (reel_dir / "public" / "clips").mkdir(parents=True, exist_ok=True)

    nm_dst = reel_dir / "node_modules"
    if not _has_remotion(nm_dst):
        if nm_dst.is_symlink():
            nm_dst.unlink()
        elif nm_dst.exists():
            shutil.rmtree(nm_dst)
        nm_src = find_local_remotion_node_modules()
        if platform.system() == "Darwin":
            res = subprocess.run(["cp", "-cR", str(nm_src), str(nm_dst)], capture_output=True, text=True)
            if res.returncode != 0:
                subprocess.run(["cp", "-R", str(nm_src), str(nm_dst)], check=True)
        else:
            # Linux: try reflink clone if supported, otherwise symlink to avoid duplicating disk
            res = subprocess.run(["cp", "--reflink=auto", "-a", str(nm_src), str(nm_dst)], capture_output=True, text=True)
            if res.returncode != 0:
                os.symlink(nm_src, nm_dst)

    return reel_dir
