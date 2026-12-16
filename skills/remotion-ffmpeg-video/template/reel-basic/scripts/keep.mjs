// Promote a freshly rendered file only after it passed its check, and keep the one it
// replaces under a dated name. Nothing is ever deleted or written over.
import {existsSync, renameSync, statSync} from 'node:fs';
import {extname, join, dirname, basename} from 'node:path';

const pad = (n) => String(n).padStart(2, '0');
export function stamp(d = new Date()) {
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}-${pad(d.getHours())}${pad(d.getMinutes())}`;
}

/** A free dated name next to `file`: out/reel.mp4 -> out/reel-2026-12-17-1530.mp4 (or -2, -3). */
export function datedName(file, when = new Date()) {
  const ext = extname(file);
  const stem = join(dirname(file), basename(file, ext) + '-' + stamp(when));
  let name = stem + ext;
  for (let n = 2; existsSync(name); n++) name = `${stem}-${n}${ext}`;
  return name;
}

/** Move `fresh` to `target`. If `target` exists it is first renamed to a dated name, which is returned. */
export function promote(fresh, target, when = new Date()) {
  if (!existsSync(fresh) || !statSync(fresh).size) throw new Error(`${fresh} is missing or empty`);
  let kept = null;
  if (existsSync(target)) {
    kept = datedName(target, new Date(statSync(target).mtimeMs || when));
    renameSync(target, kept);
  }
  renameSync(fresh, target);
  return kept;
}
