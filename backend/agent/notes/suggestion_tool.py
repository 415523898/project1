import json
import re

from prompts.notes import SUGGESTION_NAME as NAME

from agent.notes import note_memory
from agent.notes.note_document import NoteError, check_text, integer
from config import NOTE_SUGGESTION_CHARS, NOTE_SUGGESTIONS_PER_TURN

KINDS = ("补充内容", "补充结果", "修正内容", "完善表述")
FIELDS = {
    "kind": {"type": "string", "enum": list(KINDS)},
    "anchor": {"type": "string", "description": "现有笔记标题或段落中的原文短句"},
    "original": {"type": "string", "description": "替换的原文，新增时为空字符串"},
    "content": {"type": "string", "maxLength": NOTE_SUGGESTION_CHARS},
    "basis": {"type": "string", "description": "会话原句，有实验时可留空"},
    "experiments": {
        "type": "array",
        "items": {
            "type": "object",
            "additionalProperties": False,
            "properties": {"id": {"type": "string"}, "version": {"type": "integer"}},
            "required": ["id", "version"],
        },
    },
}
TOOL = {
    "type": "function",
    "function": {
        "name": NAME,
        "description": "对照已产生的证据，给关联笔记提供可直接复制的补充或修正，不安排下一步。",
        "parameters": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "items": {
                    "type": "array",
                    "maxItems": NOTE_SUGGESTIONS_PER_TURN,
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        "properties": FIELDS,
                        "required": list(FIELDS),
                    },
                }
            },
            "required": ["items"],
        },
    },
}
FUTURE = re.compile(
    r"下一步|接下来|后续(?:可以|需要|建议|尝试|再)|建议(?:你|先|再|将|在|尝试|添加|补充)|可以(?:继续|考虑|尝试|再做)|不妨|请(?:先|再|尝试|运行|添加)|待办|计划(?:尝试|运行)|next step",
    re.I,
)


def note_outline(snapshot):
    titles = [
        text
        for kind, text in note_memory._paragraphs(json.loads(snapshot["body"]))
        if kind == "heading" and text
    ]
    return {"title": snapshot["title"], "headings": "\n".join(titles)[:NOTE_SUGGESTION_CHARS]}


def parse(arguments):
    data = json.loads(arguments or "{}")
    items = data.get("items") if isinstance(data, dict) else None
    if not isinstance(items, list) or len(items) > NOTE_SUGGESTIONS_PER_TURN:
        return []
    result = []
    for item in items:
        if not isinstance(item, dict) or item.get("kind") not in KINDS:
            continue
        try:
            values = {
                key: check_text(item.get(key, ""), NOTE_SUGGESTION_CHARS).strip()
                for key in ("kind", "anchor", "original", "content", "basis")
            }
            refs = item.get("experiments", [])
            if not isinstance(refs, list) or len(refs) > NOTE_SUGGESTIONS_PER_TURN:
                continue
            if any(not isinstance(ref, dict) for ref in refs):
                continue
            values["experiments"] = [
                (check_text(ref.get("id"), 128), integer(ref.get("version"), 1, 2**31 - 1))
                for ref in refs
            ]
            if not values["content"] or FUTURE.search(values["content"]):
                continue
            if values["kind"] in KINDS[2:] and not values["original"]:
                continue
            if not refs and (
                values["kind"] == "补充结果"
                or not values["basis"]
                or re.search(
                    r"实验\s*\d|(?:RMSE|MAE|AUC|准确率|召回率|F1)\D{0,10}\d",
                    values["content"],
                    re.I,
                )
            ):
                continue
            result.append(values)
        except NoteError:
            continue
    return result


def submit(session, call):
    accepted = False
    if session.request.allow_note_suggestions and session.pending_suggestions is None:
        try:
            session.pending_suggestions = parse(call["function"].get("arguments"))
        except (ValueError, TypeError, RecursionError):
            session.suggestion_error = "invalid_arguments"
            session.pending_suggestions = []
        accepted = bool(session.pending_suggestions)
    session.metadata_call_ids.add(call["id"])
    session.messages.append(
        {
            "role": "tool",
            "tool_call_id": call["id"],
            "content": json.dumps(
                {"submitted": accepted, "note": "正文未改动，无需重复提交，请正常回答用户。"},
                ensure_ascii=False,
            ),
        }
    )


def skip_reason(*, snapshot, eligible, quote, memory):
    if not eligible:
        return "unsupported_turn"
    if not snapshot:
        return "unbound"
    if quote:
        return "quoted_text"
    if memory is not None:
        return "explicit_memory"
    return None
