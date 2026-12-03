import asyncio
import json
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from daemon import BusHTTPServer
from store import BusError, BusStore
from task_learning import dispatch_advice, learning
from test_mcp import connection, invoke


TASK = "한글 회의록 문서의 인용과 출처를 검토"
ADVICE = "문서의 인용 단계와 출처 확인 단계를 나누어 검토한다."


def test_recursive_peer_revision_and_scope(tmp_path):
    bus = BusStore(tmp_path)
    a, b, c = [bus.register("codex", name, mode="managed_new")[0] for name in "ABC"]
    bus.set_agent_roots(True)

    def assign(sender, target, body, key):
        bus.direct_prompt(sender["id"], target["id"], body, key)
        job = bus.claim(target["id"])
        return job, dispatch_advice(bus, target, job)

    def revise(actor, job, base=None):
        fields = {"job_id": job["id"], "strategy": "parallel_review", "advice": ADVICE}
        if base:
            fields.update(base_revision=base, advice=ADVICE + " 페이지 번호도 대조한다.")
        return learning(bus, actor["id"], "propose", fields)["revision"]

    def adopt(actor, rev):
        return learning(bus, actor["id"], "review", {"revision": rev, "decision": "adopt"})

    first, hint = assign(a, b, TASK, "first")
    assert hint == ""
    with pytest.raises(BusError, match="completed"):
        revise(a, first)
    bus.finish(first["id"], "completed", text="private evidence body")
    initial = revise(a, first)
    assert revise(a, first) == initial
    assert learning(bus, b["id"], "pending", {})["proposals"][0]["revision"] == initial
    with pytest.raises(BusError):
        adopt(a, initial)
    with pytest.raises(BusError):
        adopt(c, initial)
    assert adopt(b, initial)["state"] == "adopted"
    next_job, hint = assign(a, c, TASK + " 부탁합니다", "second")
    assert ADVICE in hint and initial in hint and "private evidence" not in hint
    assert dispatch_advice(bus, {**c, "mode": "native_attached"}, next_job) == ""
    assert dispatch_advice(bus, {**c, "mode": "wrapped_app"}, next_job) == ""
    assert learning(bus, c["id"], "apply", {"job_id": next_job["id"]})["selected"]["revision"] == initial
    with pytest.raises(BusError):
        learning(bus, a["id"], "apply", {"job_id": next_job["id"]})
    with pytest.raises(BusError):
        learning(bus, b["id"], "match", {"job_id": next_job["id"]})
    other, hint = assign(c, b, "calendar schedule change timezone", "other")
    assert hint == ""
    bus.finish(other["id"], "failed", error="test failure")
    with pytest.raises(BusError, match="completed"):
        revise(b, other)
    bus.finish(next_job["id"], "completed", text="second evidence")
    revised = revise(c, next_job, initial)
    assert adopt(a, revised)["state"] == "adopted"
    third, hint = assign(a, c, TASK, "third")
    assert revised in hint and initial not in hint and "페이지" in hint
    assert learning(bus, c["id"], "match", {"job_id": third["id"]})["matches"][0]["similarity"] > .5
    reopened = BusStore(tmp_path)
    assert learning(reopened, c["id"], "inspect", {"revision": revised})["base"] == initial


def test_stale_peer_update_and_pause(tmp_path):
    bus = BusStore(tmp_path)
    agents = [bus.register("claude", name, mode="managed_new")[0] for name in "ABC"]
    a, b, c = agents
    bus.set_agent_roots(True)
    def task(target, key):
        receipt = bus.direct_prompt(a["id"], target["id"], TASK, key)
        job = bus.claim(target["id"])
        dispatch_advice(bus, target, job)
        bus.finish(job["id"], "completed", text="done")
        return receipt["job_id"]

    def propose(job_id, base=None):
        args = {"job_id": job_id, "advice": ADVICE, "strategy": "direct"}
        if base:
            args["base_revision"] = base
        return learning(bus, a["id"], "propose", args)["revision"]

    def decide(target, revision, decision="adopt"):
        return learning(bus, target["id"], "review", {"revision": revision, "decision": decision})

    r1 = propose(task(b, "one"))
    bus.set_paused(True)
    with pytest.raises(BusError, match="paused"):
        decide(b, r1)
    bus.set_paused(False)
    decide(b, r1)
    r2 = propose(task(b, "two"), r1)
    alternative = propose(task(c, "three"), r1)
    decide(b, r2)
    with pytest.raises(BusError, match="changed"):
        decide(c, alternative)
    assert decide(c, alternative, "reject")["state"] == "rejected"


def test_mcp_two_authenticated_identities(tmp_path):
    server = BusHTTPServer(tmp_path, providers="none", enable_native=False, discovery=[])
    (tmp_path / ".sharebus/private/runtime.json").write_text(json.dumps(server.runtime()), encoding="utf-8")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        bus = server.store
        a, token_a = bus.register("codex", "A", mode="managed_new")
        b, token_b = bus.register("codex", "B", mode="managed_new")
        bus.set_agent_roots(True)
        key = bus.direct_prompt(a["id"], b["id"], TASK, "example")["job_id"]
        bus.claim(b["id"])
        bus.finish(key, "completed", text="완료")
        async def exercise():
            async with connection(tmp_path) as session:
                async def call(token, action, fields):
                    return await invoke(session, "sharebus_learn", {
                        "action": action, "arguments_json": json.dumps(fields), "session_token": token})
                created = await call(token_a, "propose", {"job_id": key, "strategy": "direct", "advice": ADVICE})
                args = {"revision": created["revision"], "decision": "adopt"}
                assert (await call(token_b, "review", args))["state"] == "adopted"
                assert (await call(token_b, "match", {"job_id": key}))["matches"][0]["advice"] == ADVICE
        asyncio.run(exercise())
    finally:
        server.shutdown()
        thread.join(5)
        server.close()

