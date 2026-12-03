# ShareBus desktop

Install the launcher from the versioned ShareBus release on Windows x64:

```powershell
npm install -g https://github.com/cjw0076/sharebus/releases/download/v0.2.0-alpha.1/cjw0076-sharebus-0.2.0-alpha.1.tgz
sharebus-desktop install
sharebus-desktop open
```

The explicit install command downloads the pinned Windows ZIP, verifies its SHA-256 and executable, and creates a per-user Start menu shortcut. You can supply a previously downloaded copy with `--archive PATH`. Open a particular project with `sharebus-desktop open --workspace PATH`.

Close ShareBus and stop its running workspace processes before running `sharebus-desktop uninstall`. The uninstaller removes the version's packaged files and shortcut. To remove the npm command, run `npm uninstall -g @cjw0076/sharebus`.
