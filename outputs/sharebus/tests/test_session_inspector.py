"""An owned provider's observed metadata survives restart and is operator-only."""
import json
from pathlib import Path
import sys
import threading
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from adapters import NativeAdapter
from daemon import BusHTTPServer
from session_inspector import bind_process, inspect_session, observe_route


def test_owned_process_reports_and_operator_auth(tmp_path, monkeypatch):
    script = tmp_path / "provider.py"
    script.write_text("""
import json,sys
def frame(kind, **fields):
    print(json.dumps(dict(type=kind,session_id='owned-session',**fields)),flush=True)
for line in sys.stdin:
    frame('system',subtype='init',model='mock-model')
    for i,path in enumerate(['notes.md','.private/key','retry.txt']):
        frame('assistant',message={'content':[{'type':'tool_use','name':'Read','id':str(i),'input':{'file_path':path}}]})
        frame('user',message={'content':[{'type':'tool_result','tool_use_id':str(i),'is_error':i==2,'content':'private output'}]})
    frame('result',subtype='success',result='finished')
""", encoding="utf8")
    server = BusHTTPServer(tmp_path, providers="none", enable_native=False, discovery=[])
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval":0.05}, daemon=True)
    thread.start()
    store = server.store
    agent, peer_token = store.register("claude", mode="managed_new")
    aid = agent["id"]
    adapter = NativeAdapter("claude", tmp_path, aid, store.credentials / (aid + ".token"))
    monkeypatch.setattr(adapter, "_command", lambda _: [sys.executable, "-u", str(script)])
    bind_process(store, adapter, aid, 1)
    server.supervisor._adapters[aid] = adapter
    def read(token):
        with urlopen(Request(server.url+"/api/sessions/"+aid,headers={"Authorization":"Bearer "+token}),timeout=3) as resp:
            return json.load(resp)
    try:
        adapter.start()
        assert adapter.turn("private input").success
        observe_route(store, aid, "/api/prompt")
        data = read(store.operator_token)
        assert data["processes"][0]["status"] == "running"
        assert data["processes"][0]["pid"] == adapter.pid
        assert data["processes"][0]["model"] == "mock-model"
        assert data["processes"][0]["cwd"] == str(tmp_path)
        assert [f["path"] for f in data["provider_file_reports"]] == ["notes.md"]
        assert data["broker_operations"][0]["uses"] == 1
        assert not any(s in json.dumps(data) for s in ("private input", "private output", "retry.txt", "private/key", peer_token))
        with pytest.raises(HTTPError) as denied:
            read(peer_token)
        assert denied.value.code == 403
        adapter.close()
        assert read(store.operator_token)["processes"][0]["status"] == "exited"
    finally:
        server.shutdown()
        thread.join(timeout=3)
        server.close()
    reopened = BusHTTPServer(tmp_path, providers="none", enable_native=False, discovery=[])
    try:
        data = inspect_session(reopened.store, aid, reopened.supervisor)
        assert data["processes"][0]["status"] == "exited"
        assert data["broker_operations"][0]["uses"] == 1
    finally:
        reopened.close()


def test_unowned_process_and_old_sessions_are_unknown(tmp_path):
    server = BusHTTPServer(tmp_path, providers="none", enable_native=False, discovery=[])
    try:
        row, _ = server.store.register("other", label="외부 앱", mode="external")
        server.store.update_agent(row["id"], pid=123456)
        details = inspect_session(server.store, row["id"], server.supervisor)
        assert not details["processes"]
        assert not details["provider_file_reports"]
        assert details["references"][-1]["present"] is True
    finally:
        server.close()
