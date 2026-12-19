import json
import logging
import re
import sqlite3
import time

from prompts.notes import AUTOWRITE as SYSTEM

from agent import eventlog
from agent.experiments import experiment_store
from agent.notes import note_memory, note_suggestions, notes_store, suggestion_tool
from agent.notes import suggestion_validation as validation
from agent.notes.note_document import NoteError, check_text, compact, integer
from agent.providers import provider
from agent.study import study_model
from config import (
    NOTE_AUTOWRITE_MAX_DELETIONS,
    NOTE_AUTOWRITE_MAX_PENDING,
    NOTE_AUTOWRITE_NOTE_CHARS,
    NOTE_AUTOWRITE_OUTPUT_TOKENS,
    NOTE_AUTOWRITE_TURN_GAP,
    NOTE_MEMORY_EXCERPT_CHARS,
    NOTE_SUGGESTION_CHARS,
    NOTE_SUGGESTIONS_PER_TURN,
)

LOGGER = logging.getLogger(__name__)
KINDS = ("补充内容", "补充结果", "修正内容", "删除内容")
ADDITIONS = KINDS[:2]
REMOVAL = KINDS[-1]
LIMIT = 2
ANSWER_CHARS = 2400
NUMBER = re.compile(r"(?<![a-zA-Z0-9])[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?%?")
FACTS = (
    "rmse",
    "mae",
    "mse",
    "r2",
    "r_squared",
    "accuracy",
    "precision",
    "recall",
    "f1",
    "roc_auc",
    "silhouette",
    "evaluation_rows",
)


def _latest_turn(log):
    blocks = eventlog.turn_blocks(eventlog.active_events(log.events()))
    if not blocks:
        return None
    block = blocks[-1]
    answer = ""
    for event in reversed(block["events"]):
        if (
            event.get("kind") == "assistant/message"
            and event.get("phase") == "final"
            and event.get("text")
        ):
            answer = str(event["text"])
            break
    if not answer:
        return None
    refs = []
    for event in block["events"]:
        if event.get("kind") != "tool/result" or event.get("name") not in (
            "run_ml_suite",
            "experiment",
        ):
            continue
        result = event.get("result") or {}
        if not isinstance(result, dict) or result.get("code") == "invalid_tool_arguments":
            continue
        identifier, version = result.get("experiment_id"), result.get("experiment_version")
        if isinstance(identifier, str) and type(version) is int:
            refs.append((identifier, version))
    return {
        "id": eventlog.turn_id(block["user"]),
        "index": len(blocks) - 1,
        "question": str(block["user"].get("text") or ""),
        "answer": answer,
        "experiments": list(dict.fromkeys(refs)),
    }


def _facts(root, owner, session, refs):
    if not refs:
        return {}
    try:
        state = experiment_store.saved_state(root, owner, session)
    except (ValueError, OSError, eventlog.LogError):
        return {}
    saved = {
        (item["id"], version["version"]): version["result"]
        for item in state.get("experiments", [])
        for version in item.get("versions", [])
    }
    facts = {}
    for identifier, version in refs:
        result = saved.get((identifier, version))
        if not result:
            continue
        methods = []
        for method in note_memory._method_facts(result):
            metrics = method.get("metrics") or {}
            methods.append(
                {
                    "label": method.get("label") or method.get("method"),
                    "dataset": method.get("dataset"),
                    "task": method.get("task"),
                    "target": method.get("target"),
                    "rows": method.get("rows"),
                    "evaluation": method.get("evaluation"),
                    "metrics": {key: metrics[key] for key in FACTS if key in metrics} or metrics,
                }
            )
        facts[identifier] = {
            "id": identifier,
            "version": version,
            "number": result.get("experiment_number"),
            "methods": methods,
        }
    return facts


def _session_refs(root, owner, session, turn_refs):
    try:
        state = experiment_store.saved_state(root, owner, session)
    except (ValueError, OSError, eventlog.LogError):
        return list(turn_refs)
    saved = [
        (item["id"], item["versions"][-1]["version"])
        for item in reversed(state.get("experiments", []))
        if item.get("versions")
    ]
    return list(dict.fromkeys([*turn_refs, *saved]))[:6]


def _excerpt(text, limit):
    if len(text) <= limit:
        return text
    half = limit // 2
    return text[:half] + "\n…\n" + text[-half:]


def _sample(row, turn, facts):
    headings = [
        text
        for kind, text in note_memory._paragraphs(json.loads(row["body"]))
        if kind == "heading" and text
    ]
    return {
        "note": {
            "title": row["title"],
            "headings": headings[:20],
            "text": _excerpt(row["plain"] or "", NOTE_AUTOWRITE_NOTE_CHARS),
        },
        "turn": {
            "question": turn["question"][: NOTE_MEMORY_EXCERPT_CHARS * 2],
            "answer": turn["answer"][:ANSWER_CHARS],
            "experiments": list(facts.values()),
        },
    }


