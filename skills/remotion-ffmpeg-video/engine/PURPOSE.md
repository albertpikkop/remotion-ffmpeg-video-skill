# Raw-to-Reel Engine

One self-contained, JSON-driven CLI engine that turns raw talking-head video and B-roll into publication-ready 9:16 Reels with **zero custom TSX or Python written per reel**.

- Entry point: `raw_to_reel.py` (`probe-transcribe`, `make-plan`, `validate-plan`, `preview-sheet`, `render`, `check-again`)
- Start with `SKILL.md`: one listening, one short plan (`SHORT-PLAN.md`), one preview, one render
- Locked Remotion template: `template/` (parameterized via `--props`)
- Optional privacy blur (macOS): Apple Vision `matte.swift` and `privacy_blur.py` (strictly behind person matte)
- Automated QA, 6-frame preview PNG, and `chmod 444` freeze: `qa.py`
- Local-only, zero downloads at runtime: reuses installed `ffmpeg`/`ffprobe`, `faster-whisper large-v3`, and local Remotion `node_modules` (APFS copy-on-write clone on macOS, reflink/symlink on Linux).
