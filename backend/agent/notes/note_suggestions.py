import copy
import json
import logging
import sqlite3

from agent import eventlog
from agent.notes import note_memory, notes_store
from agent.notes import suggestion_validation as validation
from agent.notes.note_document import NoteError, check_text, compact
from config import NOTES_MAX_DOCUMENT_BYTES

LOGGER = logging.getLogger(__name__)


def _lines(node):
    if node["type"] in ("table", "codeBlock", "noteFormula", "noteImage", "horizontalRule"):
        yield "\0"
    elif node["type"] in ("heading", "paragraph", "detailsSummary"):
        yield "".join(
            "\n"
            if child["type"] == "hardBreak"
            else child["text"]
            if child["type"] == "text"
            and not any(mark["type"] == "code" for mark in child.get("marks", []))
            else "\0"
            for child in node.get("content", [])
        )
    else:
        for child in node.get("content", []):
            yield from _lines(child)


def quote(snapshot, session, value):
    if value is None:
        return None
    stale = NoteError("关联笔记或正文已变化，请移除选段或重新选择。", 409, "stale_quote")
    if (
        not snapshot
        or not isinstance(value, dict)
        or value.get("session") != session
        or value.get("noteId") != snapshot["association"][0]
        or value.get("revision") != snapshot["revision"]
    ):
        raise stale
    text = check_text(value.get("text"), NOTES_MAX_DOCUMENT_BYTES)
    body = "\n".join(_lines(json.loads(snapshot["body"])))
    if not text.strip() or (text not in body and text not in snapshot["title"]):
        raise stale
    return {
        "noteId": value["noteId"],
        "revision": snapshot["revision"],
        "session": session,
        "title": snapshot["title"] or "未命名笔记",
        "text": text,
    }


def save(session):
    status = _save(session)
    LOGGER.info("note_suggestions %s", status)
    return status


def _save(session):
    log = session.request.log
    snapshot = session.request.note_snapshot
    skipped = getattr(session.request, "suggestion_skip", None)
    if skipped:
        return skipped
    if not snapshot or not session.user_event_id:
        return "missing_context"
    if session.pending_suggestions is None:
        return "not_called"
    if not session.pending_suggestions:
        return getattr(session, "suggestion_error", "rejected_payload")
    outcomes = []
    try:
        with notes_store._connect(notes_store._path(log.root, log.owner), write=True) as db:
            if (
                note_memory._identity(note_memory._binding(db, log.session_id))
                != snapshot["association"]
            ):
                return "association_changed"
            note_id = snapshot["association"][0]
            row = note_memory._note(db, note_id)
            if row["revision"] != snapshot["revision"]:
                return "revision_changed"
            lines = list(_lines(json.loads(row["body"])))
            existing = validation.normalize(row["plain"])
            sources = validation.sources_for(session)
            for candidate in session.pending_suggestions:
                item, rejection = validation.validate(
                    db, session, note_id, lines, existing, sources, candidate
                )
                if rejection:
                    outcomes.append(rejection)
                    continue
                key = note_memory._id(note_id, validation.normalize(item["content"]))
                cursor = db.execute(
                    "INSERT OR IGNORE INTO note_suggestions(note_id,id,payload) VALUES (?,?,?)",
                    (note_id, key, compact(item)),
                )
                outcomes.append("saved" if cursor.rowcount else "duplicate")
        return ",".join(outcomes)
    except (NoteError, ValueError, OSError, sqlite3.Error, eventlog.LogError):
        LOGGER.exception("Cannot save optional note suggestions")
        return "save_failed"


def visible(db, root, owner, row):
    rows = db.execute(
        "SELECT id,payload FROM note_suggestions WHERE note_id=? AND ignored=0 ORDER BY rowid DESC",
        (row["id"],),
    ).fetchall()
    if not rows:
        return []
    lines = list(_lines(json.loads(row["body"])))
    existing = validation.normalize(row["plain"])
    references = {ref["sessionId"]: ref["number"] for ref in notes_store._references(db, row["id"])}
    messages, output = {}, []
    for record in rows:
        item = json.loads(record["payload"])
        location = validation.location_for(item, lines, existing)
        if not location:
            continue
        session = item["session"]
        try:
            if session not in messages:
                messages[session] = note_memory._session_events(root, owner, session)
            if item["event"] not in messages[session] or item["turn"] not in messages[session]:
                continue
            labels, facts = note_memory.experiment_evidence(
                db, root, owner, row["id"], item["experiments"], references
            )
            if item["experiments"] and (
                not labels or not validation.supported(item["content"], labels, facts)
            ):
                continue
        except (NoteError, ValueError, OSError, eventlog.LogError):
            continue
        if not labels:
            labels = [f"会话 [{references[session]}]" if session in references else "会话内容"]
        output.append(
            {
                "id": record["id"],
                "kind": item["kind"],
                "original": item["original"],
                "location": location,
                "content": item["content"],
                "sources": labels,
                "auto": bool(item.get("auto")),
            }
        )
    return output


