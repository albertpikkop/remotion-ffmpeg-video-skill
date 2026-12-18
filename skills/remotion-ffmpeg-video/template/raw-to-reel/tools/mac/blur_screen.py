"""macOS workflow (the matte comes from matte.swift). Blur every private screen behind you.

    python3 tools/mac/blur_screen.py public/spine.mp4 work/spine.matte public/spine-blurred.mp4 \
        --screen "640,530 1080,530 1080,1010 640,1010" [--screen ...] [--strength 36]

--screen: the corners of a screen in the frame (x,y pairs, 1080x1920 pixels); repeat for each.
Inside those areas, wherever the person matte says "not person", the picture is blurred so that
nothing is readable at 1:1 or at 2x zoom. You, your hair and hands stay sharp: the matte is
smoothed over three frames (never thinner than this frame's matte, so no flicker), the edge is
feathered a few pixels, and only screen pixels feed the blur, so no skin bleeds in (no halo).
The sound is copied from the input unchanged.

Needs numpy and OpenCV, which are not part of Python: install them once, after you said yes,
with  python3 -m pip install numpy opencv-python  (about 60 MB). Then look at 1:1 crops of every
screen area every 0.5 s across the whole reel. A screen you cannot cover is cropped out, never
enlarged.
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

try:
    import cv2
    import numpy as np
except ImportError:
    sys.exit("numpy and OpenCV are missing. Install once, after you said yes: python3 -m pip install numpy opencv-python")

W, H = 1080, 1920
SMALL = 4  # blur at a quarter size: fast, and a wide blur


def parse_screen(text):
    try:
        pts = [tuple(int(float(v)) for v in p.split(",")) for p in text.split()]
    except ValueError:
        sys.exit(f'--screen "{text}": write corners as x,y pairs separated by spaces')
    if len(pts) < 3 or any(len(p) != 2 for p in pts):
        sys.exit(f'--screen "{text}": needs at least 3 corners')
    return np.array(pts, np.int32)


def screen_mask(polys):
    m = np.zeros((H, W), np.uint8)
    cv2.fillPoly(m, polys, 255)
    return cv2.GaussianBlur(m.astype(np.float32) / 255, (0, 0), 2.0)


def person(mattes, i, box):
    """This frame's matte, smoothed over its neighbours, never thinner than this frame's."""
    x0, y0, x1, y1 = box
    n = len(mattes)
    def full(j):
        return cv2.resize(mattes[j], (W, H), interpolation=cv2.INTER_LINEAR)[y0:y1, x0:x1].astype(np.float32) / 255
    prev, cur, nxt = full(max(i - 1, 0)), full(i), full(min(i + 1, n - 1))
    m = np.maximum(0.25 * prev + 0.5 * cur + 0.25 * nxt, cur)
    m = cv2.GaussianBlur(m, (0, 0), 3.0)
    return np.clip((m - 0.15) / 0.5, 0, 1)  # firm core, soft rim


def blur_region(region, weight, strength):
    """Blur fed only by screen pixels (normalised by their weight), so no person colour bleeds in."""
    h, w = weight.shape
    small = lambda a: cv2.resize(a, (max(1, w // SMALL), max(1, h // SMALL)), interpolation=cv2.INTER_AREA)
    sigma = max(1.0, strength / SMALL)
    num = cv2.GaussianBlur(small(region * weight[..., None]), (0, 0), sigma)
    den = cv2.GaussianBlur(small(weight), (0, 0), sigma)[..., None]
    out = num / np.maximum(den, 1e-3)
    return cv2.resize(out, (w, h), interpolation=cv2.INTER_CUBIC)


def load_mattes(path):
    info_path = Path(str(path) + ".json")
    try:
        info = json.loads(info_path.read_text())
    except (OSError, ValueError) as err:
        sys.exit(f"{info_path}: cannot read the matte size ({err}). Make the matte with matte.swift.")
    return np.memmap(path, np.uint8, "r", shape=(info["frames"], info["height"], info["width"]))


def main(argv):
    ap = argparse.ArgumentParser(description="Blur private screens behind the person (macOS matte).")
    ap.add_argument("video")
    ap.add_argument("matte")
    ap.add_argument("output")
    ap.add_argument("--screen", action="append", required=True)
    ap.add_argument("--strength", type=float, default=36.0, help="blur size in pixels (default 36)")
    a = ap.parse_args(argv)
    if Path(a.output).exists():
        sys.exit(f"{a.output} already exists. Give a new name; nothing is written over.")
    polys = [parse_screen(s) for s in a.screen]
    allpts = np.concatenate(polys)
    x0, y0 = max(0, allpts[:, 0].min() - 8), max(0, allpts[:, 1].min() - 8)
    x1, y1 = min(W, allpts[:, 0].max() + 8), min(H, allpts[:, 1].max() + 8)
    screen = screen_mask(polys)[y0:y1, x0:x1]
    mattes = load_mattes(a.matte)
    cap = cv2.VideoCapture(a.video)
    if not cap.isOpened():
        sys.exit(f"{a.video}: cannot open")
    if int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)) != W or int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)) != H:
        sys.exit(f"{a.video}: must be {W}x{H} (use the prepared spine)")
    fps = cap.get(cv2.CAP_PROP_FPS) or 30
    enc = subprocess.Popen(["ffmpeg", "-v", "error", "-n", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}", "-r", f"{fps}",
                            "-i", "-", "-i", a.video, "-map", "0:v", "-map", "1:a?", "-c:v", "libx264", "-crf", "12",
                            "-preset", "medium", "-pix_fmt", "yuv420p", "-c:a", "copy", "-shortest", a.output], stdin=subprocess.PIPE)
    i = 0
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        if i >= len(mattes):
            sys.exit(f"the matte has {len(mattes)} frames but the video has more: make the matte from this same file")
        region = frame[y0:y1, x0:x1].astype(np.float32)
        bg = (1 - person(mattes, i, (x0, y0, x1, y1))) * screen
        blurred = blur_region(region, bg ** 2, a.strength)
        frame = frame.copy()
        frame[y0:y1, x0:x1] = np.clip(region * (1 - bg[..., None]) + blurred * bg[..., None], 0, 255).astype(np.uint8)
        enc.stdin.write(frame.tobytes())
        i += 1
    enc.stdin.close()
    if enc.wait() != 0:
        sys.exit("ffmpeg failed while writing the output")
    print(f"blurred {i} frames to {a.output}. Now look at 1:1 crops of every screen area every 0.5 s.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
