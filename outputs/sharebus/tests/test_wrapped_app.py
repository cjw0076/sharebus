import concurrent.futures
import json
from pathlib import Path
import sys
import threading
from urllib.error import HTTPError

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from daemon import BusHTTPServer
from mcp_server import BusClient, BusError as ClientError
from sharebus import Client
from store import BusError, BusStore
from wrapped_app import WrappedApp, app_request, expire_sessions, register_app


def test_only_one_owner_and_uncertain_claim_never_replayed(tmp_path):
    store = BusStore(tmp_path)
    data = {"app_key": "word", "label": "Word"}
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        ids = {row["agent_id"] for row in pool.map(lambda _: register_app(store, data), range(4))}
    assert len(ids) == 1
    actor = ids.pop()
    with pytest.raises(BusError):
        register_app(store, {**data, "label": "Other app"})
    assert actor not in store.direct_prompt_targets("user")
    key = {"lease": "0" * 64}
    app_request(store, actor, "open", key)
    assert not store.send("user", "all", "broadcast", "task")["jobs"]
    with pytest.raises(BusError):
        store.send("user", actor, "wrong route", "task")
    with pytest.raises(BusError):
        app_request(store, actor, "open", {"lease": "1" * 64})
    submitted = store.direct_prompt("user", actor, "새 문서", "one")
    job = app_request(store, actor, "poll", key)["job"]
    assert job["job_id"] == submitted["job_id"]
    assert app_request(store, actor, "poll", key)["job"] is None
    with store.connection() as db:
        db.execute("UPDATE wrapped_sessions SET expires_at=0")
    assert actor not in store.direct_prompt_targets("user")
    other = {"lease": "1" * 64}
    expire_sessions(store)
    assert store.prompt_receipt("user", job["job_id"])["state"] == "needs_human"
    app_request(store, actor, "open", other)
    with pytest.raises(BusError):
        app_request(store, actor, "complete", {**key, "job_id": job["job_id"], "event_id": job["event_id"], "text": "stale"})
    assert app_request(store, actor, "poll", other)["job"] is None
    assert store.prompt_receipt("user", job["job_id"])["state"] == "needs_human"


def test_scoped_sdk_through_actual_http(tmp_path):
    server = BusHTTPServer(tmp_path, providers="none", discovery=[])
    private = server.store.private
    (private / "runtime.json").write_text(json.dumps(server.runtime()), encoding="utf-8")
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": .02}, daemon=True)
    thread.start()
    try:
        client = Client(tmp_path)
        actor = client.request("/api/wrapped/register", {"app_key": "writer", "label": "Writer"})["agent_id"]
        peer, token = server.store.register("other", "Peer", ["wrapped_app"])
        unrelated = server.store.publish(peer["id"], text="다른 참가자의 내용", filename="private.txt")
        with pytest.raises(ClientError):
            BusClient("other", tmp_path).request(tmp_path, "/api/wrapped/register", token, {"app_key": "other", "label": "Other"})
        assert peer["id"] not in server.store.direct_prompt_targets("user")
        with WrappedApp(tmp_path, actor) as app:
            own = next(a for a in client.request("/api/state")["agents"] if a["id"] == actor)
            assert own["direct_prompt_available"] and own["channel"] == "wrapped_app"
            receipt = client.request("/api/prompt", {"target": actor, "body": "한글 본문", "request_id": "job1"})
            job = app.poll()
            assert job["job_id"] == receipt["job_id"] and job["body"] == "한글 본문"
            own_file = app.publish(text="요약", filename="summary.txt")
            assert own_file["size"] == len("요약".encode())
            assert [record["id"] for record in app.artifacts()] == [own_file["id"]]
            assert app.download(own_file["id"]) == "요약".encode()
            with pytest.raises(HTTPError) as error:
                app.download(unrelated["id"])
            assert error.value.code == 404
            for endpoint in ("/api/state", "/api/events", "/api/artifacts", "/api/policy", "/api/agent/pending"):
                with pytest.raises(ClientError, match="HTTP 403"):
                    app.client.request(tmp_path, endpoint, app._token)
            with pytest.raises(ClientError, match="HTTP 403"):
                app.client.request(tmp_path, "/api/artifacts/" + own_file["id"], app._token)
            second = client.request("/api/wrapped/register", {"app_key": "reader", "label": "Reader"})["agent_id"]
            with WrappedApp(tmp_path, second) as reader:
                assert {"id": second, "label": "Reader"} in app.targets()
                assert all(set(target) == {"id", "label"} for target in app.targets())
                with pytest.raises(ClientError, match="HTTP 404"):
                    reader.receipt(receipt["job_id"])
                delegated = app.send(second, "단어 수 확인", "delegate")
                child = reader.poll()
                assert child["root_id"] == job["root_id"] and child["sender"] == actor
                with pytest.raises(ClientError):
                    app.complete(child, "wrong owner")
                assert reader.complete(child, "세 단어")["state"] == "completed"
                assert app.receipt(delegated["job_id"])["result"] == "세 단어"
                assert app.check([delegated["job_id"]])["status"] == "all_completed"
            assert app.complete(job, "완료")["state"] == "completed"
            app.renew()
            assert client.request("/api/prompt/" + receipt["job_id"])["result"] == "완료"
            assert app.poll() is None
        assert actor not in server.store.direct_prompt_targets("user")
        with pytest.raises(ClientError):
            app.publish(text="after close", filename="unexpected.txt")
        for lookup in (app.artifacts, app.targets, lambda: app.receipt(receipt["job_id"]),
                       lambda: app.check([receipt["job_id"]])):
            with pytest.raises(ClientError, match="HTTP 409"):
                lookup()
        with pytest.raises(HTTPError) as error:
            app.download(own_file["id"])
        assert error.value.code == 409
        with pytest.raises(ClientError, match="HTTP 403"):
            app.client.request(tmp_path, "/api/prompt/check", app._token, {"job_ids": [receipt["job_id"]]})
    finally:
        server.shutdown()
        thread.join(2)
        server.close()


def test_word_cli_runs_bundled_connector_in_foreground(tmp_path, monkeypatch):
    import runpy
    import sharebus
    from unittest.mock import Mock

    # The installed CLI and desktop launcher both call this same entry point.
    connect = Mock()
    paths = []

    def adapter(path):
        paths.append(path)
        return {"connect": connect}

    monkeypatch.setattr(runpy, "run_path", adapter)
    assert sharebus.main(["--workspace", str(tmp_path), "word", "--once"]) == 0
    assert paths == [str(Path(sharebus.__file__).with_name("examples") / "word_document.py")]
    assert connect.call_args.args[0].workspace == tmp_path
    assert connect.call_args.kwargs == {"once": True}
