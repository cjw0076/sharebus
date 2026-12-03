"""Publish literal plain text as a new .docx using an owned desktop Word instance.

Windows requires Microsoft Word and pywin32. Start this adapter explicitly after
registering its app key with the Sharebus operator CLI. It accepts document text,
including paragraph breaks and tabs, as the complete prompt.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, wait
from pathlib import Path
import sys
import time
import uuid

# Support launching this example directly from the installed Sharebus tree.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from store import BusStore


def connect(client, *, once: bool) -> None:
    from importlib import import_module
    from mcp_server import BusError as ClientError
    if sys.platform != "win32":
        raise RuntimeError("The Word connector requires Windows and the Microsoft Word desktop app.")
    try:
        import_module("pythoncom")
        import_module("win32com.client")
    except ImportError:
        raise RuntimeError("Install the wheel with the [word] extra, or install pywin32 in this Python runtime.") from None
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r"Word.Application\CLSID"):
            pass
    except FileNotFoundError:
        raise RuntimeError("Install the Microsoft Word desktop app and open it once to complete Office setup.") from None
    registration = client.request("/api/wrapped/register", {"app_key": "office.word", "label": "Microsoft Word"})
    try:
        serve(client.workspace, registration["agent_id"], once)
    except ClientError as exc:
        raise RuntimeError(f"{exc} Check the workspace and its active Word connector.") from None


def write_document(workspace: Path, job_id: str, body: str) -> Path:
    import pythoncom
    from win32com.client import DispatchEx

    if not body.strip() or any(ord(c) < 32 and c not in "\r\n\t" for c in body):
        raise ValueError("Word 문서에는 일반 텍스트를 입력해 주세요.")
    # A second attempt cannot overwrite an earlier document from this job.
    root = BusStore.checked_workspace(workspace)
    folder = root / "Sharebus-Word" / str(uuid.UUID(job_id))
    path = folder / "document.docx"
    BusStore.reject_linked_path(path)
    folder.mkdir(parents=True, exist_ok=False)

    pythoncom.CoInitialize()
    try:
        word = DispatchEx("Word.Application")
        try:
            word.Visible = False
            word.DisplayAlerts = 0
            word.AutomationSecurity = 3  # msoAutomationSecurityForceDisable
            document = word.Documents.Add(Visible=False)
            try:
                document.Content.Text = body.replace("\r\n", "\n").replace("\n", "\r")
                BusStore.reject_linked_path(path)
                document.SaveAs2(str(path), FileFormat=12, AddToRecentFiles=False)
            finally:
                document.Close(SaveChanges=False)
        finally:
            word.Quit(SaveChanges=False)
    finally:
        pythoncom.CoUninitialize()
    return path.relative_to(root)


def serve(workspace: Path, agent_id: str, once: bool = False) -> None:
    from wrapped_app import WrappedApp

    with WrappedApp(workspace, agent_id) as app, ThreadPoolExecutor(max_workers=1) as worker:
        print("Microsoft Word 연결됨. 이 창을 열어 두고 작업실에서 문서 본문을 보내세요. (Ctrl+C로 종료)", flush=True)
        while True:
            job = app.poll()
            if job is None:
                time.sleep(1)
                continue
            future = worker.submit(write_document, workspace, job["job_id"], job["body"])
            while not future.done():
                if not wait([future], timeout=5).done:
                    app.renew()
            try:
                path = future.result()
                app.publish(source=path.as_posix(), filename="작업 문서.docx")
            except (ValueError, OSError):
                app.fail(job, "Word 문서를 저장하거나 공유하지 못했습니다. 작업실의 문서 폴더를 확인해 주세요.")
            except Exception:
                app.fail(job, "Word에서 문서 작업을 마치지 못했습니다. Word 실행 상태와 공유 자료를 확인해 주세요.")
            else:
                app.complete(job, "Word 문서를 만들었습니다. ‘활동·자료’의 공유 자료에서 ‘작업 문서.docx’를 내려받으세요.")
            if once:
                return


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--agent-id", required=True)
    parser.add_argument("--once", action="store_true", help="Exit after handling one document")
    args = parser.parse_args()
    serve(args.workspace, args.agent_id, args.once)
