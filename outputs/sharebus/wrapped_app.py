"""An opt-in application consumes Sharebus jobs through its own public API."""
from __future__ import annotations

import hashlib
import re
import secrets
import sqlite3
import time
import uuid
from pathlib import Path
from urllib.request import Request

from store import BusError, BusStore, MAX_ARTIFACT, MAX_BODY

LEASE_SECONDS = 45


def register_app(store: BusStore, body: dict) -> dict:
    key, label = body.get("app_key"), body.get("label")
    if (set(body) != {"app_key", "label"} or not isinstance(key, str)
            or not re.fullmatch(r"[a-z][a-z0-9.-]{0,62}", key)
            or not isinstance(label, str) or not label.strip() or len(label) > 160):
        raise BusError("Supply a lowercase app key and a display label")
    identity = "wrapped:" + key
    try:
        agent, _ = store.register("other", label, mode="wrapped_app", native_session_id=identity)
    except BusError as error:
        if error.status != 409:
            raise
        with store.connection() as db:
            agent = db.execute("SELECT id, mode, label FROM agents WHERE provider='other' AND native_session_id=?",
                               (identity,)).fetchone()
        if agent is None or agent["mode"] != "wrapped_app" or agent["label"] != label:
            raise BusError("This app key is already bound to another registration", 409) from None
    return {"agent_id": agent["id"], "app_key": key, "label": label}


def require_lease(db: sqlite3.Connection, actor: str, lease: str, *, renew=False) -> None:
    now = time.time()
    active = db.execute("SELECT lease_hash,expires_at FROM wrapped_sessions WHERE agent_id=?", (actor,)).fetchone()
    if active is None or active["expires_at"] <= now or not secrets.compare_digest(active["lease_hash"], lease):
        raise BusError("App session expired or belongs to another process", 409)
    if renew:
        db.execute("UPDATE wrapped_sessions SET expires_at=? WHERE agent_id=?", (now + LEASE_SECONDS, actor))


def verify_read(store: BusStore, actor: str, supplied: str) -> None:
    if not isinstance(supplied, str) or not re.fullmatch(r"[0-9a-f]{64}", supplied):
        raise BusError("An active app session is required", 403)
    with store.connection() as db:
        require_lease(db, actor, hashlib.sha256(supplied.encode("ascii")).hexdigest())


def _mark_abandoned(store: BusStore, db: sqlite3.Connection, actor: str) -> None:
    """On loss of the consumer, fence already claimed work without a second delivery."""
    job = db.execute("SELECT id,root_id FROM jobs WHERE agent_id=? AND state='running'", (actor,)).fetchone()
    if job:
        reason = "App disconnected during this job; review its outcome before issuing a new task."
        db.execute("UPDATE jobs SET state='needs_human',finished_at=?,error=? WHERE id=?", (time.time(), reason, job["id"]))
        db.execute("UPDATE agents SET active_root=NULL,state=CASE WHEN state IN ('paused','stopped') THEN state "
                   "ELSE 'needs_human' END,error=? WHERE id=?", (reason, actor))
        store._insert_event(db, "notice", "system", "user", reason, job["root_id"], {"job_id": job["id"]})


def expire_sessions(store: BusStore) -> None:
    with store.connection() as db:
        if not db.execute("SELECT 1 FROM wrapped_sessions WHERE expires_at<=? LIMIT 1", (time.time(),)).fetchone():
            return
        db.execute("BEGIN IMMEDIATE")
        expired = db.execute("SELECT agent_id FROM wrapped_sessions WHERE expires_at<=?", (time.time(),)).fetchall()
        for row in expired:
            _mark_abandoned(store, db, row["agent_id"])
            db.execute("DELETE FROM wrapped_sessions WHERE agent_id=?", (row["agent_id"],))


