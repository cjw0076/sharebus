"""Connect a desktop window to an exact, local operator workspace."""
import os
import re
import stat
from pathlib import Path
from uuid import UUID

from store import BusStore

from sharebus import Client


def _check_storage(workspace: Path) -> None:
    bus = workspace / ".sharebus"
    private = bus / "private"
    for directory in (bus, private, private / "credentials"):
        BusStore.reject_linked_path(directory)
        if directory.exists() and not directory.is_dir():
            raise ValueError("Invalid workspace storage directory")
    for file in (bus / "enabled", *(private / name for name in (
            ".gitignore", "operator.token", "runtime.json", "launcher.json", "daemon.lock", "daemon.guard",
            "workspace.lock", "daemon.log", "startup.log", "launcher-error.log",
            "bus.sqlite3", "bus.sqlite3-wal", "bus.sqlite3-shm"))):
        BusStore.reject_linked_path(file)
        try:
            info = file.lstat()
        except FileNotFoundError:
            continue
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("Workspace storage requires ordinary, single-link files")
        if file.name in {"runtime.json", "operator.token", "launcher.json"} and info.st_size > 65536:
            raise ValueError("Invalid workspace connection metadata")


def open_session(workspace: Path) -> tuple[str, str, str]:
    if not workspace.is_absolute():
        raise ValueError("An absolute workspace path is required")
    workspace = BusStore.checked_workspace(workspace)
    _check_storage(workspace)
    client = Client(workspace)
    runtime = client.start("auto", register_sidecar=False)
    _check_storage(workspace)
    verified = client.runtime()
    if runtime["nonce"] != verified["nonce"]:
        raise RuntimeError("Workspace service changed during startup")
    path = client.private / "operator.token"
    with path.open("rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 1024:
            raise ValueError("Invalid workspace operator credential")
        token = stream.read(1025).decode("ascii").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{32,512}", token):
        raise ValueError("Invalid workspace operator credential")
    return verified["url"], "sharebus_" + UUID(verified["workspace_id"]).hex[:12], token