def _text(node):
    if node.get("type") == "text":
        return node.get("text") or ""
    return "".join(_text(child) for child in node.get("content") or [])


def _locate(blocks, anchor, original):
    matches = [
        index
        for index, block in enumerate(blocks)
        if isinstance(block, dict) and anchor in _text(block) and original in _text(block)
    ]
    return matches[0] if len(matches) == 1 else None


def _replace(node, original, content):
    texts = []

    def collect(value):
        if value.get("type") == "text":
            texts.append(value)
            return
        for child in value.get("content") or []:
            collect(child)

    collect(node)
    full = "".join(item.get("text") or "" for item in texts)
    start = full.find(original)
    if start < 0 or full.rfind(original) != start:
        return None
    end = start + len(original)
    position = 0
    for value in texts:
        text = value.get("text") or ""
        if start >= position and end <= position + len(text):
            left, right = text[: start - position], text[end - position :]
            value["text"] = (
                left.rstrip() + content + right.lstrip() if not content else left + content + right
            )
            return node
        position += len(text)
    return None


def _prune(node):
    content = node.get("content")
    if not isinstance(content, list):
        return node
    kept = [
        child
        for child in content
        if child.get("type") != "text" or (child.get("text") or "").strip()
    ]
    if not kept:
        return None
    node["content"] = kept
    return node


def _write_blocks(blocks, item):
    anchor, original, content = item["anchor"], item["original"], item["content"]
    if original:
        index = _locate(blocks, anchor, original)
        if index is None:
            return None
        node = copy.deepcopy(blocks[index])
        if _replace(node, original, content) is None:
            return None
        node = _prune(node)
        updated = list(blocks)
        if node is None:
            updated.pop(index)
        else:
            updated[index] = node
        return updated
    if not anchor:
        if any(_text(block).strip() for block in blocks):
            return None
        return [{"type": "paragraph", "content": [{"type": "text", "text": content}]}]
    index = _locate(blocks, anchor, "")
    if index is None:
        return None
    paragraph = {"type": "paragraph", "content": [{"type": "text", "text": content}]}
    return [*blocks[: index + 1], paragraph, *blocks[index + 1 :]]


def apply(root, owner, note_id, key):
    key = check_text(key, 64)
    path = notes_store._path(root, owner)
    with notes_store._connect(path) as db:
        row = note_memory._note(db, note_id)
        record = db.execute(
            "SELECT payload,ignored FROM note_suggestions WHERE note_id=? AND id=?",
            (row["id"], key),
        ).fetchone()
        if record is None or record["ignored"]:
            raise NoteError("这条建议已失效。", 404, "suggestion_missing")
        item = json.loads(record["payload"])
        blocks = json.loads(row["body"]).get("content") or []
        lines = list(_lines(json.loads(row["body"])))
        if not validation.location_for(item, lines, validation.normalize(row["plain"])):
            raise NoteError("笔记内容已变化，这条建议已失效。", 409, "suggestion_stale")
        updated = _write_blocks(blocks, item)
        if updated is None:
            raise NoteError("建议定位到的段落已变化，请复制后手动写入。", 409, "suggestion_stale")
        value = {
            "title": row["title"],
            "body": {"type": "doc", "content": updated},
            "tags": json.loads(row["tags"]),
            "pinned": bool(row["pinned"]),
            "references": notes_store._references(db, row["id"]),
            "revision": row["revision"],
        }
    saved = notes_store.save_note(root, owner, row["id"], value)
    with notes_store._connect(path, write=True) as db:
        db.execute("DELETE FROM note_suggestions WHERE note_id=? AND id=?", (row["id"], key))
        current = notes_store._get(db, row["id"])
        pending = len(visible(db, root, owner, current)) if current is not None else 0
    return saved, pending


def count(root, owner, session):
    path = notes_store._path(root, owner)
    if not path.is_file():
        return {"noteId": None, "count": 0}
    with notes_store._connect(path) as db:
        binding = note_memory._binding(db, session)
        if not binding:
            return {"noteId": None, "count": 0}
        row = note_memory._note(db, binding["note_id"])
        return {"noteId": row["id"], "count": len(visible(db, root, owner, row))}


def ignore(root, owner, note_id, key):
    with notes_store._connect(notes_store._path(root, owner), write=True) as db:
        note_memory._note(db, note_id)
        if not db.execute(
            "UPDATE note_suggestions SET ignored=1 WHERE note_id=? AND id=?",
            (note_id, check_text(key, 32)),
        ).rowcount:
            raise NoteError("建议已失效。", 404)
