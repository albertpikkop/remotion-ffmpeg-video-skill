// The browser Remotion renders with, as installed by `npx remotion browser ensure` here, or by the class 2
// reel's `npm run setup` in ../reel, into node_modules/.remotion. The render passes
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
  // Remotion 4.0.546 keeps one folder per version; some earlier 4.0 releases put the platform
  // folder straight under the base. Look in both.
  const roots = [base, ...readdirSync(base).sort().reverse().map((v) => join(base, v))];
  for (const root of roots) {
    if (!existsSync(join(root, 'VERSION'))) continue;
    const shell = join(root, plat, `chrome-headless-shell-${plat}`);
    for (const exe of ['headless_shell', plat === 'win64' ? 'chrome-headless-shell.exe' : 'chrome-headless-shell']) {
      if (existsSync(join(shell, exe))) return join(shell, exe);
    }
  }
  return null;
}
