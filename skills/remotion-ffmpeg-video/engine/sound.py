"""The sound of a video: his voice from every piece, room tone at the end, joined, polished and set to its loudness.

The render uses it, and so does the plan check: there it is made once in a few seconds, before the long render, and
measured the way the finished video will be.
"""
from __future__ import annotations

import json
import re
import subprocess
from functools import lru_cache
from pathlib import Path
from typing import Any, NamedTuple

import numpy as np

from audio_cuts import crossfade_pcm_segments, extract_mono_f32, extract_mono_segment_f32, fade_tail

RATE = 48000
POLISH = (
    "highpass=f=85,"
    "afftdn=nr=7:nf=-44:tn=1,"
    "equalizer=f=240:t=q:w=1.2:g=-1.5,"
    "equalizer=f=3600:t=q:w=1.4:g=1.8,"
    "acompressor=threshold=-22dB:ratio=2.3:attack=8:release=140:makeup=2.2,"
    "alimiter=limit=0.82:attack=3:release=60:level=false"
)
PACKED = ("-c:a", "aac", "-b:a", "192k", "-ar", str(RATE), "-ac", "2")


class Sound(NamedTuple):
    wav: Path
    lufs: float
    true_peak: float
    crossfade_ms: float


def _run(cmd: list[str], sent: bytes | None = None) -> tuple[bytes, str]:
    done = subprocess.run(cmd, input=sent, capture_output=True)
    said = done.stderr.decode("utf-8", "replace")
    if done.returncode != 0:
        raise RuntimeError(f"Sound: {' '.join(cmd[:10])} stopped:\n{said[-2000:]}")
    return done.stdout, said


def _fit(pcm: np.ndarray, samples: int) -> np.ndarray:
    return np.pad(pcm, (0, samples - len(pcm))) if len(pcm) < samples else pcm[:samples]


def quiet_window(recording: Path, dur_s: float, win_s: float = 0.24) -> tuple[float, float]:
    """The quietest stretch of the recording, by its loudness in steps of 10 ms: the room without a voice."""
    step = 160
    x = extract_mono_f32(recording, sample_rate=16000)
    n = len(x) // step
    if n < 30:
        return (0.0, min(win_s, max(0.05, dur_s)))
    rms = np.sqrt(np.mean(x[: n * step].reshape(n, step) ** 2, axis=1) + 1e-12)
    win_steps = max(10, int(round(win_s * 100)))
    lo = min(15, n // 4)  # clicks at the very start and end do not count
    hi = max(lo + win_steps + 1, n - 15)
    loudest = [float(np.max(rms[i:i + win_steps])) for i in range(lo, hi - win_steps)]
    best = lo + (int(np.argmin(loudest)) if loudest else 0)
    return (round(best / 100.0, 3), round((best + win_steps) / 100.0, 3))


def _voices(timeline: dict[str, Any], recording: Path, before: int, after: int) -> list[np.ndarray]:
    """His voice, piece by piece, each with a few milliseconds more on both sides to fade over into its neighbours."""
    pieces, fps, out = timeline["pieces"], timeline["fps"], []
    for idx, p in enumerate(pieces):
        has_prev, has_next = idx > 0, idx < len(pieces) - 1 or timeline["end_hold_frames"] > 0
        lead, rest = before if has_prev else 0, after if has_next else 0
        want = int(round(p["frames"] / fps * RATE)) + lead + rest
        pcm = _fit(extract_mono_segment_f32(recording, start_s=p["src_start"] - lead / float(RATE), dur_s=want / float(RATE), sample_rate=RATE), want)
        if p["tail_fade_ms"] > 0:
            pcm = fade_tail(pcm, int(p["tail_fade_ms"] * RATE / 1000.0), rest)
        out.append(pcm)
    return out


def _room_tone(window: tuple[float, float], recording: Path, seconds: float, lead: int, work: Path) -> np.ndarray:
    """The room without a voice, repeated under the end of the video and faded out."""
    start, end = window
    whole, tail_wav = seconds + lead / float(RATE), work / "tail_a.wav"
    length = max(0.08, end - start)
    fade = min(0.5, seconds * 0.6)
    _run([
        "ffmpeg", "-v", "error", "-y", "-ss", f"{start:.4f}", "-to", f"{end:.4f}", "-i", str(recording), "-map", "0:a:0", "-vn",
        "-af", f"aloop=loop={max(2, int(whole / length) + 3)}:size={max(1024, int(round(length * RATE)))},atrim=0:{whole:.6f},"
               f"afade=t=out:st={max(0.0, whole - fade):.6f}:d={fade:.4f}",
        "-ar", str(RATE), "-ac", "1", "-c:a", "pcm_s24le", str(tail_wav),
    ])
    return _fit(extract_mono_f32(tail_wav, sample_rate=RATE), int(round(seconds * RATE)) + lead)


def tone_window(plan: dict[str, Any], recording: Path, duration_s: float) -> tuple[float, float]:
    asked = plan["source"].get("room_tone_window")
    if isinstance(asked, (list, tuple)) and len(asked) == 2 and float(asked[1]) > float(asked[0]):
        return float(asked[0]), float(asked[1])
    return quiet_window(recording, duration_s)


def dry(plan: dict[str, Any], timeline: dict[str, Any], recording: Path, duration_s: float, work: Path) -> tuple[Path, float]:
    """His voice and the room, joined and untouched. Returns the file and the length of the cross fades in ms."""
    polish = plan["source"].get("audio_polish") or {}
    cross = int(round(max(0.0, min(60.0, float(polish.get("crossfade_ms", 20.0)))) * (RATE / 1000.0)))
    before, after = cross // 2, cross - cross // 2
    parts = _voices(timeline, recording, before, after)
    hold_s = timeline["end_hold_frames"] / timeline["fps"]
    if hold_s > 0:
        parts = [*parts, _room_tone(tone_window(plan, recording, duration_s), recording, hold_s, before if parts else 0, work)]
    joined = crossfade_pcm_segments(parts, crossfade_samples=cross, edge_fade_samples=int(round(0.010 * RATE)))
    joined = _fit(joined, int(round(timeline["total_seconds"] * RATE)))
    wav = work / "dry_spine.wav"
    _run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(RATE), "-ac", "1", "-i", "pipe:0", "-c:a", "pcm_s24le", str(wav)],
         joined.astype(np.float32).tobytes())
    return wav, round(cross / (RATE / 1000.0), 2)


