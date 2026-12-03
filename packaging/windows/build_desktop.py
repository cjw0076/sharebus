"""Build an offline Windows x64 application from the product wheel and locked upstream material."""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path, PurePosixPath
from urllib.request import urlopen

HERE = Path(__file__).resolve().parent
VERSION = "0.2.0-alpha.1"


def material(entry, cache):
    target = cache / entry["name"]
    if not target.is_file():
        with urlopen(entry["url"], timeout=120) as response:
            blob = response.read(100 * 1024 * 1024)
        if hashlib.sha256(blob).hexdigest() != entry["sha256"]:
            raise ValueError("Unexpected upstream artifact: " + target.name)
        target.write_bytes(blob)
    if hashlib.sha256(target.read_bytes()).hexdigest() != entry["sha256"]:
        raise ValueError("Cached material does not match lock: " + target.name)
    return target


def unpack(archive, destination, wheel=False):
    with zipfile.ZipFile(archive) as source:
        for entry in source.infolist():
            if entry.is_dir():
                continue
            name = PurePosixPath(entry.filename)
            if name.is_absolute() or any(p in (".", "..") or ":" in p or "\\" in p for p in name.parts):
                raise ValueError("Invalid archive path")
            if wheel and name.parts[0].endswith(".data"):
                if name.parts[1] not in ("platlib", "purelib"):
                    continue
                name = PurePosixPath(*name.parts[2:])
            output = destination.joinpath(*name.parts)
            output.parent.mkdir(parents=True, exist_ok=True)
            with output.open("xb") as handle, source.open(entry) as data:
                shutil.copyfileobj(data, handle)


def build(wheel, cache, output):
    if os.name != "nt" or wheel.name != "sharebus_local-0.2.0a1-py3-none-any.whl":
        raise ValueError("Build on Windows with the approved 0.2.0a1 ShareBus wheel")
    if output.exists():
        raise FileExistsError(output)
    cache.mkdir(parents=True, exist_ok=True)
    output.parent.mkdir(parents=True, exist_ok=True)
    lock = json.loads((HERE / "runtime-lock.json").read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory(prefix="sharebus-build-", dir=cache) as temporary:
        root = Path(temporary)
        python = root / "python"
        packages = python / "Lib" / "site-packages"
        unpack(material(lock["python"], cache), python)
        for entry in lock["wheels"]:
            unpack(material(entry, cache), packages, wheel=True)
        unpack(wheel, packages, wheel=True)
        (python / "python314._pth").write_text(
            "python314.zip\n.\nLib/site-packages\nLib/site-packages/sharebus_runtime\nimport site\n", encoding="ascii")
        with zipfile.ZipFile(material(lock["webview"], cache)) as sdk:
            for target, member in {
                "Microsoft.Web.WebView2.Core.dll": "lib/net462/Microsoft.Web.WebView2.Core.dll",
                "Microsoft.Web.WebView2.WinForms.dll": "lib/net462/Microsoft.Web.WebView2.WinForms.dll",
                "WebView2Loader.dll": "runtimes/win-x64/native/WebView2Loader.dll",
                "WebView2-LICENSE.txt": "LICENSE.txt",
                "WebView2-NOTICE.txt": "NOTICE.txt",
            }.items():
                (root / target).write_bytes(sdk.read(member))
        for name in ("sharebus.cmd", "desktop_session.py", "runtime-lock.json"):
            shutil.copyfile(HERE / name, root / name)
        shutil.copyfile(HERE.parents[1] / "LICENSE", root / "LICENSE")
        compiler = Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
        subprocess.run([str(compiler), "/nologo", "/platform:x64", "/target:winexe", "/optimize+", "/debug-",
                        "/utf8output", "/reference:System.Windows.Forms.dll", "/reference:System.Drawing.dll",
                        "/reference:Microsoft.Web.WebView2.Core.dll", "/reference:Microsoft.Web.WebView2.WinForms.dll",
                        "/win32icon:" + str(HERE / "ShareBus.ico"), "/out:ShareBus.exe",
                        str(HERE / "ShareBusDesktop.cs")], cwd=root, check=True)
        subprocess.run([str(python / "python.exe"), "-B", "-c",
                        "import mcp, win32com.client, sharebus_cli, sqlite3; from sharebus import Client"],
                       cwd=root, check=True)
        # Close a partial archive before publishing its final filename.
        with tempfile.TemporaryDirectory(dir=output.parent) as publishing:
            partial = Path(publishing) / output.name
            with zipfile.ZipFile(partial, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
                for file in sorted(root.rglob("*")):
                    if file.is_file() and "__pycache__" not in file.parts:
                        archive.write(file, file.relative_to(root).as_posix())
            partial.rename(output)
    print(output.name, hashlib.sha256(output.read_bytes()).hexdigest())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheel", required=True, type=Path)
    parser.add_argument("--cache", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    build(args.wheel.resolve(strict=True), args.cache.resolve(), args.output.resolve())
