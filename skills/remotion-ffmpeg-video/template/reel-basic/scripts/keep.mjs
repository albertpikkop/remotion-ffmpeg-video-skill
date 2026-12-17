// Keep a freshly rendered file only after it passed its check, and keep the one it replaces
// under a dated name. Nothing is ever deleted or written over.
// - Every run renders to its own candidate name (candidateName), so two runs at once never
//   touch each other's file.
// - Promotion holds a lock file in the output folder, so only one run promotes at a time.
// - The current file stays in place until the new one replaces it in one rename: the dated
//   copy is made first as a second link (or a copy), so a failed replacement leaves the
//   current file exactly where it was.
import {copyFileSync, constants, existsSync, linkSync, openSync, closeSync, renameSync, statSync, unlinkSync, writeSync} from 'node:fs';
import {basename, dirname, extname, join} from 'node:path';

const pad = (n) => String(n).padStart(2, '0');
export function stamp(d = new Date()) {
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}-${pad(d.getHours())}${pad(d.getMinutes())}`;
}

/** A name for this run's candidate: out/reel.mp4 -> out/reel.new-<date>-<pid>-<random>.mp4 */
export function candidateName(target) {
  const ext = extname(target);
  const id = `${stamp()}-${process.pid}-${Math.random().toString(36).slice(2, 8)}`;
  return join(dirname(target), `${basename(target, ext)}.new-${id}${ext}`);
}

/** Dated names to try for the file being replaced: out/reel-2026-12-17-1530.mp4, then -2, -3. */
function* datedNames(file, when) {
  const ext = extname(file);
  const stem = join(dirname(file), basename(file, ext) + '-' + stamp(when));
  yield stem + ext;
  for (let n = 2; ; n++) yield `${stem}-${n}${ext}`;
}

/** Keep a second copy of `file` under a free dated name, never replacing anything. Returns the name. */
export function keepDated(file, when) {
  for (const name of datedNames(file, when)) {
    try {
      linkSync(file, name);
      return name;
    } catch (e) {
      if (e.code === 'EEXIST') continue;
      // A disk without hard links (a FAT or exFAT drive): a copy that refuses to replace.
      try {
        copyFileSync(file, name, constants.COPYFILE_EXCL);
        return name;
      } catch (e2) {
        if (e2.code === 'EEXIST') continue;
        throw e2;
      }
    }
  }
}

function sleep(ms) {
  Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, ms);
}

/** Run `fn` while holding <folder>/.promote.lock. Waits up to `waitMs`; a lock older than 10 minutes is stale. */
export function withLock(folder, fn, waitMs = 60000) {
  const lock = join(folder, '.promote.lock');
  const until = Date.now() + waitMs;
  let fd;
  for (;;) {
    try {
      fd = openSync(lock, 'wx');
      writeSync(fd, String(process.pid));
      break;
    } catch (e) {
      if (e.code !== 'EEXIST') throw e;
      try {
        if (Date.now() - statSync(lock).mtimeMs > 600000) { unlinkSync(lock); continue; }
      } catch { continue; }
      if (Date.now() > until) throw new Error(`Another render is saving its file (${lock}). Try again in a minute.`);
      sleep(200);
    }
  }
  try {
    return fn();
  } finally {
    closeSync(fd);
    unlinkSync(lock);
  }
}

/** Make `fresh` the new `target`. The old `target`, if any, is kept under a dated name, which is returned. */
export function promote(fresh, target) {
  if (!existsSync(fresh) || !statSync(fresh).isFile() || !statSync(fresh).size) throw new Error(`${fresh} is missing or empty`);
  return withLock(dirname(target), () => {
    const kept = existsSync(target) ? keepDated(target, new Date(statSync(target).mtimeMs)) : null;
    try {
      renameSync(fresh, target); // one step: the target is the old file or the new one, never missing
    } catch (e) {
      if (kept) unlinkSync(kept); // only the extra name; the current file is untouched
      throw e;
    }
    return kept;
  });
}
