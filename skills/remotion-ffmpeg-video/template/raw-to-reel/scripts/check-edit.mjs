// Checks edit.json against every Raw to Reel rule that can be checked before rendering.
//   node scripts/check-edit.mjs edit.json
// Prints PASS, or every problem and exit 1. The render checks (cuts, black frames, loudness,
// private screens) run on the rendered file afterwards: see README, "Check the render itself".
import {existsSync, readFileSync} from 'node:fs';
import {join} from 'node:path';
import {checkEdit} from '../src/rules.mjs';

const file = process.argv.slice(2).find((a) => !a.startsWith('--')) ?? 'edit.json';
// --public=DIR looks for the clips in DIR instead of public/ (the render smoke test uses it).
const publicDir = process.argv.find((a) => a.startsWith('--public='))?.slice(9) ?? 'public';
if (!existsSync(file)) {
  console.error(`No ${file} here. Copy edit.example.json to edit.json and fill it in.`);
  process.exit(1);
}
let edit;
try {
  edit = JSON.parse(readFileSync(file, 'utf8'));
} catch (err) {
  console.error(`${file} is not valid JSON: ${err.message}`);
  process.exit(1);
}
const {errors, notes} = checkEdit(edit);
// Every clip named must exist in public/, or the render shows an empty box.
const named = new Set([edit.spine]);
for (const s of edit.shots ?? []) {
  for (const c of [s.clip, s.raw, s.band?.clip, s.top?.clip, s.bottom?.clip]) if (c && c !== 'spine') named.add(c);
}
const missing = [...named].filter((c) => typeof c === 'string' && !existsSync(join(publicDir, c)));
for (const c of missing) errors.push(`${publicDir}/${c}: not found`);
for (const n of notes) console.log(`NOTE  ${n}`);
if (errors.length) {
  console.log(`FAIL  ${errors.length} problem(s) in ${file}:`);
  for (const e of errors) console.log(`  - ${e}`);
  process.exit(1);
}
console.log(`PASS  ${file}: every rule that can be checked before rendering.`);
