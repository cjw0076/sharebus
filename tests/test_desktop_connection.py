import importlib.util
import os
from pathlib import Path
from unittest.mock import patch

import pytest


def load_desktop_connection(monkeypatch):
    runtime = Path(__file__).resolve().parents[1] / "outputs" / "sharebus"
    monkeypatch.syspath_prepend(str(runtime))
    spec = importlib.util.spec_from_file_location("desktop_connection_tested", runtime / "desktop_connection.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("relative", [".sharebus/enabled", ".sharebus/private/operator.token",
                                       ".sharebus/private/runtime.json", ".sharebus/private/daemon.guard"])
def test_desktop_rejects_linked_workspace_material_before_start(tmp_path, monkeypatch, relative):
    desktop = load_desktop_connection(monkeypatch)
    outside = tmp_path / "outside"
    outside.write_text("keep", encoding="utf-8")
    workspace = tmp_path / "workspace"
    link = workspace / relative
    link.parent.mkdir(parents=True)
    os.link(outside, link)
    with patch.object(desktop.Client, "start") as start, pytest.raises(ValueError):
        desktop.open_session(workspace)
    start.assert_not_called()
    assert outside.read_text(encoding="utf-8") == "keep"
