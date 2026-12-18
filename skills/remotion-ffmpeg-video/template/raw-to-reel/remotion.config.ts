import {Config} from '@remotion/cli/config';

// Owners have 8 GB laptops. Two frames at a time keeps the browser well under 2 GB.
Config.setEntryPoint('src/index.ts');
Config.setConcurrency(2);
Config.setVideoImageFormat('jpeg');
Config.setJpegQuality(95);
// Never write over a file: scripts/render.mjs gives every render a new dated name.
Config.setOverwriteOutput(false);
