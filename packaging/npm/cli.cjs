#!/usr/bin/env node
'use strict';

const path = require('node:path');
const {spawnSync} = require('node:child_process');
const {version} = require('./package.json');

function main(args) {
  const [command, ...options] = args;
  if (command === '--version' || command === '-v') {
    console.log(version);
    return 0;
  }
  if (!command || command === '--help' || command === '-h') {
    console.log('sharebus-desktop install [--archive ZIP] [--install-root DIR] [--no-shortcut]\n' +
      'sharebus-desktop open [--workspace DIR] [--install-root DIR]\n' +
      'sharebus-desktop uninstall [--install-root DIR] [--no-shortcut]');
    return 0;
  }
  if (!['install', 'open', 'uninstall'].includes(command)) throw Error('Expected install, open or uninstall.');
  if (process.platform !== 'win32') throw Error('This desktop release runs on Windows x64.');
  const flags = ['-Action', command];
  for (let i = 0; i < options.length; i++) {
    const key = options[i];
    if (key === '--no-shortcut' && command !== 'open') {
      flags.push('-NoShortcut');
      continue;
    }
    const flag = key === '--install-root' ? '-InstallRoot'
      : key === '--archive' && command === 'install' ? '-Archive'
      : key === '--workspace' && command === 'open' ? '-Workspace' : null;
    if (!flag || !options[i + 1] || options[i + 1].startsWith('--')) throw Error('Invalid option: ' + key);
    flags.push(flag, path.resolve(options[++i]));
  }
  const powershell = path.join(process.env.SystemRoot, 'System32', 'WindowsPowerShell', 'v1.0', 'powershell.exe');
  const run = spawnSync(powershell, [
    '-NoLogo', '-NoProfile', '-NonInteractive', '-File', path.join(__dirname, 'install.ps1'), ...flags
  ], {stdio: 'inherit', windowsHide: true, shell: false});
  if (run.error) throw run.error;
  return run.status ?? 1;
}
try {
  process.exitCode = main(process.argv.slice(2));
} catch (error) {
  console.error('ShareBus: ' + error.message);
  process.exitCode = 1;
}