def _numbers(text):
    return set(NUMBER.findall(text))


def _parse(reply):
    text = str(reply or "").strip()
    if text.startswith("```"):
        text = text.partition("\n")[2].rsplit("```", 1)[0].strip()
    data = None
    for candidate in (text, text[text.find("{") : text.rfind("}") + 1] if "{" in text else ""):
        if not candidate:
            continue
        try:
            data = json.loads(candidate)
            break
        except (ValueError, TypeError, RecursionError):
            continue
    items = data.get("items") if isinstance(data, dict) else None
    return items[:LIMIT] if isinstance(items, list) else []


def _validate(db, root, owner, session, row, lines, existing, allowed, turn, candidate):
    if not isinstance(candidate, dict) or candidate.get("kind") not in KINDS:
        return None, "kind"
    kind = candidate["kind"]
    removal = kind == REMOVAL
    try:
        anchor = check_text(candidate.get("anchor", ""), NOTE_SUGGESTION_CHARS).strip()
        content = check_text(candidate.get("content", ""), NOTE_SUGGESTION_CHARS).strip()
        basis = check_text(candidate.get("basis", ""), NOTE_SUGGESTION_CHARS).strip()
        original = check_text(candidate.get("original", ""), NOTE_SUGGESTION_CHARS).strip()
    except NoteError:
        return None, "text"
    if removal:
        if content or not original:
            return None, "shape"
    else:
        if not content or suggestion_tool.FUTURE.search(content):
            return None, "future_or_empty"
        if kind in ADDITIONS and original:
            return None, "shape"
        if kind not in ADDITIONS and not original:
            return None, "shape"
    if content and (session in content or re.search(r"exp_[a-f0-9]{8,}", content)):
        return None, "internal_id"
    item = {
        "kind": kind,
        "anchor": anchor,
        "original": original,
        "content": content,
        "basis": basis,
    }
    if not validation.location_for(item, lines, existing):
        return None, "location_or_duplicate"
    if original:
        target = next((line for line in lines if anchor in line and original in line), "")
        if target.count(original) != 1:
            return None, "ambiguous_original"
    refs = candidate.get("experiments") or []
    if not isinstance(refs, list) or len(refs) > NOTE_SUGGESTIONS_PER_TURN:
        return None, "shape"
    pairs = []
    for ref in refs:
        if not isinstance(ref, dict):
            return None, "shape"
        try:
            pair = (check_text(ref.get("id"), 128), integer(ref.get("version"), 1, 2**31 - 1))
        except NoteError:
            return None, "shape"
        if pair not in allowed:
            return None, "unknown_source"
        pairs.append(pair)
    pairs = list(dict.fromkeys(pairs))
    if pairs:
        item["experiments"] = [(session, *pair) for pair in pairs]
        labels, facts = note_memory.experiment_evidence(
            db, root, owner, row["id"], item["experiments"]
        )
        if not facts:
            return None, "unsupported_result"
        if not removal:
            replacements = {}
            if not validation.supported(content, labels, facts, replacements=replacements):
                return None, "unsupported_result"
            for old, exact in replacements.items():
                item["content"] = item["content"].replace(old, exact)
            if not validation.supported(item["content"], labels, facts):
                return None, "evidence_mismatch"
    else:
        item["experiments"] = []
        basis = item["basis"]
        if not basis or (
            basis not in turn["question"]
            and basis not in turn["answer"]
            and validation.normalize(basis) not in validation.normalize(turn["answer"])
        ):
            return None, "unsupported_text"
        if not removal and not _numbers(item["content"]) <= _numbers(basis + turn["answer"]):
            return None, "unsupported_number"
    item.update(session=session, event=turn["id"], turn=turn["id"], auto=True)
    return item, None


def _record(path, note_id, session, turn):
    try:
        with notes_store._connect(path, write=True) as db:
            db.execute(
                """INSERT INTO note_autowrite(note_id,session_id,turn,turn_index,attempted_at,outcome)
                   VALUES (?,?,?,?,?,'started')
                   ON CONFLICT(note_id,session_id) DO UPDATE SET
                     turn=excluded.turn, turn_index=excluded.turn_index,
                     attempted_at=excluded.attempted_at, outcome=excluded.outcome""",
                (note_id, session, turn["id"], turn["index"], int(time.time())),
            )
    except (NoteError, ValueError, OSError, sqlite3.Error):
        LOGGER.warning("note_autowrite cannot record attempt note=%s", note_id)


