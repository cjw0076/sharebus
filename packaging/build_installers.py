"""Build the version-pinned PowerShell and npm launchers from a verified native ZIP."""

import argparse
import hashlib
import json
from pathlib import Path, PureWindowsPath
import shutil
import stat
import subprocess
import tempfile
import zipfile


def digest(stream):
    return hashlib.file_digest(stream, "sha256").hexdigest()


def build(archive, destination):
    packaging = Path(__file__).resolve().parent
    package = json.loads((packaging / "npm/package.json").read_text(encoding="utf-8"))
    version = package["version"]
    if archive.name != f"sharebus-desktop-{version}-win-x64.zip":
        raise ValueError("Archive name must match the npm and desktop version")
    with archive.open("rb") as stream:
        archive_hash = digest(stream)
    names = []
    seen = set()
    with zipfile.ZipFile(archive) as bundle:
        for member in bundle.infolist():
            path = PureWindowsPath(member.filename)
            if (path.anchor or ".." in path.parts or ":" in member.filename or
                    any(ord(char) < 32 for char in member.filename) or
                    str(path).lower() == ".sharebus-install-files" or
                    any(part.endswith((".", " ")) or PureWindowsPath(part).is_reserved() for part in path.parts) or
                    stat.S_ISLNK(member.external_attr >> 16)):
                raise ValueError(f"Unsupported Windows archive entry: {member.filename!r}")
            if str(path).casefold() in seen:
                raise ValueError("Duplicate Windows archive entry")
            seen.add(str(path).casefold())
            if not member.is_dir():
                names.append(member.filename.replace("\\", "/"))
        with bundle.open("ShareBus.exe") as stream:
            exe_hash = digest(stream)
    listing = ("\n".join(names) + "\n").encode("utf-8")
    script = (packaging / "install.ps1.in").read_text(encoding="utf-8")
    if f"$release = '{version}'" not in script:
        raise ValueError("PowerShell template and npm versions differ")
    script = script.replace("@ZIP_SHA256@", archive_hash).replace("@EXE_SHA256@", exe_hash)
    script = script.replace("@LIST_SHA256@", hashlib.sha256(listing).hexdigest())
    destination.mkdir(parents=True, exist_ok=True)
    installer = destination / "install.ps1"
    installer.write_bytes(script.replace("\n", "\r\n").encode("ascii"))
    with tempfile.TemporaryDirectory() as temporary:
        staging = Path(temporary) / "package"
        shutil.copytree(packaging / "npm", staging)
        shutil.copyfile(installer, staging / installer.name)
        shutil.copyfile(packaging.parent / "LICENSE", staging / "LICENSE")
        npm = shutil.which("npm.cmd") or shutil.which("npm")
        if not npm:
            raise RuntimeError("Building the npm tarball requires the npm CLI")
        subprocess.run([npm, "pack", "--ignore-scripts", "--pack-destination", str(destination)],
                       cwd=staging, check=True)
    return installer


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(build(args.archive.resolve(), args.output.resolve()))
