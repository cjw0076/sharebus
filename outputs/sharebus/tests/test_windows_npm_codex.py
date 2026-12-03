import os
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import discovery


@pytest.mark.skipif(os.name != "nt", reason="Windows npm layout")
def test_codex_resolves_official_npm_binary_before_command_wrapper(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setattr(discovery.platform, "machine", lambda: "AMD64")
    shim = tmp_path / "npm/codex.cmd"
    native = tmp_path / "npm/node_modules/@openai/codex/node_modules/@openai/codex-win32-x64/vendor/x86_64-pc-windows-msvc/bin/codex.exe"
    native.parent.mkdir(parents=True)
    native.touch()
    shim.touch()
    monkeypatch.setattr(discovery.shutil, "which", lambda command: str(shim) if command == "codex" else None)
    assert Path(discovery.resolve_executable("codex")) == native.resolve()
