import os from 'node:os';
import {Config} from '@remotion/cli/config';

Config.setEntryPoint('src/index.ts');
// How many frames render at once. Under 12 GB of memory (decimal, as the laptop reports it): one, because two
// frames, Chrome and the encoder together went over 2 GB in our tests. 12 GB and over: two. scripts/render.mjs
// passes no concurrency of its own, so this line decides; the environment variable GT_RENDER_CONCURRENCY
// (a whole number from 1 to 8) beats it. Never raise it to fix a render that stops.
Config.setConcurrency(os.totalmem() < 12e9 ? 1 : 2);
Config.setVideoImageFormat('jpeg');
// Never write over a file: render.mjs renders to a new name, checks it, then keeps the old reel
// under a dated name.
Config.setOverwriteOutput(false);
