import asyncio
import json
from pathlib import Path
import sys
import threading

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from coordination import check_prompts
from daemon import BusHTTPServer
from store import BusError, BusStore
from test_mcp import connection, invoke


def test_read_only_coordinator_states_and_privacy(tmp_path):
    store = BusStore(tmp_path)
    first, second = [store.register("claude", label, mode="managed_new")[0]["id"] for label in ("A", "B")]
    jobs = [store.direct_prompt("user", agent, "inspect", str(n))["job_id"] for n, agent in enumerate([first, second])]
    assert check_prompts(store, "user", jobs, 25)["timed_out"]
    store.set_paused(True)
    assert check_prompts(store, "user", jobs, 5000)["status"] == "paused"
    store.set_paused(False)
    with pytest.raises(BusError, match="not found"):
        check_prompts(store, first, jobs)
    for invalid in [[], [jobs[0]] * 2, ["x"] * 33, [["x"]], [""]]:
        with pytest.raises(BusError):
            check_prompts(store, "user", invalid)
    for invalid in [True, -2, 5001, 0.1]:
        with pytest.raises(BusError):
            check_prompts(store, "user", jobs, invalid)
    job = store.claim(first)
    store.finish(job["id"], "failed", error="review requested")
    result = check_prompts(store, "user", jobs, 5000)
    assert result["status"] == "needs_attention"
    assert result["receipts"][0]["error"] == "review requested"
    assert store.prompt_receipt("user", jobs[1])["state"] == "queued"
    store.claim(second)
    store.send(second, "user", "어떤 파일을 쓸까요?", "question")
    waiting = check_prompts(store, "user", [jobs[1]], 5000)
    assert waiting["status"] == "needs_attention" and waiting["receipts"][0]["state"] == "waiting_user"


def test_coordinator_waits_for_real_mcp_jobs(tmp_path, monkeypatch):
    server = BusHTTPServer(tmp_path, providers="none", enable_native=False, discovery=[])
    (tmp_path / ".sharebus/private/runtime.json").write_text(json.dumps(server.runtime()), encoding="utf-8")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        store = server.store
        workers = [store.register("claude", name, mode="managed_new")[0]["id"] for name in ("Writer", "Editor")]
        server.native_enabled = True
        store.set_agent_roots(True)

        async def exercise():
            async with connection(tmp_path) as session:
                auth = (await invoke(session, "sharebus_join", {"label": "Coordinator", "native_session_id": "coordinator"}))["session_token"]
                jobs = []
                for index, target in enumerate(workers):
                    receipt = await invoke(session, "sharebus_prompt", {"target": target, "body": "Review",
                        "request_id": str(index), "session_token": auth})
                    jobs.append(receipt["job_id"])
                    store.claim(target)
                args = {"job_ids": jobs, "session_token": auth}
                before = await invoke(session, "sharebus_prompt_check", {**args, "wait_ms": 30})
                assert before["status"] == "working" and before["timed_out"]
                snapshot_started = threading.Event()
                original_receipt = store._prompt_receipt
                def observe_snapshot(db, actor, job_id):
                    row = original_receipt(db, actor, job_id)
                    snapshot_started.set()
                    return row
                monkeypatch.setattr(store, "_prompt_receipt", observe_snapshot)
                def finish_first():
                    assert snapshot_started.wait(5)
                    store.finish(jobs[0], "completed", text="첫번째 답변")
                writer = asyncio.create_task(asyncio.to_thread(finish_first))
                changed = await invoke(session, "sharebus_prompt_check", {**args, "wait_ms": 1800})
                await writer
                assert not changed["timed_out"] and changed["status"] == "working"
                assert [r["state"] for r in changed["receipts"]] == ["completed", "running"]
                assert changed["receipts"][0]["result"] == "첫번째 답변"
                store.finish(jobs[1], "completed", text="둘" * 4097)
                done = await invoke(session, "sharebus_prompt_check", args)
                assert done["status"] == "all_completed" and done["receipts"][1]["result_truncated"]
                assert len(store.prompt_receipt("user", jobs[1])["result"]) == 4097

        asyncio.run(exercise())
    finally:
        server.shutdown()
        thread.join(5)
        server.close()
