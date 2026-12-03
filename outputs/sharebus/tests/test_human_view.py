import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from human_view import CATALOG, PAGE_SIZE, VERSION, human_view
from store import BusError, BusStore


def components(page):
    messages = page["messages"]
    assert len(messages) % 2 == 0
    surfaces = []
    for create, update in zip(messages[::2], messages[1::2]):
        assert create["version"] == update["version"] == VERSION
        assert create["createSurface"]["catalogId"] == CATALOG
        assert create["createSurface"]["surfaceId"] == update["updateComponents"]["surfaceId"]
        surfaces.append({part["id"]: part for part in update["updateComponents"]["components"]})
    return surfaces


def test_human_feed_only_returns_selected_outputs_and_human_job_completions(tmp_path):
    s = BusStore(tmp_path)
    first = s.register("codex", "First", mode="managed_new")[0]["id"]
    second = s.register("claude", "Second", mode="managed_new")[0]["id"]
    s.send("user", first, "original", "task")
    job = s.claim(first)
    s.send(first, second, "peer prompt", "task")
    peer = s.claim(second)
    s.send(second, first, "intermediate", "progress")
    s.notice("raw transport")
    s.send(second, "user", "deliberate result", "result")
    s.finish(peer["id"], "completed", text="intermediate peer completion")
    assert [card["body"]["text"] for card in components(human_view(s))] == ["deliberate result"]
    s.finish(job["id"], "completed", text="human job completion")
    s.send("user", first, "another prompt", "task")
    s.finish(s.claim(first)["id"], "failed", text="partial stdout")
    assert [card["body"]["text"] for card in components(human_view(s))] == [
        "human job completion", "deliberate result"]


def test_actionable_question_uses_the_original_event_and_never_promotes_text_to_components(tmp_path):
    s = BusStore(tmp_path)
    agent = s.register("claude", "<b>label</b>", mode="native_attached", native_session_id="test")[0]["id"]
    s.send("user", agent, "initial job", "task")
    job = s.claim(agent)
    text = '<img src=x onerror="danger()">\n{"component":"Button","action":"shell"}'
    question = s.send(agent, "user", text, "question")["event"]
    assert question["metadata"]["waiting_job_id"] == job["id"]
    card, = components(human_view(s))
    assert card["author"]["text"] == "<b>label</b>"
    assert card["body"] == {"component": "Text", "id": "body", "text": text}
    action = card["reply"]["action"]["event"]
    assert action == {"name": "replyToQuestion", "context": {"eventId": question["id"], "agentId": agent}}
    s.set_paused(True)
    assert "reply" not in components(human_view(s))[0]
    s.set_paused(False)
    s.send("user", agent, "the answer", "answer", in_reply_to=question["id"])
    assert "reply" not in components(human_view(s))[0]


@pytest.mark.parametrize("peer_requested", [True, False])
def test_human_answer_preserves_requester_through_multiple_continuations(tmp_path, peer_requested):
    s = BusStore(tmp_path)
    sender = s.register("codex", "Owner", mode="managed_new")[0]["id"]
    target = s.register("claude", "Worker", mode="managed_new")[0]["id"]
    s.set_agent_roots(True)
    actor = sender if peer_requested else "user"
    initial = s.direct_prompt(actor, target, "original request", "continuation-1")
    job = s.claim(target)
    for question_text in ("Which file?", "Which section?"):
        question = s.send(target, "user", question_text, "question")["event"]
        assert question["metadata"]["waiting_job_id"] == job["id"]
        s.send("user", target, "selected", "answer", in_reply_to=question["id"])
        job = s.claim(target)
    s.finish(job["id"], "completed", text="automatic final")
    assert s.prompt_receipt(actor, initial["job_id"])["result"] == "automatic final"
    s.send(target, "user", "selected human summary", "result")
    cards = components(human_view(s))
    expected = ["selected human summary"]
    if not peer_requested:
        expected.append("automatic final")
    assert [card["body"]["text"] for card in cards] == [*expected, "Which section?", "Which file?"]
    assert all("reply" not in card for card in cards)


@pytest.mark.parametrize("peer_requested", [True, False])
def test_historical_attached_question_keeps_original_requester_without_lineage_fields(tmp_path, peer_requested):
    s = BusStore(tmp_path)
    sender = s.register("codex", mode="managed_new")[0]["id"]
    target = s.register("claude", mode="native_attached", native_session_id="test")[0]["id"]
    s.set_agent_roots(True)
    actor = sender if peer_requested else "user"
    s.send(actor, target, "legacy request", "task")
    s.claim(target)
    for prompt in ("first question", "second question"):
        question = s.send(target, "user", prompt, "question")["event"]
        answer = s.send("user", target, "reply", "answer", in_reply_to=question["id"])["event"]
        assert answer["metadata"]["original_requester"] == actor
        job = s.claim(target)
    s.finish(job["id"], "completed", text="legacy final")
    with s.connection() as db:
        db.execute("""UPDATE events SET metadata=json_remove(metadata,'$.original_requester','$.direct_prompt_sender')
                      WHERE kind='answer'""")
    bodies = [card["body"]["text"] for card in components(human_view(s))]
    assert ("legacy final" in bodies) == (not peer_requested)


def test_newest_first_cursor_skips_machine_traffic_between_pages(tmp_path):
    s = BusStore(tmp_path)
    agent = s.register("claude", "Research")[0]["id"]
    for number in range(PAGE_SIZE + 1):
        s.send(agent, "user", str(number), "result")
        s.notice("wire log")
    newest = human_view(s)
    older = human_view(s, before=newest["next_before"])
    assert [card["body"]["text"] for card in components(newest)] == list(map(str, range(PAGE_SIZE, 0, -1)))
    assert [card["body"]["text"] for card in components(older)] == ["0"]
    assert older["next_before"] is None
    for invalid in (True, -1, 0, "2", 2**63):
        with pytest.raises(BusError):
            human_view(s, before=invalid)
