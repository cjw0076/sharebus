"""Operator's selected Sharebus output, encoded as A2UI v0.9.1 surfaces."""
from __future__ import annotations

from store import BusError, BusStore

VERSION = "v0.9.1"
CATALOG = "https://a2ui.org/specification/v0_9_1/catalogs/basic/catalog.json"
PAGE_SIZE = 30


def human_view(store: BusStore, *, before: int | None = None) -> dict:
    if before is not None and (type(before) is not int or not 1 <= before < 2**63):
        raise BusError("Invalid human view cursor")
    # Automatic final text belongs to the original requester. Explicit results
    # addressed to the operator are still visible when produced during peer work.
    with store.connection() as db:
        rows = db.execute("""
            SELECT e.seq,e.id,e.sender,e.kind,e.body,a.label,
              (e.kind='question' AND a.state NOT IN ('paused','stopped')
               AND (SELECT value FROM config WHERE key='paused') != 'true'
               AND NOT EXISTS (
                 SELECT 1 FROM events reply WHERE reply.sender='user'
                   AND json_extract(reply.metadata,'$.in_reply_to')=e.id)
               AND (json_extract(e.metadata,'$.waiting_job_id') IS NULL
                    OR (waiting.state='waiting_user' AND a.state='waiting_for_user'
                        AND waiting.agent_id=a.id AND waiting.root_id=a.active_root))
              ) AS can_reply
            FROM events e JOIN agents a ON a.id=e.sender
            LEFT JOIN jobs completed ON completed.id=json_extract(e.metadata,'$.job_id')
            LEFT JOIN events original ON original.id=completed.event_id
            LEFT JOIN jobs waiting ON waiting.id=json_extract(e.metadata,'$.waiting_job_id')
            WHERE e.recipient='user' AND e.kind IN ('question','result') AND e.seq < ?
              AND (e.kind='question' OR json_extract(e.metadata,'$.job_id') IS NULL
                   OR (completed.agent_id=e.sender AND completed.state='completed'
                       AND COALESCE(json_extract(original.metadata,'$.original_requester'),
                                    json_extract(original.metadata,'$.direct_prompt_sender'),
                                    CASE WHEN original.sender='user' AND json_extract(original.metadata,'$.in_reply_to') IS NOT NULL THEN (
                                      -- Older bus records did not store the original requester on answers.
                                      WITH RECURSIVE lineage(seq,sender,metadata) AS (
                                        SELECT original.seq,original.sender,original.metadata
                                        UNION ALL
                                        SELECT prior.seq,prior.sender,prior.metadata FROM lineage
                                        JOIN events q ON q.id=json_extract(lineage.metadata,'$.in_reply_to')
                                        JOIN jobs w ON w.id=json_extract(q.metadata,'$.waiting_job_id') AND w.agent_id=q.sender
                                        JOIN events prior ON prior.id=w.event_id AND prior.seq<lineage.seq
                                      )
                                      SELECT COALESCE(json_extract(metadata,'$.original_requester'),
                                                      json_extract(metadata,'$.direct_prompt_sender'),sender)
                                      FROM lineage ORDER BY seq LIMIT 1
                                    ) ELSE original.sender END)='user'))
            ORDER BY e.seq DESC LIMIT ?
        """, (before if before is not None else 2**63 - 1, PAGE_SIZE + 1)).fetchall()
    messages = []
    for row in rows[:PAGE_SIZE]:
        surface_id = "output-" + row["id"]
        children = ["author", "body"]
        components = [
            {"id": "root", "component": "Column", "children": children},
            {"id": "author", "component": "Text", "text": row["label"], "variant": "caption"},
            {"id": "body", "component": "Text", "text": row["body"]},
        ]
        if row["can_reply"]:
            children.append("reply")
            components.extend([
                {"id": "reply", "component": "Button", "child": "reply-label",
                 "action": {"event": {"name": "replyToQuestion",
                                      "context": {"eventId": row["id"], "agentId": row["sender"]}}}},
                {"id": "reply-label", "component": "Text", "text": "답변하기"},
            ])
        messages.extend([
            {"version": VERSION, "createSurface": {"surfaceId": surface_id, "catalogId": CATALOG}},
            {"version": VERSION, "updateComponents": {"surfaceId": surface_id, "components": components}},
        ])
    return {"messages": messages, "next_before": rows[PAGE_SIZE - 1]["seq"] if len(rows) > PAGE_SIZE else None}
