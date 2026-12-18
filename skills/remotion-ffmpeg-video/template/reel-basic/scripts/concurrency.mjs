// The render's concurrency flag. The kit, or a facilitator, can fix it for one machine with the environment
// variable GT_RENDER_CONCURRENCY (a whole number from 1 to 8). Not set: no flag, so remotion.config.ts decides
// (1 under 12 GB of memory, 2 above). A bad value gives null: the caller stops and says so.
export function concurrencyArgs(env) {
  const v = env.GT_RENDER_CONCURRENCY;
  if (v === undefined || v === '') return [];
  return /^[1-8]$/.test(v) ? [`--concurrency=${v}`] : null;
}
