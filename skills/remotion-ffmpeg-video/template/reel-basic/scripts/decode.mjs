// Decode a whole file with FFmpeg, every frame and all the sound, and count the video frames.
// File headers and ffprobe metadata can look fine on a cut-off file; only a full decode proves
// the file plays to the end.
import {spawnSync} from 'node:child_process';

export function decodeAll(file) {
  const r = spawnSync('ffmpeg', ['-hide_banner', '-nostats', '-v', 'error', '-xerror', '-i', file,
    '-map', '0', '-f', 'null', '-progress', 'pipe:1', '-'], {encoding: 'utf8', maxBuffer: 64 * 1024 * 1024});
  const frames = Number([...r.stdout.matchAll(/^frame=(\d+)/gm)].pop()?.[1] || 0);
  const errors = (r.stderr || '').trim();
  return {ok: r.status === 0 && !errors, frames, errors: errors.split('\n').slice(0, 3).join(' | ')};
}
