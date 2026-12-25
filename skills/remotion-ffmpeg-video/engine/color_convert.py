"""iPhone HDR to normal video, through Apple's own converter and nothing else: the colours he sees on his phone.

No other tool gets them right (ffmpeg's own filters turn the picture grey or too strong), so a machine without
Apple's converter refuses HDR instead of guessing.
"""
from __future__ import annotations

import hashlib
import platform
import shutil
import subprocess
from pathlib import Path

ENGINE_DIR = Path(__file__).resolve().parent
SWIFT_SRC = ENGINE_DIR / "hdr_to_sdr.swift"
TOOL_DIR = ENGINE_DIR / ".cache" / "bin"
ONLY_ON_A_MAC = "is iPhone HDR. Only Apple's own converter keeps its colours, and that runs on a Mac: make this video there."
WHOLE_CLIP_LIMIT_S = 1200.0  # a converter that hangs must stop with a clear message, not hold the job for ever
SHORT_CLIP_LIMIT_S = 20.0
PER_SECOND_S = 10.0  # and for every second of footage so much more (it needs about a tenth of a second on a new Mac)
FIRST_LOOK_S = 1.0  # a file that makes it hang does so at once: one second of a long recording shows it


class ConverterStuck(RuntimeError):
    """Apple's converter gave no result in time."""


def apple_tools_available(source: Path) -> bool:
    return platform.system() == "Darwin" and source.is_file() and shutil.which("swiftc") is not None


def apple_converter_available() -> bool:
    return apple_tools_available(SWIFT_SRC)


def _run(cmd: list[str], limit_s: float = WHOLE_CLIP_LIMIT_S) -> None:
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=limit_s)
    except subprocess.TimeoutExpired as exc:
        raise ConverterStuck(f"HDR converter gave no result in {limit_s:.0f}s: {' '.join(cmd[1:3])}") from exc
    if res.returncode != 0:
        raise RuntimeError(f"HDR converter failed (exit {res.returncode}): {res.stderr.strip()[-1500:]}")


def build_swift_tool(source: Path, library: bool = True) -> Path:
    """Compile a Swift helper once per version of its source. library: the file starts with an @main type."""
    digest = hashlib.sha256(source.read_bytes()).hexdigest()[:12]
    tool = TOOL_DIR / f"{source.stem}-{digest}"
    if not tool.is_file():
        TOOL_DIR.mkdir(parents=True, exist_ok=True)
        fresh = TOOL_DIR / f"{source.stem}-{digest}.new"
        _run(["swiftc", "-O", *(["-parse-as-library"] if library else []), str(source), "-o", str(fresh)])
        fresh.replace(tool)
    return tool


def _converter_tool() -> Path:
    return build_swift_tool(SWIFT_SRC)


def _cache_name(src: Path, fps: int, start_s: float | None, dur_s: float | None) -> str:
    st = src.stat()
    key = f"{src.resolve()}|{st.st_size}|{st.st_mtime_ns}|{fps}|{start_s}|{dur_s}|{SWIFT_SRC.read_bytes()!r}"
    return f"sdr-{hashlib.sha256(key.encode('utf-8')).hexdigest()[:20]}.mov"


def _limit_for(seconds: float | None) -> float:
    return WHOLE_CLIP_LIMIT_S if seconds is None else min(WHOLE_CLIP_LIMIT_S, SHORT_CLIP_LIMIT_S + PER_SECOND_S * seconds)


def _length_of(src: Path) -> float | None:
    said = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(src)], capture_output=True, text=True).stdout
    try:
        return float(said.strip())
    except ValueError:
        return None


def _clean_copy(src: Path, dst: Path, start_s: float | None = None, dur_s: float | None = None) -> None:
    """The same stretch (or all of it), picture only and without the phone's extra HDR data. Cut-down copies of phone
    clips can carry that data twice, and Apple's converter then waits for ever."""
    trc = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=color_transfer", "-of", "csv=p=0",
         str(src)], capture_output=True, text=True, check=True).stdout.strip().strip(",") or "arib-std-b67"
    stretch = [] if dur_s is None else ["-ss", f"{float(start_s or 0.0):.4f}", "-t", f"{dur_s:.4f}"]
    _run(["ffmpeg", "-v", "error", "-y", "-nostdin", *stretch, "-i", str(src),
          "-map", "0:v:0", "-c:v", "hevc_videotoolbox", "-profile:v", "main10", "-b:v", "40M", "-pix_fmt", "p010le",
          "-tag:v", "hvc1", "-color_primaries", "bt2020", "-color_trc", trc, "-colorspace", "bt2020nc",
          "-map_metadata", "-1", str(dst)])


def convert_to_sdr(
    src: Path, out_dir: Path, fps: int, start_s: float | None = None, dur_s: float | None = None
) -> Path | None:
    """Upright bt709 copy of an HDR clip (or one stretch of it), or None where Apple's converter is missing."""
    if not apple_converter_available():
        return None
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / _cache_name(src, fps, start_s, dur_s)
    if out.is_file() and out.stat().st_size > 0:
        return out
    fresh, clean = (out.with_name(f"{kind}-{out.name}") for kind in ("new", "clean"))
    fresh.unlink(missing_ok=True)
    tool = str(_converter_tool())
    seconds = _length_of(src) if dur_s is None else float(dur_s)

    def convert(clip: Path, limit_s: float, *stretch: float) -> None:
        _run([tool, "clip", str(clip), str(fresh), str(int(fps)), *(f"{value:.4f}" for value in stretch)], limit_s)

    try:
        if dur_s is None:
            convert(src, _limit_for(FIRST_LOOK_S), 0.0, FIRST_LOOK_S)
            fresh.unlink(missing_ok=True)
            convert(src, _limit_for(seconds))
        else:
            convert(src, _limit_for(seconds), float(start_s or 0.0), float(dur_s))
    except ConverterStuck:
        print(f"[colour] {src.name}: converter stuck, using a clean copy of {'it' if dur_s is None else 'the stretch'}", flush=True)
        fresh.unlink(missing_ok=True)
        _clean_copy(src, clean, start_s, dur_s)
        convert(clean, _limit_for(seconds))
        clean.unlink(missing_ok=True)
    fresh.replace(out)
    return out


def sdr_stills(src: Path, out_prefix: Path, times: list[float]) -> list[Path] | None:
    """Upright SDR stills at the given seconds, or None where Apple's converter is missing."""
    if not apple_converter_available():
        return None
    out_prefix.parent.mkdir(parents=True, exist_ok=True)
    wanted, limit_s = [f"{t:.4f}" for t in times], _limit_for(float(len(times)))
    try:
        _run([str(_converter_tool()), "still", str(src), str(out_prefix), *wanted], limit_s)
    except ConverterStuck:
        print(f"[colour] {src.name}: converter stuck, using a clean copy of it", flush=True)
        clean = out_prefix.with_name(f"clean-{out_prefix.name}.mov")
        _clean_copy(src, clean)
        _run([str(_converter_tool()), "still", str(clean), str(out_prefix), *wanted], limit_s)
        clean.unlink(missing_ok=True)
    return [out_prefix.with_name(f"{out_prefix.name}_{i + 1}.png") for i in range(len(times))]