@lru_cache(maxsize=1)
def polish_delay() -> int:
    """How many samples late the voice filters hand the sound on (25 ms for the noise filter, 3 for the limiter).

    Measured with a short burst, because another ffmpeg may do it differently.
    """
    burst = np.random.default_rng(7).standard_normal(RATE // 4).astype(np.float32) * 0.1
    sent = np.concatenate([np.zeros(RATE // 2, np.float32), burst, np.zeros(RATE // 2, np.float32)])
    raw, _ = _run(["ffmpeg", "-v", "error", "-f", "f32le", "-ar", str(RATE), "-ac", "1", "-i", "pipe:0", "-af", POLISH, "-f", "f32le", "-"],
                  sent.astype(np.float32).tobytes())
    back = _fit(np.frombuffer(raw, np.float32), len(sent))
    size = 2 * len(sent)
    match = np.fft.irfft(np.fft.rfft(back, size) * np.conj(np.fft.rfft(sent, size)), size)
    return int(np.argmax(match[: RATE // 5]))


def polished(source: Path, work: Path) -> tuple[Path, int]:
    """The voice filters. Returns the file and by how many samples his voice is late in it, which is made good at the end."""
    late, wav = polish_delay(), work / "ch_spine.wav"
    _run(["ffmpeg", "-v", "error", "-y", "-i", str(source), "-af", f"apad=pad_len={late},{POLISH}", "-ar", str(RATE), "-c:a", "pcm_s24le", str(wav)])
    return wav, late


def loudness(wav: Path) -> tuple[float, float]:
    """(LUFS, true peak in dBFS) of a sound file."""
    _, said = _run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(wav), "-af", "ebur128=peak=true", "-f", "null", "-"])
    summary = said[said.rindex("Summary:"):]
    lufs, peak = (re.search(pattern, summary) for pattern in (r"I:\s+(-?[\d.]+) LUFS", r"Peak:\s+(-?[\d.]+|-inf) dBFS"))
    if lufs is None or peak is None:
        raise RuntimeError(f"Sound: the loudness of {wav.name} cannot be measured. Is there a voice in it?")
    return float(lufs.group(1)), float(peak.group(1))


def _levelled(source: Path, late: int, timeline: dict[str, Any], polish: dict[str, Any], work: Path) -> Path:
    """Two passes to the asked loudness, his voice back on his lips, as long as the picture to the sample, a short fade at the end."""
    level = f"loudnorm=I={float(polish.get('target_lufs', -14.0))}:TP={float(polish.get('true_peak_db', -1.5))}:LRA={float(polish.get('lra', 9.0))}"
    _, said = _run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(source), "-af", level + ":print_format=json", "-f", "null", "-"])
    m = json.loads(said[said.rindex("{"): said.rindex("}") + 1])
    total_s, hold_s = timeline["total_seconds"], timeline["end_hold_frames"] / timeline["fps"]
    samples = int(round(timeline["total_frames"] / timeline["fps"] * RATE))
    fade = min(0.5, max(0.05, hold_s * 0.6)) if hold_s > 0 else 0.05
    wav = work / "final_audio.wav"
    second = (
        f"{level}:measured_I={m['input_i']}:measured_TP={m['input_tp']}:measured_LRA={m['input_lra']}"
        f":measured_thresh={m['input_thresh']}:offset={m['target_offset']}:linear=true,aresample={RATE},"
        # counted in samples: the loudness filter starts its clock late, and by that clock the last 67 ms would be cut off
        f"asetpts=N/SR/TB,apad=whole_len={late + samples},atrim=start_sample={late}:end_sample={late + samples},asetpts=PTS-STARTPTS,"
        f"afade=t=out:st={max(0.0, total_s - fade):.6f}:d={fade:.4f}"
    )
    _run(["ffmpeg", "-v", "error", "-y", "-i", str(source), "-af", second, "-ar", str(RATE), "-ac", "2", "-c:a", "pcm_s24le", str(wav)])
    return wav


def build(plan: dict[str, Any], timeline: dict[str, Any], recording: Path, duration_s: float, work: Path) -> Sound:
    """The finished sound of the plan, written into work/ (final_audio.wav)."""
    polish = plan["source"].get("audio_polish") or {}
    voice, crossfade_ms = dry(plan, timeline, recording, duration_s, work)
    voice, late = polished(voice, work) if polish.get("enabled", True) else (voice, 0)
    wav = _levelled(voice, late, timeline, polish, work)
    return Sound(wav, *loudness(wav), crossfade_ms)


def packed(wav: Path, out: Path) -> Path:
    """The sound the way it is packed into the finished video."""
    _run(["ffmpeg", "-v", "error", "-y", "-i", str(wav), *PACKED, str(out)])
    return out
