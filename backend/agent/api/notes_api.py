import json
import logging
import queue
import threading
from urllib.parse import quote, unquote

from flask import Blueprint, Response, jsonify, request, stream_with_context

from agent import session_cookie
from agent.api.auth_api import current, require, token_of
from agent.chat import titles
from agent.notes import (
    note_autowrite,
    note_memory,
    note_organize,
    note_pdf,
    note_revision,
    note_suggestions,
    notes_store,
)
from agent.notes.note_document import NoteError, boolean, check_text, integer
from agent.providers import provider
from config import (
    AGENT_STREAM_HEARTBEAT_SECONDS,
    NOTE_ORGANIZE_INPUT_CHARS,
    NOTES_MAX_DOCUMENT_BYTES,
    NOTES_MAX_IMAGE_BYTES,
    USER_ROOT,
)

notes_api = Blueprint("notes_api", __name__)
LOGGER = logging.getLogger(__name__)


def _sse(event):
    return "data: " + json.dumps(event, ensure_ascii=False) + "\n\n"


@notes_api.before_request
def guard():
    denied = require()
    if denied is not None or request.method == "OPTIONS":
        return denied
    owner = request.headers.get("X-Notes-Owner")
    if owner is not None and unquote(owner) != current():
        raise NoteError("登录账号已变化，草稿仍保存在原账号下。", 409, "account_changed")


@notes_api.after_request
def private(response):
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@notes_api.errorhandler(NoteError)
def note_error(error):
    return jsonify(error=str(error), code=error.code, revision=error.revision), error.status


@notes_api.errorhandler(note_pdf.PdfError)
def pdf_error(error):
    return jsonify(error=str(error), code="pdf_unavailable"), error.status


@notes_api.get("")
def list_notes():
    query = check_text(request.args.get("q", "").strip(), 120)
    return jsonify(
        notes_store.list_notes(USER_ROOT, current(), query, request.args.get("trash") == "1")
    )


@notes_api.get("/<note_id>")
def get_note(note_id):
    return jsonify(notes_store.get_note(USER_ROOT, current(), note_id))


