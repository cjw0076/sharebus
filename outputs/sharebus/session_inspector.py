"""Operator session inventory. Only Sharebus-owned process handles and broker records are observed."""
from __future__ import annotations

import re
import time
import uuid
from pathlib import Path

from policy import read_policy

_MANAGED = {
    "codex": ("Codex app-server", "JSON-RPC · UTF-8 stdio", "initialize → thread/start 또는 thread/resume → turn/start → turn/completed"),
    "claude": ("Claude Code", "Stream JSON · UTF-8 stdio", "user → assistant / control_request → result"),
    "antigravity": ("Antigravity CLI", "Stream JSON · UTF-8 stdio", "user → step_update → result"),
}
_ATTACHED = {
    "codex": ("Codex Desktop", "Codex CLI queue", "정확한 thread에 제출 → 큐 접수 → 원 대화의 결과 회신"),
    "claude": ("Claude", "ListAgents / SendMessage", "네이티브 수신 주소 확인 → 전달 → 원 대화의 결과 회신"),
    "antigravity": ("Antigravity", "Sidecar / agentapi", "sidecar가 요청 수신 → send-message → 원 대화의 결과 회신"),
}
_HOST_CONFIGURATION = {
    "codex": (".codex/config.toml", ".codex/hooks.json"),
    "claude": (".claude.json", ".claude/settings.json"),
    "antigravity": (".gemini/config/config.json", ".gemini/config/mcp_config.json",
                    ".gemini/config/hooks.json", ".gemini/config/sidecars/sharebus/sidecar.json"),
}
ROUTES = frozenset(("/api/prompt", "/api/prompt/check", "/api/message", "/api/native/result",
                    "/api/artifact/publish", "/api/artifact/copy", "/api/learning", "/api/avalokita/peer",
                    "/api/wrapped/complete", "/api/wrapped/fail", "/api/wrapped/publish", "/api/wrapped/send"))


def _workspace_path(store, name):
    if not isinstance(name, str) or not name or len(name) > 1024 or any(ord(ch) < 32 for ch in name):
        return None
    path = Path(name)
    if path.drive and not path.is_absolute() or ".." in path.parts:
        return None
    try:
        relative = (store.workspace / path).relative_to(store.workspace)
    except ValueError:
        return None
    if not relative.parts or any(p.startswith(".") or ":" in p for p in relative.parts):
        return None
    return relative.as_posix()


def bind_process(store, adapter, agent_id, generation):
    """Opt-in diagnostic callback; store a bounded history outside the provider observer."""
    if not hasattr(adapter, "process_observer"):
        return
    key = uuid.uuid4().hex
    adapter.observation_key = key

    def observe(event, **values):
        with store.connection() as db:
            if event == "launch":
                db.execute("""INSERT INTO session_process
                    (id,agent,generation,pid,executable,cwd,started,subscription_only,relay_tools)
                    VALUES (?,?,?,?,?,?,?,?,?)""", (key, agent_id, generation, values["pid"], values["executable"],
                    values["cwd"], time.time(), int(adapter.subscription_only), int(values["relay_tools"])))
                db.execute("""DELETE FROM session_process WHERE agent=? AND id NOT IN
                    (SELECT id FROM session_process WHERE agent=? ORDER BY started DESC LIMIT 16)""", (agent_id, agent_id))
            elif event == "exit":
                db.execute("UPDATE session_process SET ended=?,exit_code=? WHERE id=? AND ended IS NULL",
                           (time.time(), values["exit_code"], key))
            elif event == "model":
                model = values.get("model")
                if isinstance(model, str) and re.fullmatch(r"[A-Za-z0-9.:/_-]{1,128}", model):
                    db.execute("UPDATE session_process SET model=? WHERE id=?", (model, key))
            elif event == "file" and values.get("operation") in {"Read", "Edit", "Write", "fileChange"}:
                location = _workspace_path(store, values.get("path"))
                if location:
                    db.execute("""INSERT INTO session_file(agent,launch,operation,path,seen) VALUES (?,?,?,?,?)
                        ON CONFLICT(agent,launch,operation,path) DO UPDATE SET seen=excluded.seen""",
                               (agent_id, key, values["operation"], location, time.time()))
                    db.execute("""DELETE FROM session_file WHERE agent=? AND rowid NOT IN
                        (SELECT rowid FROM session_file WHERE agent=? ORDER BY seen DESC LIMIT 64)""", (agent_id, agent_id))
    adapter.process_observer = observe


def observe_route(store, actor, route):
    with store.connection() as db:
        db.execute("""INSERT INTO session_operation(agent,route,uses,last_seen) VALUES (?,?,1,?)
            ON CONFLICT(agent,route) DO UPDATE SET uses=uses+1,last_seen=excluded.last_seen""",
                   (actor, route, time.time()))


