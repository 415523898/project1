import io
import json
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

from PIL import Image, UnidentifiedImageError

from agent import eventlog, session_access
from agent.auth import USERNAME
from agent.notes.note_document import NoteError, compact, identifier, integer, payload
from config import NOTES_DATABASE_TIMEOUT_SECONDS, NOTES_HISTORY_LIMIT, NOTES_MAX_IMAGE_PIXELS

DDL = """
CREATE TABLE IF NOT EXISTS notes (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    plain TEXT NOT NULL,
    tags TEXT NOT NULL,
    pinned INTEGER NOT NULL,
    deleted INTEGER NOT NULL DEFAULT 0,
    thumbnail TEXT,
    revision INTEGER NOT NULL,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS notes_order ON notes(deleted, pinned DESC, updated_at DESC, id);
CREATE TABLE IF NOT EXISTS note_history (
    note_id TEXT NOT NULL REFERENCES notes(id),
    revision INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    refs TEXT NOT NULL,
    PRIMARY KEY (note_id, revision)
);
CREATE TABLE IF NOT EXISTS note_images (
    note_id TEXT NOT NULL REFERENCES notes(id),
    id TEXT NOT NULL,
    mime TEXT NOT NULL,
    data BLOB NOT NULL,
    PRIMARY KEY (note_id, id)
);
CREATE TABLE IF NOT EXISTS note_references (
    note_id TEXT PRIMARY KEY REFERENCES notes(id),
    items TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS note_memory_sessions (
    session_id TEXT PRIMARY KEY,
    note_id TEXT NOT NULL REFERENCES notes(id),
    enabled INTEGER NOT NULL DEFAULT 0,
    linked_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS note_memory_detached (
    session_id TEXT PRIMARY KEY
);
CREATE TABLE IF NOT EXISTS note_memory_settings (
    note_id TEXT PRIMARY KEY REFERENCES notes(id),
    auto_facts INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS note_memory_entries (
    note_id TEXT NOT NULL REFERENCES notes(id),
    id TEXT NOT NULL,
    source TEXT NOT NULL,
    kind TEXT NOT NULL,
    text TEXT NOT NULL,
    status TEXT NOT NULL,
    PRIMARY KEY (note_id, id)
);
CREATE TABLE IF NOT EXISTS note_suggestions (
    note_id TEXT NOT NULL REFERENCES notes(id),
    id TEXT NOT NULL,
    payload TEXT NOT NULL,
    ignored INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (note_id, id)
);
CREATE TABLE IF NOT EXISTS note_autowrite (
    note_id TEXT NOT NULL REFERENCES notes(id),
    session_id TEXT NOT NULL,
    turn TEXT NOT NULL,
    turn_index INTEGER NOT NULL,
    attempted_at INTEGER NOT NULL,
    outcome TEXT NOT NULL,
    PRIMARY KEY (note_id, session_id)
);
CREATE TABLE IF NOT EXISTS note_revision_sources (
    note_id TEXT NOT NULL REFERENCES notes(id),
    paragraph_hash TEXT NOT NULL,
    evidence TEXT NOT NULL,
    PRIMARY KEY (note_id, paragraph_hash)
);
"""
IMAGE_FORMATS = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp", "GIF": "image/gif"}


def _path(root, owner):
    if not isinstance(owner, str) or not USERNAME.fullmatch(owner):
        raise NoteError("账号无效。", 403)
    base = Path(root).resolve() / owner
    path = (base / "notes" / "notes.sqlite3").resolve()
    if not path.is_relative_to(base):
        raise NoteError("笔记存储位置无效。", 403)
    return path


