from agent import eventlog
from agent.chat import runtime
from agent.experiments import experiment_store
from agent.study import study_store
from engine import account_datasets


def listing(root, owner):
    from agent.study import study_binding

    sessions = eventlog.Store(root, owner).list()
    bindings = study_binding.all_bindings(root, owner)
    with_cards = study_store.workspace(root, owner).get("cards", []) if bindings else []
    ids = {card["card_id"] for card in with_cards}
    for session in sessions:
        if session["id"] in bindings:
            session["binding"] = {
                **bindings[session["id"]],
                "card_missing": bindings[session["id"]]["card_id"] not in ids,
            }
    return {"sessions": sessions}


def get(root, owner, session_id):
    record = eventlog.Store(root, owner).get(session_id)
    record["message_actions"] = {"revision": True, "fork": True}
    record["experiment_sidebar"] = experiment_store.public(
        experiment_store.load(root, owner, session_id, record["events"])
    )
    record["selected_dataset"] = account_datasets.selection(root, owner, session_id)
    record["run"] = runtime.RUNTIME.conversation_status(root, owner, session_id)
    return record


def cleanup_empty(root, owner, session_id):
    from agent import eventlog
    from agent.chat import chat_attachments, runtime
    from agent.experiments import experiment_store
    from agent.notes import note_memory
    from agent.study import study_binding
    from engine import account_datasets

    log = eventlog.Store(root, owner).log(session_id)
    if not log.exists():
        return False
    with runtime.RUNTIME.lock:
        if runtime.RUNTIME.conversation_running_locked(root, owner, session_id):
            return False
        with log.lock:
            events = log.events()
            if any(
                event.get("kind")
                in {"user/message", "assistant/message", "tool/call", "tool/result"}
                for event in events
            ):
                return False
            summary = log.summary()
            if summary.get("title_source") == "manual":
                return False
            if note_memory.session_has_links(root, owner, session_id):
                return False
            if chat_attachments.has_session(root, owner, session_id):
                return False
            if study_binding.public(root, owner, session_id):
                return False
            if account_datasets.selection(root, owner, session_id):
                return False
            state = experiment_store.load(root, owner, session_id)
            if any(not item.get("deleted") for item in state.get("experiments", [])):
                return False
            log._delete_locked()
            return True