@notes_api.post("/<note_id>/organize")
def organize_note(note_id):
    request.max_content_length = NOTES_MAX_DOCUMENT_BYTES + 65536
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise NoteError("整理笔记请求格式无效。")
    identifier = check_text(note_id, 64)
    title = check_text(body.get("title", ""), 200)
    markdown = check_text(body.get("markdown", ""), NOTE_ORGANIZE_INPUT_CHARS)
    if not markdown.strip():
        raise NoteError("笔记正文为空，无法整理。")
    try:
        settings = titles.settings(body.get("provider"))
    except ValueError as error:
        raise NoteError(str(error)) from error

    def generate():
        events = queue.Queue()

        def emit(event):
            events.put(event)

        def worker():
            try:
                model = note_organize.stream(title, markdown, settings, emit)
                events.put({"type": "done", "model": model})
            except NoteError as error:
                events.put({"type": "error", "message": str(error)})
            except provider.ProviderError as error:
                message = str(error)
                if settings[1]:
                    message = message.replace(settings[1], "[已隐藏]")
                events.put({"type": "error", "message": message})
            except Exception:
                LOGGER.exception("note organize failed note=%s", identifier)
                events.put({"type": "error", "message": "整理中断，请稍后重试。"})
            finally:
                events.put(None)

        thread = threading.Thread(target=worker, name="forest-note-organize", daemon=True)
        thread.start()
        yield _sse({"type": "start"})
        while True:
            try:
                event = events.get(timeout=AGENT_STREAM_HEARTBEAT_SECONDS)
            except queue.Empty:
                yield ": keep-alive\n\n"
                continue
            if event is None:
                break
            yield _sse(event)
            if event.get("type") in {"done", "error"}:
                break

    return Response(
        stream_with_context(generate()),
        mimetype="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


@notes_api.get("/<note_id>/pdf")
def note_pdf_download(note_id):
    owner = current()
    note = notes_store.get_note(USER_ROOT, owner, note_id)
    expected = request.args.get("revision", str(note["revision"]))
    if expected != str(note["revision"]):
        raise NoteError("笔记版本已变化，请刷新后重新导出。", 409, "note_conflict")
    data = note_pdf.render(note_id, {session_cookie.name(): token_of()})
    if notes_store.get_note(USER_ROOT, owner, note_id)["revision"] != note["revision"]:
        raise NoteError("导出期间笔记已变化，请核对内容后重新导出。", 409, "note_conflict")
    name = quote((note.get("title") or "笔记") + ".pdf", safe="")
    return Response(
        data,
        mimetype="application/pdf",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{name}"},
    )


@notes_api.get("/<note_id>/history")
@notes_api.get("/<note_id>/history/<int:revision>")
def note_history(note_id, revision=None):
    return jsonify(notes_store.history(USER_ROOT, current(), note_id, revision))


def memory_body():
    request.max_content_length = 32768
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise NoteError("笔记请求格式无效。")
    return body


@notes_api.get("/memory/session/<session>")
def session_memory(session):
    state = note_memory.inspect_session(
        USER_ROOT, current(), session, load_suggestions=note_suggestions.visible
    )
    return jsonify(state)


@notes_api.put("/memory/session/<session>")
def bind_memory(session):
    note_memory.bind(USER_ROOT, current(), session, memory_body())
    return session_memory(session)


@notes_api.post("/memory/session/<session>/experiment")
def record_memory(session):
    body = memory_body()
    experiment = check_text(body.get("experiment"), 64)
    version = integer(body.get("version"), 1, 2**31 - 1)
    note_memory.propose_experiment(USER_ROOT, current(), session, experiment, version)
    return session_memory(session)


@notes_api.get("/<note_id>/memory")
def get_memory(note_id):
    return jsonify(note_memory.inspect_note(USER_ROOT, current(), note_id))


@notes_api.post("/<note_id>/suggestions/ignore")
def ignore_suggestion(note_id):
    note_suggestions.ignore(USER_ROOT, current(), note_id, memory_body().get("suggestion"))
    return jsonify(ok=True)


@notes_api.post("/suggestions/auto")
def auto_suggestions():
    body = memory_body()
    session = note_memory._session(USER_ROOT, current(), body.get("session"))
    try:
        settings = titles.settings(body.get("provider"))
    except ValueError as error:
        LOGGER.warning("note_autowrite settings rejected: %s", error)
        raise NoteError(str(error)) from error
    result = note_autowrite.generate(USER_ROOT, current(), session, settings)
    LOGGER.info(
        "note_autowrite request session=%s reason=%s created=%s pending=%s",
        session,
        result["reason"],
        result["created"],
        result["pending"],
    )
    return jsonify(result)


@notes_api.get("/memory/session/<session>/suggestions")
def suggestion_count(session):
    note_memory._session(USER_ROOT, current(), session)
    return jsonify(note_suggestions.count(USER_ROOT, current(), session))


@notes_api.post("/<note_id>/suggestions/apply")
def apply_suggestion(note_id):
    note, pending = note_suggestions.apply(
        USER_ROOT, current(), note_id, memory_body().get("suggestion")
    )
    return jsonify(note=note, pending=pending)


@notes_api.post("/<note_id>/memory/decision")
def decide_memory(note_id):
    body = memory_body()
    note_memory.transition(
        USER_ROOT,
        current(),
        note_id,
        check_text(body.get("id"), 32),
        check_text(body.get("action"), 10),
    )
    return get_memory(note_id)


@notes_api.post("/<note_id>/memory/revision")
def suggest_revision(note_id):
    body = memory_body()
    session = body.get("session")
    try:
        settings = titles.settings(body.get("provider"))
        return jsonify(
            note_revision.suggest(USER_ROOT, current(), note_id, session, body, settings)
        )
    except provider.ProviderError as error:
        return jsonify(error="模型请求失败，请检查接口设置或稍后重试。"), error.status
    except ValueError as error:
        raise NoteError(str(error)) from error


@notes_api.post("/<note_id>/memory/revision/check")
def check_revision(note_id):
    body = memory_body()
    note_revision.check(USER_ROOT, current(), note_id, body.get("session"), body)
    return jsonify(ok=True)


@notes_api.put("/<note_id>")
def save_note(note_id):
    request.max_content_length = NOTES_MAX_DOCUMENT_BYTES + 16384
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise NoteError("笔记请求格式无效。")
    detach_session = body.pop("detachSession", None)
    if detach_session is not None:
        detach_session = check_text(detach_session, 64)
        note_memory._session(USER_ROOT, current(), detach_session)
    return jsonify(
        notes_store.save_note(
            USER_ROOT,
            current(),
            note_id,
            body,
            detach_session=detach_session or None,
        )
    )


@notes_api.post("/<note_id>/trash")
def move_note(note_id):
    request.max_content_length = 4096
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise NoteError("笔记请求格式无效。")
    revision = integer(body.get("revision"), 1, 2**53 - 1)
    deleted = boolean(body.get("deleted"))
    return jsonify(notes_store.move_note(USER_ROOT, current(), note_id, revision, deleted))


@notes_api.post("/trash/purge")
def purge_trash():
    request.max_content_length = NOTES_MAX_DOCUMENT_BYTES
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise NoteError("回收站请求格式无效。")
    count = notes_store.purge_trash(
        USER_ROOT, current(), body.get("targets"), boolean(body.get("all"))
    )
    return jsonify(deleted=count)


@notes_api.put("/<note_id>/images/<image_id>")
def add_image(note_id, image_id):
    request.max_content_length = NOTES_MAX_IMAGE_BYTES
    data = request.stream.read(NOTES_MAX_IMAGE_BYTES + 1)
    if len(data) > NOTES_MAX_IMAGE_BYTES:
        raise NoteError("图片超过上传上限。", 413)
    return jsonify(id=notes_store.add_image(USER_ROOT, current(), note_id, image_id, data))


@notes_api.get("/<note_id>/images/<image_id>")
def get_image(note_id, image_id):
    mime, data = notes_store.get_image(USER_ROOT, current(), note_id, image_id)
    return Response(data, mimetype=mime)
