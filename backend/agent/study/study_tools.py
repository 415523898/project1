import json
import time

from agent.providers import provider
from agent.study import study_graph as rules
from agent.study import study_store as store
from agent.study.study_graph import StudyError, fail

_running = set()


def validate(value, schema, path="arguments"):
    types = {
        "object": dict,
        "array": list,
        "string": str,
        "integer": int,
        "boolean": bool,
        "null": type(None),
    }
    allowed = schema.get("type", [])
    allowed = allowed if isinstance(allowed, list) else [allowed]
    if allowed and not any(type(value) is types[kind] for kind in allowed):
        fail(f"{path} 类型错误，需要 {'/'.join(allowed)}。", "invalid_tool_arguments")
    if "enum" in schema and value not in schema["enum"]:
        fail(f"{path} 取值不在允许范围。", "invalid_tool_arguments")
    if type(value) is int and not schema.get("minimum", value) <= value <= schema.get(
        "maximum", value
    ):
        fail(f"{path} 整数超出范围。", "invalid_tool_arguments")
    if isinstance(value, dict):
        rules.whitelist(value, schema.get("properties", {}), schema.get("required", []))
        for key, item in value.items():
            validate(item, schema["properties"][key], path + "." + key)
    if isinstance(value, list):
        if not schema.get("minItems", 0) <= len(value) <= schema.get("maxItems", 200):
            fail(f"{path} 列表长度超出范围。", "invalid_tool_arguments")
        for index, item in enumerate(value):
            validate(item, schema["items"], f"{path}[{index}]")


def live(operation_id, data):
    if data.get("strategy") in {"tools_v1", "session_v1"}:
        if operation_id and operation_id in _running:
            return True
        return time.time() < data.get("lease_until", 0)
    return data.get("started_at", 0) > time.time() - 300


def public_progress(data):
    return {
        key: data[key]
        for key in (
            "phase",
            "message",
            "last_action",
            "completed_steps",
            "changed_batches",
            "graph_revision",
            "layout_revision",
            "event_sequence",
            "started_at",
            "updated_at",
            "resumed_from",
            "resume_count",
        )
        if key in data
    }


def fail_job(root, owner, operation_id, error, key="", run_id=None):
    public = (
        error.public()
        if isinstance(error, StudyError)
        else {
            "code": error.code if isinstance(error, provider.ProviderError) else "ai_failed",
            "error": str(error)[:600],
        }
    )
    public["error"] = (
        public.get("error", "整理失败。").replace(key, "[已隐藏]")
        if key
        else public.get("error", "整理失败。")
    )
    with store.connection(root, owner, write=True) as db:
        row = db.execute(
            "SELECT status,payload FROM jobs WHERE job_id=?", (operation_id,)
        ).fetchone()
        if not row:
            return
        data = json.loads(row[1])
        if row[0] != "running" or run_id and data.get("run_id") != run_id:
            return
        data.update(failure=public, phase="failed", message=public["error"], updated_at=time.time())
        db.execute(
            "UPDATE jobs SET status='failed',payload=? WHERE job_id=?",
            (store.encode(data), operation_id),
        )
        db.execute(
            "UPDATE operation_attempts SET status='failed',error=? WHERE operation_id=?",
            (store.encode(public), operation_id),
        )