def generate(root, owner, session, settings):
    path = notes_store._path(root, owner)
    if not path.is_file():
        return {"noteId": None, "created": 0, "pending": 0, "reason": "no_notes"}
    log = eventlog.SessionLog(root, owner, session)
    if not log.exists():
        raise NoteError("会话不存在或已删除。", 404, "session_missing")
    with notes_store._connect(path) as db:
        binding = note_memory._binding(db, session)
        if not binding:
            return {"noteId": None, "created": 0, "pending": 0, "reason": "unbound"}
        row = note_memory._note(db, binding["note_id"])
        pending = len(note_suggestions.visible(db, root, owner, row))
        if pending >= NOTE_AUTOWRITE_MAX_PENDING:
            return {
                "noteId": row["id"],
                "created": 0,
                "pending": pending,
                "reason": "pending_limit",
            }
        turn = _latest_turn(log)
        if turn is None:
            return {"noteId": row["id"], "created": 0, "pending": pending, "reason": "no_turn"}
        last = db.execute(
            "SELECT turn,turn_index FROM note_autowrite WHERE note_id=? AND session_id=?",
            (row["id"], session),
        ).fetchone()
        if last is not None and NOTE_AUTOWRITE_TURN_GAP > 0:
            if last["turn"] == turn["id"]:
                return {
                    "noteId": row["id"],
                    "created": 0,
                    "pending": pending,
                    "reason": "same_turn",
                }
            if (
                NOTE_AUTOWRITE_TURN_GAP > 1
                and turn["index"] - last["turn_index"] < NOTE_AUTOWRITE_TURN_GAP
            ):
                return {
                    "noteId": row["id"],
                    "created": 0,
                    "pending": pending,
                    "reason": "turn_gap",
                }
        refs = _session_refs(root, owner, session, turn["experiments"])
        sample = _sample(row, turn, _facts(root, owner, session, refs))
    _record(path, row["id"], session, turn)
    target, key, model = settings
    try:
        reply = provider.parse_message(
            provider.call(
                target,
                key,
                {
                    "model": model,
                    "messages": [
                        {"role": "system", "content": SYSTEM},
                        {"role": "user", "content": compact(sample)},
                    ],
                    **study_model.options(model, NOTE_AUTOWRITE_OUTPUT_TOKENS),
                    "stream": False,
                },
            )
        )["answer"]
    except provider.ProviderError as error:
        LOGGER.warning(
            "note_autowrite model failed note=%s error=%s",
            row["id"],
            str(error).replace(key, "[已隐藏]") if key else str(error),
        )
        return {"noteId": row["id"], "created": 0, "pending": pending, "reason": "model_failed"}
    if key:
        reply = str(reply).replace(key, "[已隐藏]")
    candidates = _parse(reply)
    if not candidates:
        reason = "no_candidate" if str(reply).strip() else "model_empty"
        LOGGER.warning(
            "note_autowrite unusable reply note=%s reason=%s chars=%s",
            row["id"],
            reason,
            len(str(reply or "")),
        )
        return {"noteId": row["id"], "created": 0, "pending": pending, "reason": reason}
    allowed = {ref: session for ref in refs}
    created, rejected = 0, {}
    removals, seen = 0, set()
    with notes_store._connect(path, write=True) as db:
        current = note_memory._note(db, row["id"])
        lines = list(note_suggestions._lines(json.loads(current["body"])))
        existing = validation.normalize(current["plain"])
        for candidate in candidates:
            item, reason = _validate(
                db, root, owner, session, current, lines, existing, allowed, turn, candidate
            )
            if not item:
                rejected[reason] = rejected.get(reason, 0) + 1
                continue
            marker = (item["kind"], item["anchor"], item["original"]) if item["original"] else None
            if marker and marker in seen:
                rejected["duplicate"] = rejected.get("duplicate", 0) + 1
                continue
            if item["kind"] == REMOVAL and removals >= NOTE_AUTOWRITE_MAX_DELETIONS:
                rejected["removal_limit"] = rejected.get("removal_limit", 0) + 1
                continue
            if item["kind"] == REMOVAL:
                removals += 1
            if marker:
                seen.add(marker)
            identifier = (
                note_memory._id(current["id"], validation.normalize(item["content"]))
                if item["content"]
                else note_memory._id(
                    current["id"], item["kind"], validation.normalize(item["original"])
                )
            )
            cursor = db.execute(
                "INSERT OR IGNORE INTO note_suggestions(note_id,id,payload) VALUES (?,?,?)",
                (current["id"], identifier, compact(item)),
            )
            if cursor.rowcount:
                created += 1
            else:
                rejected["duplicate"] = rejected.get("duplicate", 0) + 1
            if created >= LIMIT:
                break
        pending = len(note_suggestions.visible(db, root, owner, current))
    LOGGER.info("note_autowrite note=%s created=%s rejected=%s", row["id"], created, rejected)
    return {
        "noteId": row["id"],
        "created": created,
        "pending": pending,
        "reason": "ok" if created else "filtered",
        "rejected": rejected,
    }
