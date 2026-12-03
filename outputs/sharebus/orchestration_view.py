"""Bounded operator projection of direct assignments across native processes."""
from __future__ import annotations

from store import BusStore


TASK_LIMIT = 100
STATE_GROUPS = {
    "queued": "pending", "running": "working", "awaiting_native_reply": "working",
    "waiting_user": "needs_reply", "needs_human": "needs_attention",
    "completed": "done",
}


def orchestration_view(store: BusStore) -> dict:
    with store.connection() as db:
        rows = db.execute("""
            SELECT task.root_id, root.created_at AS started_at, owner.label AS owner_label,
                   sender.label AS sender_label, recipient.label AS recipient_label,
                   active.state
            FROM direct_prompts p
            JOIN jobs task ON task.id=p.job_id
            JOIN jobs active ON active.id=COALESCE(p.current_job_id,p.job_id)
            JOIN roots root ON root.id=task.root_id
            JOIN events first ON first.id=root.human_event_id
            LEFT JOIN agents owner ON owner.id=first.sender
            LEFT JOIN agents sender ON sender.id=p.sender
            JOIN agents recipient ON recipient.id=task.agent_id
            ORDER BY p.rowid DESC LIMIT ?
        """, (TASK_LIMIT + 1,)).fetchall()
    runs = {}
    counts: dict[str, int] = {}
    for row in rows[:TASK_LIMIT]:
        state = STATE_GROUPS.get(row["state"], "interrupted")
        counts[state] = counts.get(state, 0) + 1
        run = runs.setdefault(row["root_id"], {
            "initiator": row["owner_label"] or "사용자",
            "started_at": row["started_at"], "tasks": [],
        })
        run["tasks"].append({
            "sender": row["sender_label"] or "사용자",
            "recipient": row["recipient_label"], "state": state,
        })
    for run in runs.values():
        run["tasks"].reverse()
    return {"runs": list(runs.values()), "counts": counts, "has_older": len(rows) > TASK_LIMIT}
