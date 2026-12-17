// The browser Remotion renders with, as installed by `npm run setup` (or
// `npx remotion browser ensure`) into node_modules/.remotion. Render, cover and stills pass
// this path to Remotion, so a job never downloads a browser on its own. Missing: stop and say
// which command installs it.
import {existsSync, readdirSync} from 'node:fs';
import {arch, platform} from 'node:os';
import {join, resolve} from 'node:path';

// The same folder names Remotion 4.0 uses (renderer/dist/browser/BrowserFetcher.js).
function remotionPlatform() {
  const p = platform();
  if (p === 'darwin') return arch() === 'arm64' ? 'mac-arm64' : 'mac-x64';
  if (p === 'linux') return arch() === 'arm64' ? 'linux-arm64' : 'linux64';
  if (p === 'win32') return 'win64';
  return null;
}

export function findBrowser(projectDir = '.') {
  const plat = remotionPlatform();
  const base = resolve(projectDir, 'node_modules/.remotion/chrome-headless-shell');
  if (!plat || !existsSync(base)) return null;
  for (const version of readdirSync(base).sort().reverse()) {
    if (!existsSync(join(base, version, 'VERSION'))) continue;
    const shell = join(base, version, plat, `chrome-headless-shell-${plat}`);
    for (const exe of ['headless_shell', plat === 'win64' ? 'chrome-headless-shell.exe' : 'chrome-headless-shell']) {
      if (existsSync(join(shell, exe))) return join(shell, exe);
    }
  }
  return null;
}

export function installedBrowser(projectDir = '.') {
  const found = findBrowser(projectDir);
  if (!found) {
    console.error('The render browser is not installed in this folder, and the render will not download one by itself.');
    console.error('Run this once (it downloads about 100 MB), then try again:  npm run setup');
    process.exit(1);
  }
  return found;
}
