"""Apple Vision person-matte + normalized-convolution privacy blur strictly behind the person."""
from __future__ import annotations

import json
import platform
import subprocess
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageFilter

ENGINE_DIR = Path(__file__).resolve().parent
MATTE_SWIFT = ENGINE_DIR / "matte.swift"
EXACT = "bicubic+accurate_rnd+full_chroma_int"


def make_zone_mask(
    width: int,
    height: int,
    regions: list[dict[str, Any]],
) -> tuple[np.ndarray, int, int]:
    """Build a feathered [0..1] spatial blur weight map for privacy regions and its vertical bounds."""
    combined = np.zeros((height, width), dtype=np.float32)
    y_min = height
    y_max = 0

    for r in regions:
        x0, y0 = int(r["x0"]), int(r["y0"])
        x1, y1 = int(r["x1"]), int(r["y1"])
        feather = float(r.get("feather", 50))
        m = np.zeros((height, width), dtype=np.float32)
        m[y0:y1, x0:x1] = 1.0
        if feather > 0:
            im = Image.fromarray((m * 255).astype(np.uint8)).resize(
                (max(1, width // 4), max(1, height // 4)), Image.BILINEAR
            )
            im = im.filter(ImageFilter.GaussianBlur(radius=feather / 4.0))
            m = np.array(im.resize((width, height), Image.BILINEAR), dtype=np.float32) / 255.0
        combined = np.maximum(combined, m)
        pad = int(feather * 1.6) + 16
        y_min = min(y_min, max(0, y0 - pad))
        y_max = max(y_max, min(height, y1 + pad))

    # Boost interior so plate/screen cores reach solid 1.0 (zero leak)
    combined = np.clip(combined * 1.45, 0.0, 1.0)
    # Align band vertically to multiples of 8 for clean downsampling
    y_min = (y_min // 8) * 8
    y_max = min(height, ((y_max + 7) // 8) * 8)
    if y_max <= y_min:
        y_min, y_max = 0, height
    return combined, y_min, y_max


def blur_band_normconv(
    rgb_band: np.ndarray,
    bg_mask_band: np.ndarray,
    blur_radius: float = 4.5,
    downsample: int = 8,
) -> np.ndarray:
    """Normalized-convolution Gaussian blur so foreground person pixels NEVER bleed into blurred background."""
    bh, w, _ = rgb_band.shape
    sw = max(2, w // downsample)
    sh = max(2, bh // downsample)

    weighted = rgb_band.astype(np.float32) * bg_mask_band[:, :, None]
    w_im = Image.fromarray(np.clip(weighted, 0, 255).astype(np.uint8)).resize((sw, sh), Image.BILINEAR)
    w_blur = np.array(w_im.filter(ImageFilter.GaussianBlur(radius=blur_radius)), dtype=np.float32)

    m_im = Image.fromarray(np.clip(bg_mask_band * 255.0, 0, 255).astype(np.uint8)).resize((sw, sh), Image.BILINEAR)
    m_blur = np.array(m_im.filter(ImageFilter.GaussianBlur(radius=blur_radius)), dtype=np.float32) / 255.0

    norm = np.clip(w_blur / np.maximum(m_blur[:, :, None], 0.08), 0, 255).astype(np.uint8)
    return np.array(Image.fromarray(norm).resize((w, bh), Image.BICUBIC), dtype=np.float32)


def raw_reader(src: Path) -> list[str]:
    """Frames as 8-bit rgb. Rounded, not cut off: a cut-off step makes the whole picture darker."""
    look = f"scale=in_color_matrix=bt709:in_range=tv:out_range=pc:flags={EXACT},format=rgb24"
    return ["ffmpeg", "-v", "error", "-i", str(src), "-vf", look, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]


def raw_writer(dst: Path, width: int, height: int, fps: int) -> list[str]:
    look = f"scale=in_range=pc:out_color_matrix=bt709:out_range=tv:flags={EXACT},format=yuv420p"
    return [
        "ffmpeg", "-v", "error", "-y",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{width}x{height}", "-r", str(fps), "-i", "-",
        "-vf", look, "-c:v", "libx264", "-preset", "medium", "-crf", "12",
        "-pix_fmt", "yuv420p",
        "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709",
        "-movflags", "+faststart",
        str(dst),
    ]


def run_privacy_blur(
    src_mp4: Path,
    dst_mp4: Path,
    work_dir: Path,
    config: dict[str, Any],
    width: int = 1080,
    height: int = 1920,
    fps: int = 30,
) -> Path:
    """Generate Apple Vision person matte via matte.swift and apply normalized-convolution blur behind person."""
    if platform.system() != "Darwin":
        raise RuntimeError(
            "privacy_blur uses Apple Vision (matte.swift) and is only supported on macOS. "
            "Set privacy_blur.enabled=false on Linux/Windows."
        )
    regions = config.get("regions") or []
    if not regions:
        raise ValueError("privacy_blur.regions cannot be empty when enabled.")

    mw = int(config.get("matte_width", width // 2))
    mh = int(config.get("matte_height", height // 2))
    blur_radius = float(config.get("blur_radius", 4.5))
    downsample = int(config.get("downsample", 8))

    matte_path = work_dir / "spine.matte"
    matte_meta_path = Path(str(matte_path) + ".json")
    if matte_path.exists():
        matte_path.unlink()
    if matte_meta_path.exists():
        matte_meta_path.unlink()

    print(f"[privacy_blur] Running Apple Vision person matte ({mw}x{mh})...", flush=True)
    res = subprocess.run(
        ["swift", str(MATTE_SWIFT), str(src_mp4), str(matte_path), str(mw), str(mh)],
        capture_output=True,
        text=True,
    )
    if res.returncode != 0:
        raise RuntimeError(f"matte.swift failed:\n{res.stderr[-2000:]}")
    print(f"[privacy_blur] {res.stdout.strip()}", flush=True)

    meta = json.loads(matte_meta_path.read_text(encoding="utf-8"))
    nframes = int(meta["frames"])
    matte_bytes = matte_path.read_bytes()
    expected = nframes * mw * mh
    if len(matte_bytes) != expected:
        raise RuntimeError(f"Matte byte length {len(matte_bytes)} != expected {expected}")

    zone_mask, y0, y1 = make_zone_mask(width, height, regions)
    bh = y1 - y0
    zone_band = zone_mask[y0:y1, :, None]
    my0 = int(round(y0 * (mh / height)))
    my1 = max(my0 + 1, int(round(y1 * (mh / height))))

    dec = subprocess.Popen(raw_reader(src_mp4), stdout=subprocess.PIPE)
    enc = subprocess.Popen(raw_writer(dst_mp4, width, height, fps), stdin=subprocess.PIPE)

    frame_size = width * height * 3
    mframe_size = mw * mh
    assert dec.stdout is not None and enc.stdin is not None

    for i in range(nframes):
        raw = dec.stdout.read(frame_size)
        if len(raw) < frame_size:
            raise RuntimeError(f"Short video read at frame {i}/{nframes}")
        frame = np.frombuffer(raw, dtype=np.uint8).reshape((height, width, 3)).copy()

        m_small = np.frombuffer(
            matte_bytes[i * mframe_size : (i + 1) * mframe_size], dtype=np.uint8
        ).reshape((mh, mw))
        m_band_small = m_small[my0:my1, :]
        person = np.array(Image.fromarray(m_band_small).resize((width, bh), Image.BILINEAR), dtype=np.float32) / 255.0
        person = np.clip((person - 0.35) / 0.45, 0.0, 1.0)
        bg = 1.0 - person

        orig_band = frame[y0:y1, :, :]
        blur_band = blur_band_normconv(orig_band, bg, blur_radius=blur_radius, downsample=downsample)

        mix = bg[:, :, None] * zone_band
        comp = orig_band.astype(np.float32) * (1.0 - mix) + blur_band * mix
        frame[y0:y1, :, :] = np.clip(np.rint(comp), 0, 255).astype(np.uint8)
        enc.stdin.write(frame.tobytes())

        if (i + 1) % 300 == 0 or (i + 1) == nframes:
            print(f"[privacy_blur] Blurred {i + 1}/{nframes} frames", flush=True)

    dec.stdout.close()
    enc.stdin.close()
    dec.wait()
    enc.wait()
    if enc.returncode != 0:
        raise RuntimeError(f"ffmpeg privacy blur encoder exited with code {enc.returncode}")
    return dst_mp4