@contextmanager
def _connect(path, write=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(
        path.as_uri() + "?mode=rwc", uri=True, timeout=NOTES_DATABASE_TIMEOUT_SECONDS
    )
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA foreign_keys=ON")
        db.executescript(DDL)
        with db:
            if write:
                db.execute("BEGIN IMMEDIATE")
            yield db
    except sqlite3.OperationalError as error:
        if "locked" in str(error) or "busy" in str(error):
            raise NoteError("笔记保存繁忙，请稍后重试。", 503, "store_busy") from error
        raise
    finally:
        db.close()


def _get(db, note_id):
    return db.execute("SELECT * FROM notes WHERE id=?", (note_id,)).fetchone()


def _references(db, note_id):
    record = db.execute("SELECT items FROM note_references WHERE note_id=?", (note_id,)).fetchone()
    return json.loads(record["items"]) if record is not None else []


def _full(db, row):
    return {
        **_public(row),
        "body": json.loads(row["body"]),
        "references": _references(db, row["id"]),
    }


def _public(row):
    value = {
        "id": row["id"],
        "title": row["title"],
        "preview": row["plain"][:180],
        "tags": json.loads(row["tags"]),
        "pinned": bool(row["pinned"]),
        "deleted": bool(row["deleted"]),
        "thumbnail": row["thumbnail"],
        "revision": row["revision"],
        "updatedAt": row["updated_at"],
    }
    return value


def _not_found():
    return NoteError("找不到这篇笔记。", 404, "note_missing")


def _conflict(row):
    return NoteError(
        "这篇笔记已有更新。当前草稿已保留。",
        409,
        "note_conflict",
        revision=row["revision"],
    )


def list_notes(root, owner, query, deleted):
    path = _path(root, owner)
    if not path.is_file():
        return []
    with _connect(path) as db:
        rows = db.execute(
            """SELECT * FROM notes WHERE deleted=?
            AND instr(lower(title || ' ' || plain || ' ' || tags), lower(?)) > 0
            ORDER BY pinned DESC, updated_at DESC, id""",
            (deleted, query),
        )
        return [_public(row) for row in rows]


def get_note(root, owner, note_id):
    note_id = identifier(note_id)
    path = _path(root, owner)
    if not path.is_file():
        raise _not_found()
    with _connect(path) as db:
        row = _get(db, note_id)
        if row is None:
            raise _not_found()
        return _full(db, row)


def _resolve_references(root, owner, existing, proposed, citations):
    if proposed is None:
        result = existing
    else:
        known = {item["sessionId"]: item for item in existing}
        result = []
        for reference in proposed:
            session_id = reference["sessionId"]
            prior = known.get(session_id)
            if prior:
                if reference["number"] != prior["number"]:
                    raise NoteError("不能更改已关联会话的引用序号。")
                result.append(prior)
                continue
            try:
                session_access.check_session(root, owner, session_id)
                title = eventlog.SessionLog(root, owner, session_id).summary().get("title")
            except (ValueError, eventlog.LogError) as error:
                raise NoteError("会话不存在或无法关联。", 404, "reference_missing") from error
            result.append({**reference, "title": str(title or "未命名会话")[:120]})
    if not {(item["sessionId"], item["number"]) for item in result}.issuperset(citations):
        raise NoteError("正文里有尚未关联的会话引用。")
    return result


def history(root, owner, note_id, revision=None):
    path = _path(root, owner)
    if not path.is_file():
        raise _not_found()
    with _connect(path) as db:
        if not _get(db, identifier(note_id)):
            raise _not_found()
        if revision is None:
            return [
                dict(row)
                for row in db.execute(
                    """SELECT revision, updated_at AS updatedAt, title FROM note_history
                WHERE note_id=? ORDER BY revision DESC""",
                    (note_id,),
                )
            ]
        row = db.execute(
            "SELECT body,refs,title FROM note_history WHERE note_id=? AND revision=?",
            (note_id, integer(revision, 1, 2**53 - 1)),
        ).fetchone()
        if not row:
            raise NoteError("找不到该历史版本，请刷新版本列表。", 404)
        return {
            "body": json.loads(row["body"]),
            "references": json.loads(row["refs"]),
            "title": row["title"],
        }


def _archive(db, row, references):
    db.execute(
        "INSERT INTO note_history(note_id,revision,updated_at,title,body,refs) VALUES (?,?,?,?,?,?)",
        (
            row["id"],
            row["revision"],
            row["updated_at"],
            row["title"],
            row["body"],
            compact(references),
        ),
    )
    db.execute(
        """DELETE FROM note_history WHERE note_id=? AND revision NOT IN
        (SELECT revision FROM note_history WHERE note_id=? ORDER BY revision DESC LIMIT ?)""",
        (row["id"], row["id"], NOTES_HISTORY_LIMIT),
    )


def save_note(root, owner, note_id, value, detach_session=None):
    note_id = identifier(note_id)
    revision, fields, images, citations, proposed = payload(value)
    now = time.time_ns() // 1_000_000
    cover = images[0] if images else None
    with _connect(_path(root, owner), write=True) as db:
        row = _get(db, note_id)
        existing = _references(db, note_id) if row is not None else []
        if row is None:
            if revision != 0:
                raise _not_found()
            if images:
                raise NoteError("请先上传笔记里的图片。")
            references = _resolve_references(root, owner, existing, proposed, citations)
            db.execute(
                """INSERT INTO notes
                (id,title,body,plain,tags,pinned,thumbnail,revision,created_at,updated_at)
                VALUES (?,?,?,?,?,?,?,1,?,?)""",
                (note_id, *fields, cover, now, now),
            )
        else:
            if row["deleted"]:
                raise NoteError(
                    "这篇笔记在回收站，恢复后可以继续编辑。",
                    409,
                    "note_trashed",
                    revision=row["revision"],
                )
            current = tuple(row[name] for name in ("title", "body", "plain", "tags", "pinned"))
            if current == fields and (
                proposed is None
                or [(item["sessionId"], item["number"]) for item in existing]
                == [(item["sessionId"], item["number"]) for item in proposed]
            ):
                if detach_session:
                    from agent.notes import note_memory

                    note_memory.detach_if_unbound(db, detach_session)
                return _full(db, row)
            if row["revision"] != revision:
                raise _conflict(row)
            if "selectionEdit" in value:
                from agent.notes import note_revision

                note_revision.validate_save(db, root, owner, row, value["selectionEdit"], fields[1])
            references = _resolve_references(root, owner, existing, proposed, citations)
            if images:
                owned = {
                    asset["id"]
                    for asset in db.execute(
                        "SELECT id FROM note_images WHERE note_id=?", (note_id,)
                    )
                }
                if not owned.issuperset(images):
                    raise NoteError("笔记中包含不属于这篇笔记的图片。")
            if (row["title"], row["body"]) != fields[:2]:
                _archive(db, row, existing)
            db.execute(
                """UPDATE notes SET title=?,body=?,plain=?,tags=?,pinned=?,thumbnail=?,
                revision=revision+1,updated_at=? WHERE id=?""",
                (*fields, cover, now, note_id),
            )
        if references != existing:
            removed = {item["sessionId"] for item in existing} - {
                item["sessionId"] for item in references
            }
            db.executemany(
                "DELETE FROM note_memory_sessions WHERE note_id=? AND session_id=?",
                [(note_id, session) for session in removed],
            )
            db.execute(
                """INSERT INTO note_references (note_id, items) VALUES (?,?)
                ON CONFLICT(note_id) DO UPDATE SET items=excluded.items""",
                (note_id, compact(references)),
            )
        if detach_session:
            from agent.notes import note_memory

            note_memory.detach_if_unbound(db, detach_session)
        return _full(db, _get(db, note_id))


def move_note(root, owner, note_id, revision, deleted):
    note_id = identifier(note_id)
    path = _path(root, owner)
    if not path.is_file():
        raise _not_found()
    with _connect(path, write=True) as db:
        row = _get(db, note_id)
        if row is None:
            raise _not_found()
        if bool(row["deleted"]) != deleted:
            if row["revision"] != revision:
                raise _conflict(row)
            if deleted:
                from agent.notes import note_memory

                sessions = {ref["sessionId"] for ref in _references(db, note_id)}
                sessions.update(
                    item[0]
                    for item in db.execute(
                        "SELECT session_id FROM note_memory_sessions WHERE note_id=?", (note_id,)
                    )
                )
                for session in sessions:
                    binding = note_memory._binding(db, session)
                    if not binding or binding["note_id"] == note_id:
                        db.execute(
                            "INSERT OR IGNORE INTO note_memory_detached VALUES (?)", (session,)
                        )
            db.execute(
                "UPDATE notes SET deleted=?, revision=revision+1, updated_at=? WHERE id=?",
                (deleted, time.time_ns() // 1_000_000, note_id),
            )
            if deleted:
                db.execute("DELETE FROM note_memory_sessions WHERE note_id=?", (note_id,))
        return _full(db, _get(db, note_id))


def purge_trash(root, owner, targets, clear_all):
    path = _path(root, owner)
    if not path.is_file():
        raise _not_found()
    if not isinstance(targets, list) or not targets or (not clear_all and len(targets) != 1):
        raise NoteError("请选择要删除的回收站笔记。")
    expected = {}
    for item in targets:
        if not isinstance(item, dict):
            raise NoteError("笔记信息无效。")
        note_id = identifier(item.get("id"))
        expected[note_id] = integer(item.get("revision"), 1, 2**53 - 1)
    with _connect(path, write=True) as db:
        deleted = dict(db.execute("SELECT id, revision FROM notes WHERE deleted=1"))
        if (clear_all and expected != deleted) or any(
            deleted.get(key) != revision for key, revision in expected.items()
        ):
            raise NoteError("回收站内容已变化，请刷新后重新确认。", 409, "trash_changed")
        ids = [(key,) for key in expected]
        for table in (
            "note_history",
            "note_images",
            "note_references",
            "note_memory_sessions",
            "note_memory_settings",
            "note_memory_entries",
            "note_revision_sources",
            "note_suggestions",
            "note_autowrite",
        ):
            db.executemany(f"DELETE FROM {table} WHERE note_id=?", ids)
        db.executemany("DELETE FROM notes WHERE id=? AND deleted=1", ids)
    return len(ids)


def _image_type(data):
    try:
        with Image.open(io.BytesIO(data)) as image:
            mime = IMAGE_FORMATS.get(image.format)
            if not mime:
                raise NoteError("请选择 PNG、JPEG、WebP 或 GIF 图片。")
            if image.width * image.height > NOTES_MAX_IMAGE_PIXELS:
                raise NoteError("图片像素过多，请缩小后再上传。", 413)
            image.verify()
            return mime
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, SyntaxError) as error:
        raise NoteError("无法读取这张图片。") from error


def add_image(root, owner, note_id, image_id, data):
    note_id, image_id = identifier(note_id), identifier(image_id)
    path = _path(root, owner)
    if not path.is_file():
        raise _not_found()
    mime = _image_type(data)
    with _connect(path, write=True) as db:
        row = _get(db, note_id)
        if row is None or row["deleted"]:
            raise _not_found()
        old = db.execute(
            "SELECT data FROM note_images WHERE note_id=? AND id=?", (note_id, image_id)
        ).fetchone()
        if old is None:
            db.execute(
                "INSERT INTO note_images(note_id,id,mime,data) VALUES (?,?,?,?)",
                (note_id, image_id, mime, data),
            )
        elif old["data"] != data:
            raise NoteError("该图片编号已存在，请重新选择图片。", 409)
    return image_id


def get_image(root, owner, note_id, image_id):
    note_id, image_id = identifier(note_id), identifier(image_id)
    path = _path(root, owner)
    if not path.is_file():
        raise _not_found()
    with _connect(path) as db:
        row = db.execute(
            "SELECT mime,data FROM note_images WHERE note_id=? AND id=?", (note_id, image_id)
        ).fetchone()
        if row is None:
            raise NoteError("找不到这张笔记图片。", 404)
        return row["mime"], row["data"]
