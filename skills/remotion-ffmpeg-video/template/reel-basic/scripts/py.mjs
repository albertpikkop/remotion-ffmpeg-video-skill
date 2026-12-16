// Runs a Python script with the right command for the system: `py -3` on Windows, `python3`
// elsewhere. Used by `npm run prep`.  node scripts/py.mjs scripts/prep_clips.py raw public/clips
import {spawnSync} from 'node:child_process';

const py = process.platform === 'win32' ? ['py', '-3'] : ['python3'];
const r = spawnSync(py[0], [...py.slice(1), ...process.argv.slice(2)], {stdio: 'inherit'});
if (r.error) console.error(`Could not start ${py.join(' ')}: is Python 3 installed? (${r.error.message})`);
process.exit(r.status ?? 1);