def app_request(store: BusStore, actor: str, operation: str, body: dict) -> dict:
    if actor == "user":
        raise BusError("An enrolled app credential is required", 403)
    app = store.agent(actor)
    if app["mode"] != "wrapped_app":
        raise BusError("An enrolled app credential is required", 403)
    fields = {"lease"}
    if operation in {"complete", "fail"}:
        fields.update(("job_id", "event_id", "text"))
    elif operation == "send":
        fields.update(("target", "body", "request_id"))
    elif operation == "publish":
        fields.update(k for k in ("source", "text", "filename") if k in body)
    elif operation == "receipt":
        fields.add("job_id")
    elif operation == "check":
        fields.update(("job_ids", "wait_ms"))
    elif operation not in {"open", "renew", "poll", "close", "targets", "artifacts"}:
        raise BusError("Unknown app operation", 404)
    if (set(body) != fields or not all(isinstance(body[k], str) for k in fields - {"job_ids", "wait_ms"})
            or not re.fullmatch(r"[0-9a-f]{64}", body["lease"])):
        raise BusError("Invalid wrapped app request")
    lease = hashlib.sha256(body["lease"].encode("ascii")).hexdigest()
    if operation == "check":
        from coordination import check_prompts
        return check_prompts(store, actor, body["job_ids"], body["wait_ms"], wrapped_lease=lease)
    if operation in {"receipt", "targets", "artifacts"}:
        with store.connection() as db:
            db.execute("BEGIN")
            require_lease(db, actor, lease)
            if operation == "receipt":
                return store._prompt_receipt(db, actor, body["job_id"])
            if operation == "artifacts":
                rows = db.execute("SELECT id,filename,size,sha256 FROM artifacts WHERE owner=? "
                                  "ORDER BY created_at DESC LIMIT 200", (actor,))
                return {"artifacts": [dict(row) for row in rows]}
            sender = db.execute("SELECT * FROM agents WHERE id=?", (actor,)).fetchone()
            available = [] if store._direct_sender_error(db, sender, time.time()) else [
                {"id": row["id"], "label": row["label"]} for row in db.execute("SELECT * FROM agents ORDER BY label,id")
                if not store._direct_target_error(db, actor, row)]
            return {"agents": available}
    if operation == "send":
        return store.direct_prompt(actor, body["target"], body["body"], body["request_id"], wrapped_lease=lease)
    if operation == "publish":
        with store.connection() as db:
            require_lease(db, actor, lease)
        return {"artifact": store.publish(actor, source=body.get("source"), text=body.get("text"),
                                          filename=body.get("filename"), wrapped_lease=lease)}
    if operation == "poll":
        job = store.claim(actor, wrapped_lease=lease)
        value = None if job is None else {"job_id": job["id"], "event_id": job["event_id"], "root_id": job["root_id"],
                                          "sender": job["event"]["sender"], "body": job["event"]["body"]}
        return {"job": value}
    if operation in {"complete", "fail"}:
        text = body["text"]
        if not text.strip() or len(text.encode("utf-8")) > MAX_BODY:
            raise BusError("Supply a result or failure reason of up to 64 KiB")
        state = store.finish(body["job_id"], "completed" if operation == "complete" else "failed",
                             text=text if operation == "complete" else "", error=text if operation == "fail" else None,
                             expected_native=(actor, body["event_id"], app["native_session_id"]), wrapped_lease=lease)
        return {"job_id": body["job_id"], "state": state}
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        now = time.time()
        if operation == "open":
            previous = db.execute("SELECT * FROM wrapped_sessions WHERE agent_id=?", (actor,)).fetchone()
            if previous and previous["expires_at"] > now and not secrets.compare_digest(previous["lease_hash"], lease):
                raise BusError("App already has a connected process", 409)
            if previous and previous["expires_at"] <= now:
                _mark_abandoned(store, db, actor)
            db.execute("INSERT OR REPLACE INTO wrapped_sessions VALUES(?,?,?)", (actor, lease, now + LEASE_SECONDS))
        else:
            require_lease(db, actor, lease, renew=operation == "renew")
            if operation == "close":
                _mark_abandoned(store, db, actor)
                db.execute("DELETE FROM wrapped_sessions WHERE agent_id=?", (actor,))
    return {"connected": operation != "close", "lease_seconds": LEASE_SECONDS}


class WrappedApp:
    """Use with a registered app ID. Run network operations off a GUI event loop."""

    def __init__(self, workspace: str | Path, agent_id: str):
        from mcp_server import BusClient, _read_private
        self.workspace = Path(workspace).resolve(strict=True)
        self.agent_id = str(uuid.UUID(agent_id))
        self.client = BusClient("other", self.workspace)
        self._token = _read_private(self.workspace / ".sharebus" / "private" / "credentials" /
                                    (self.agent_id + ".token"), self.workspace)
        self._lease = secrets.token_hex(32)

    def _request(self, operation: str, **fields) -> dict:
        return self.client.request(self.workspace, "/api/wrapped/" + operation, self._token, {"lease": self._lease, **fields})

    def __enter__(self):
        self._request("open")
        return self

    def __exit__(self, exc_type, exc, traceback):
        try:
            self._request("close")
        except Exception:
            if exc_type is None:
                raise

    def poll(self) -> dict | None:
        """Claim at most one new job. A lost HTTP reply does not replay work."""
        return self._request("poll")["job"]

    def renew(self) -> None:
        """Call during slow native operations before the current lease expires."""
        self._request("renew")

    def complete(self, job: dict, text: str) -> dict:
        return self._request("complete", job_id=job["job_id"], event_id=job["event_id"], text=text)

    def fail(self, job: dict, reason: str) -> dict:
        return self._request("fail", job_id=job["job_id"], event_id=job["event_id"], text=reason)

    def send(self, target: str, body: str, request_id: str) -> dict:
        return self._request("send", target=target, body=body, request_id=request_id)

    def receipt(self, job_id: str) -> dict:
        return self._request("receipt", job_id=str(uuid.UUID(job_id)))

    def check(self, job_ids: list[str], *, wait_ms: int = 0) -> dict:
        return self._request("check", job_ids=job_ids, wait_ms=wait_ms)

    def targets(self) -> list[dict]:
        return self._request("targets")["agents"]

    def artifacts(self) -> list[dict]:
        return self._request("artifacts")["artifacts"]

    def download(self, artifact_id: str) -> bytes:
        url = self.client.runtime(self.workspace)["url"] + "/api/artifacts/" + str(uuid.UUID(artifact_id))
        request = Request(url, headers={"Authorization": "Bearer " + self._token, "X-Sharebus-Request": "1",
                                        "X-Sharebus-App-Session": self._lease})
        with self.client.opener.open(request, timeout=self.client.request_timeout) as response:
            content = response.read(MAX_ARTIFACT + 1)
        if len(content) > MAX_ARTIFACT:
            raise BusError("Artifact exceeds the size limit")
        return content

    def publish(self, *, source: str | None = None, text: str | None = None, filename: str | None = None) -> dict:
        fields = {k: v for k, v in {"source": source, "text": text, "filename": filename}.items() if v is not None}
        return self._request("publish", **fields)["artifact"]
