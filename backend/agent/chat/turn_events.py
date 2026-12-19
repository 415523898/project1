import time

from agent import eventlog
from agent.notes import note_suggestions


class Cancelled(Exception):
    pass


def check_cancelled(session):
    if session.cancelled.is_set():
        raise Cancelled()


def mask(text, key):
    return text.replace(key, "[已隐藏]") if key else text


def begin(session, emit, commit):
    request = session.request
    session.note_association = request.note_snapshot.get("association")
    commit(session, "turn/start")
    user = commit(
        session,
        "user/message",
        {
            "text": request.question,
            "context": request.context,
            "images": request.legacy_images,
            "attachments": request.attachments,
            **({"note_quote": request.note_quote} if request.note_quote else {}),
            **({"note_memory": request.note_context} if request.note_context else {}),
            **(
                {
                    "supersedes": request.revision["event_id"],
                    "revision_action": request.revision["action"],
                }
                if request.revision
                else {}
            ),
        },
    )
    session.user_event_id = eventlog.turn_id(user) if user else None
    if session.user_event_id:
        emit(
            {
                "type": "user_message",
                "event_id": session.user_event_id,
                "note_memory": request.note_context,
            }
        )


def finish(session, emit, commit):
    elapsed = round((time.perf_counter() - session.started) * 1000)
    commit(session, "step/end", {"step": session.steps})
    commit(
        session,
        "turn/end",
        {
            "steps": session.steps,
            "tool_calls": len(session.calls),
            "model": session.model,
            "elapsed_ms": elapsed,
        },
    )
    session.finished = True
    from agent.notes import note_memory
    from agent.study import learning_exploration

    if isinstance(session.request.log, eventlog.SessionLog):
        if session.request.allow_note_suggestions:
            note_suggestions.save(session)
        note_memory.after_turn(
            session.request.log,
            session.user_event_id,
            session.request.question,
            session.note_association,
        )
    try:
        if session.pending_direction and isinstance(session.request.log, eventlog.SessionLog):
            learning_exploration.record_main_direction(
                session.request.log, session.user_event_id, session.pending_direction
            )
        learning_exploration.after_turn(
            session.request.log,
            (session.request.target, session.request.key, session.request.model),
        )
    except (ValueError, OSError):
        pass
    emit(
        {
            "type": "done",
            "model": session.model,
            "usage": session.usage,
            "elapsed_ms": elapsed,
            "steps": session.steps,
            "tool_calls": len(session.calls),
        }
    )


def interrupt(session, note, commit):
    record_message(session, "working", commit)
    commit(session, "step/end", {"step": session.steps})
    commit(
        session,
        "turn/end",
        {
            "steps": session.steps,
            "tool_calls": len(session.calls),
            "model": session.model,
            "interrupted": mask(str(note), session.request.key)[:300],
            "elapsed_ms": round((time.perf_counter() - session.started) * 1000),
        },
    )
    session.finished = True


def record_message(session, phase, commit, emit=None):
    if session.message_saved:
        return
    session.message_saved = True
    if session.message_text:
        commit(
            session,
            "assistant/message",
            {"text": session.message_text, "phase": phase, "step": session.steps},
        )
        if emit:
            emit({"type": "message_end", "phase": phase, "step": session.steps})
