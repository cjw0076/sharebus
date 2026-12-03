import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from orchestration_view import orchestration_view
from store import BusStore


def test_direct_handoffs_follow_root_and_hide_contents_and_ids(tmp_path):
    store = BusStore(tmp_path)
    first = store.register("codex", "기획", mode="managed_new")[0]["id"]
    second = store.register("claude", "개발", mode="managed_new")[0]["id"]
    store.notice("private log")
    store.send("user", first, "untracked", "progress")
    assert orchestration_view(store) == {"runs": [], "counts": {}, "has_older": False}
    parent = store.direct_prompt("user", first, "private task", "key-1")
    store.claim(first)
    child = store.direct_prompt(first, second, "private instructions", "key-2")
    waiting = orchestration_view(store)
    assert waiting["counts"] == {"working": 1, "pending": 1}
    assert waiting["runs"][0]["tasks"] == [
        {"sender": "사용자", "recipient": "기획", "state": "working"},
        {"sender": "기획", "recipient": "개발", "state": "pending"},
    ]
    assert len(waiting["runs"]) == 1
    store.claim(second)
    store.finish(child["job_id"], "completed", text="private output")
    store.finish(parent["job_id"], "interrupted", error="private reason")
    store.direct_prompt("user", second, "private later", "key-3")
    board = orchestration_view(store)
    assert board["counts"] == {"done": 1, "interrupted": 1, "pending": 1}
    assert len(board["runs"]) == 2
    encoded = json.dumps(board)
    for sensitive in [first, second, parent["root_id"], parent["job_id"], "private", "key-"]:
        assert sensitive not in encoded


def test_human_question_and_continuation_stay_on_original_assignment(tmp_path):
    store = BusStore(tmp_path)
    target = store.register("claude", "검토", mode="native_attached", native_session_id="native")[0]["id"]
    store.direct_prompt("user", target, "review", "request")
    store.claim(target)
    question = store.send(target, "user", "clarify?", "question")["event"]
    assert orchestration_view(store)["counts"] == {"needs_reply": 1}
    store.send("user", target, "answer", "answer", in_reply_to=question["id"])
    assert orchestration_view(store)["counts"] == {"pending": 1}
    active = store.claim(target)
    store.finish(active["id"], "completed", text="final")
    assert orchestration_view(store)["counts"] == {"done": 1}


def test_recent_window_marks_older_tasks(monkeypatch, tmp_path):
    monkeypatch.setattr("orchestration_view.TASK_LIMIT", 2)
    store = BusStore(tmp_path)
    target = store.register("claude", "검토", mode="managed_new")[0]["id"]
    for number in range(3):
        store.direct_prompt("user", target, "prompt", str(number))
    result = orchestration_view(store)
    assert result["has_older"] and len(result["runs"]) == 2
    assert result["counts"] == {"pending": 2}
