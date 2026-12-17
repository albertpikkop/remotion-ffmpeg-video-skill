// Keep a freshly rendered file only after it passed its check, and keep the one it replaces
// under a dated name. Nothing is ever deleted or written over.
// - Every run renders to its own candidate name (candidateName), so two runs at once never
//   touch each other's file.
// - Promotion holds a lock file in the output folder, so only one run promotes at a time. A
//   lock is taken over only when the process that wrote it is gone, never because it is old.
// - The current file stays in place until the new one replaces it in one rename: the dated
//   copy is made first as a second link (or a copy), so a failed replacement leaves the
//   current file exactly where it was.
import {copyFileSync, constants, existsSync, linkSync, openSync, closeSync, readFileSync, renameSync, statSync, unlinkSync, writeSync} from 'node:fs';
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

/** True when a process with this id is running (on Windows too: signal 0 only asks). */
export function processAlive(pid) {
  if (!Number.isInteger(pid) || pid <= 0) return false;
  try {
    process.kill(pid, 0);
    return true;
  } catch (e) {
    return e.code === 'EPERM'; // it exists but belongs to someone else
  }
}

/**
 * Run `fn` while holding <folder>/.promote.lock, which holds the owner's process id. Waits up to
 * `waitMs` while the owner runs. A lock whose owner is gone (a run that crashed) is taken over
 * however new it is; a running owner's lock is never taken, however old. A lock with no id yet
 * is one being written, so it is waited for; only after a minute with no id is it treated as
 * left by a run that crashed between making it and writing its id.
 */
export function withLock(folder, fn, waitMs = 60000) {
  const lock = join(folder, '.promote.lock');
  const until = Date.now() + waitMs;
  let fd, owner;
  for (;;) {
    try {
      fd = openSync(lock, 'wx');
      writeSync(fd, String(process.pid));
      break;
    } catch (e) {
      if (e.code !== 'EEXIST') throw e;
      let text;
      try {
        text = readFileSync(lock, 'utf8').trim();
      } catch {
        continue; // released between the two calls: try again
      }
      owner = Number(text);
      const gone = text ? !processAlive(owner) : (() => { try { return Date.now() - statSync(lock).mtimeMs > 60000; } catch { return false; } })();
      if (gone) {
        try {
          if (readFileSync(lock, 'utf8').trim() === text) unlinkSync(lock);
        } catch {}
        continue;
      }
      if (Date.now() > until) {
        throw new Error(`Another render (process ${text || 'starting'}) is saving its file (${lock}). Try again when it has finished.`);
      }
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

/**
 * Make `fresh` the new `target`. The old `target`, if any, is kept under a dated name, which is
 * returned. If the rename fails (on Windows, most often because the old file is open in a
 * player), the old file stays as it was, the extra dated name is removed, and the error says
 * where the new, checked file is: `err.fresh`. `rename` is for the tests.
 */
export function promote(fresh, target, rename = renameSync) {
  if (!existsSync(fresh) || !statSync(fresh).isFile() || !statSync(fresh).size) throw new Error(`${fresh} is missing or empty`);
  return withLock(dirname(target), () => {
    const kept = existsSync(target) ? keepDated(target, new Date(statSync(target).mtimeMs)) : null;
    try {
      rename(fresh, target); // one step: the target is the old file or the new one, never missing
    } catch (e) {
      if (kept) {
        try { unlinkSync(kept); } catch {} // only the extra name; the current file is untouched
      }
      const open = ['EPERM', 'EBUSY', 'EACCES'].includes(e.code);
      const err = new Error(
        `${target} could not be replaced (${e.code || e.message})${open ? ': it is probably open in a video player or a photo viewer' : ''}. ` +
        `The new file passed its check and is at ${fresh}. ${existsSync(target) ? `${target} is the one before, unchanged. ` : ''}` +
        `Close the player and run the command again, or use ${fresh} as it is.`);
      err.code = e.code;
      err.fresh = fresh;
      throw err;
    }
    return kept;
  });
}
