"""Read bounded snapshots of a coordinator's direct assignments."""
from __future__ import annotations

import time

from store import BusError, BusStore


def check_prompts(store: BusStore, actor: str, job_ids: list[str], wait_ms: int = 0, *, wrapped_lease=None) -> dict:
    if (not isinstance(job_ids, list) or not 1 <= len(job_ids) <= 32
            or any(not isinstance(key, str) or not 1 <= len(key) <= 128 for key in job_ids)
            or len(set(job_ids)) != len(job_ids)):
        raise BusError("Supply 1 to 32 distinct direct job IDs")
    if type(wait_ms) is not int or not 0 <= wait_ms <= 5000:
        raise BusError("wait_ms must be an integer from 0 to 5000")

    deadline = time.monotonic() + wait_ms / 1000
    initial_states = None
    while True:
        with store.connection() as db:
            db.execute("BEGIN")
            if wrapped_lease is not None:
                from wrapped_app import require_lease
                require_lease(db, actor, wrapped_lease)
            receipts = [store._prompt_receipt(db, actor, key) for key in job_ids]
            paused = db.execute("SELECT value FROM config WHERE key='paused'").fetchone()[0] == "true"
            targets = [item["target"] for item in receipts]
            slots = ",".join("?" for _ in targets)
            target_states = dict(db.execute(f"SELECT id,state FROM agents WHERE id IN ({slots})", targets))
        states = []
        for item in receipts:
            state = item["state"]
            if state in {"queued", "running", "awaiting_native_reply"}:
                if paused or target_states[item["target"]] in {"paused", "stopped"}:
                    state = "paused"
                elif target_states[item["target"]] in {"needs_human", "waiting_for_user"}:
                    state = "needs_attention"
            item["coordination_state"] = state
            states.append(state)
            # Preserve the MCP transport limit across 32 large native replies.
            # An individual receipt always retains the complete answer.
            for field in ("result", "error"):
                value = item[field]
                if value and len(value) > 4096:
                    item[field] = value[:4096]
                    item[field + "_truncated"] = True
        if all(state == "completed" for state in states):
            status = "all_completed"
        elif any(state not in {"completed", "queued", "running", "awaiting_native_reply", "paused"} for state in states):
            status = "needs_attention"
        elif "paused" in states:
            status = "paused"
        else:
            status = "working"
        remaining = deadline - time.monotonic()
        changed = initial_states is not None and states != initial_states
        if status != "working" or changed or remaining <= 0:
            return {"status": status, "receipts": receipts,
                    "timed_out": bool(wait_ms and status == "working" and not changed and remaining <= 0)}
        initial_states = states
        time.sleep(min(remaining, 0.15))