def inspect_session(store, agent_id, supervisor):
    agent = store.agent(agent_id)
    with supervisor._lock:
        adapter = supervisor._adapters.get(agent_id)
        key = getattr(adapter, "observation_key", None)
        live_pid = getattr(adapter, "pid", None) if key else None
    with store.connection() as db:
        processes = [dict(row) for row in db.execute("""SELECT id,generation,pid,executable,cwd,started,ended,
            exit_code,model,subscription_only,relay_tools FROM session_process WHERE agent=?
            ORDER BY started DESC LIMIT 16""", (agent_id,))]
        for process in processes:
            running = process.pop("id") == key and process["pid"] == live_pid
            process["status"] = "running" if running else "exited" if process["ended"] is not None else "last_seen"
        operations = [dict(row) for row in db.execute(
            "SELECT route,uses,last_seen FROM session_operation WHERE agent=? ORDER BY last_seen DESC", (agent_id,))]
        files = [dict(row) for row in db.execute("""SELECT filename,relative_path,size,created_at FROM artifacts
            WHERE owner=? ORDER BY created_at DESC LIMIT 24""", (agent_id,))]
        usage = [dict(row) for row in db.execute("""SELECT f.path,f.operation,f.seen,p.generation FROM session_file f
            JOIN session_process p ON p.id=f.launch WHERE f.agent=? ORDER BY f.seen DESC LIMIT 64""", (agent_id,))]
        jobs = [dict(row) for row in db.execute("""SELECT id,event_id,root_id,state,created_at FROM jobs
            WHERE agent_id=? ORDER BY created_at DESC LIMIT 12""", (agent_id,))]
        hook = db.execute("SELECT native_hook_source,hook_source,updated_at FROM auto_contexts WHERE agent_id=?",
                          (agent_id,)).fetchone()
    provider, mode = agent["provider"], agent["mode"]
    profile = _MANAGED.get(provider) if mode.startswith("managed") else (
        _ATTACHED.get(provider) if mode == "native_attached" else None)
    if mode == "wrapped_app":
        profile = ("연결된 앱", "Loopback HTTP · JSON", "앱 연결 → 임대 갱신 / 작업 요청 → 완료·오류 / 선택한 자료 게시")
    name, transport, frames = profile or ("등록된 참가자", "MCP / Loopback HTTP · JSON", "상태·수신함 조회 → 응답·확인")
    relative_paths = ["SHAREBUS.md", ".sharebus/team.json", agent["folder"] + "/manifest.json"]
    if mode.startswith("managed") and provider == "antigravity":
        relative_paths.append(".agents/mcp_config.json")
    if mode.startswith("managed") and provider == "claude":
        relative_paths.append(".sharebus/private/logs/" + agent_id + "-mcp.json")
    references = []
    candidates = [(name_path, store.workspace / name_path, "workspace") for name_path in relative_paths]
    candidates += [("~/" + suffix, Path.home() / suffix, "host_candidate")
                   for suffix in _HOST_CONFIGURATION.get(provider, ())]
    for name_path, path, source in candidates:
        try:
            store.reject_linked_path(path)
            present = path.is_file()
        except (ValueError, OSError):
            present = None
        references.append({"path": name_path, "present": present, "scope": source})
    try:
        preferences = read_policy(store.workspace, workspace_guard=store.guard_workspace)
        main = ((preferences["team"] or {}).get("providers", {}).get(provider, {}).get("main") or {})
    except (ValueError, OSError):
        main = {}
    return {"agent": {k: agent[k] for k in ("id", "label", "provider", "mode", "state", "role", "native_session_id", "generation")},
            "workspace": str(store.workspace), "session_folder": agent["folder"],
            "protocol": {"endpoint": name, "transport": transport, "lifecycle": frames,
                         "agent_bus": "MCP stdio → 인증된 loopback HTTP" if mode != "wrapped_app" else "WrappedApp SDK → 인증된 loopback HTTP"},
            "references": references, "shared_files": files, "provider_file_reports": usage,
            "processes": processes, "broker_operations": operations,
            "jobs": jobs, "observed_hook": dict(hook) if hook else None,
            "requested_profile": {k: main.get(k) for k in ("display_model", "model_id", "effort")},
            "declared_capabilities": agent["capabilities"],
            "configured_env_names": ["SHAREBUS_MANAGED", "SHAREBUS_WORKSPACE", "SHAREBUS_AGENT_ID",
                                     "SHAREBUS_AGENT_TOKEN_FILE"] if processes else [],
            "controls_url": "/assets/console-classic.html",
            "visibility": "파일 사용 기록은 공급자가 성공으로 보고한 작업실 내 일반 경로입니다. 비공개 경로·파일 내용·셸 내부 동작·환경 변수 값은 수집하지 않습니다."}
