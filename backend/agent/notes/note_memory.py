import hashlib
import json
import logging
import re
import sqlite3
import time

from agent import eventlog, session_access
from agent.experiments import experiment_store
from agent.notes import notes_store
from agent.notes.note_document import NoteError, compact, identifier, integer
from config import NOTE_MEMORY_CONTEXT_ITEMS, NOTE_MEMORY_EXCERPT_CHARS, NOTES_MAX_REFERENCES
from engine import account_datasets

LOGGER = logging.getLogger(__name__)
LABELS = {
    "constraint": ("实验约束", "固定条件", "数据划分", "适用条件", "约束"),
    "plan": ("当前计划", "下一步", "下次继续", "下次怎么改", "计划", "记忆"),
    "question": ("待验证问题", "想验证什么", "待验证"),
    "judgment": ("用户判断", "我的判断", "我的结论", "自己的观察", "先说结论"),
}
TITLES = {kind: labels[0] for kind, labels in LABELS.items()}
TITLES["fact"] = "实验事实"
TITLES["note"] = "笔记正文"
MARKER = re.compile(
    r"^[ \t]*(?P<label>"
    + "|".join(label for labels in LABELS.values() for label in labels)
    + r")[：:][ \t]*(?P<text>.+)$"
)
RANK = {
    kind: index
    for index, kind in enumerate(("constraint", "plan", "question", "fact", "judgment", "note"))
}
FACT_FIELDS = ("source", "dataset", "dataset_label")


def _id(*parts):
    return hashlib.sha256(compact(parts).encode()).hexdigest()[:32]


def _note(db, note_id):
    row = notes_store._get(db, identifier(note_id))
    if row is None or row["deleted"]:
        raise notes_store._not_found()
    return row


def _session(root, owner, session):
    try:
        return session_access.check_session(root, owner, session)
    except ValueError as error:
        raise NoteError(str(error), 404, "session_missing") from error


def _related(db, session):
    return db.execute(
        """SELECT n.id, n.title, n.created_at FROM note_references r JOIN notes n ON n.id=r.note_id
        WHERE n.deleted=0 AND EXISTS (
            SELECT 1 FROM json_each(r.items) ref WHERE json_extract(ref.value,'$.sessionId')=?
        ) ORDER BY n.pinned DESC,n.updated_at DESC,n.id""",
        (session,),
    ).fetchall()


def session_has_links(root, owner, session):
    path = notes_store._path(root, owner)
    if not path.is_file():
        return False
    with notes_store._connect(path) as db:
        if db.execute(
            "SELECT 1 FROM note_memory_sessions WHERE session_id=?", (session,)
        ).fetchone():
            return True
        if db.execute(
            "SELECT 1 FROM note_memory_detached WHERE session_id=?", (session,)
        ).fetchone():
            return True
        return bool(_related(db, session))


def _binding(db, session, related=None):
    selected = db.execute(
        """SELECT s.* FROM note_memory_sessions s JOIN notes n ON n.id=s.note_id
        WHERE s.session_id=? AND n.deleted=0""",
        (session,),
    ).fetchone()
    if selected:
        return selected
    if db.execute("SELECT 1 FROM note_memory_detached WHERE session_id=?", (session,)).fetchone():
        return None
    if related is None:
        related = _related(db, session)
    if len(related) == 1:
        row = related[0]
        return {"note_id": row["id"], "linked_at": f"ref:{row['created_at']}"}
    return None


def _identity(binding):
    return (binding["note_id"], binding["linked_at"]) if binding else None


def detach_if_unbound(db, session):
    if db.execute(
        """SELECT 1 FROM note_memory_sessions s JOIN notes n ON n.id=s.note_id
        WHERE s.session_id=? AND n.deleted=0 LIMIT 1""",
        (session,),
    ).fetchone():
        return False
    db.execute("DELETE FROM note_memory_sessions WHERE session_id=?", (session,))
    if _related(db, session):
        db.execute("INSERT OR IGNORE INTO note_memory_detached VALUES (?)", (session,))
    return True


def forget_session(root, owner, session, *, only_if_unbound=False):
    path = notes_store._path(root, owner)
    if not path.is_file():
        return True
    with notes_store._connect(path, write=True) as db:
        if only_if_unbound:
            return detach_if_unbound(db, session)
        db.execute("DELETE FROM note_memory_sessions WHERE session_id=?", (session,))
        if _related(db, session):
            db.execute("INSERT OR IGNORE INTO note_memory_detached VALUES (?)", (session,))
        return True


def bind(root, owner, session, value):
    _session(root, owner, session)
    note_id = value.get("noteId")
    path = notes_store._path(root, owner)
    if note_id is None:
        if value.get("onlyIfUnbound") is True:
            if not forget_session(root, owner, session, only_if_unbound=True):
                raise NoteError("关联已被其他窗口更新，本次未改动。", 409, "note_binding_conflict")
        else:
            forget_session(root, owner, session)
        return
    with notes_store._connect(path, write=True) as db:
        prior = _binding(db, session)
        row = _note(db, note_id)
        refs = notes_store._references(db, note_id)
        if not any(ref["sessionId"] == session for ref in refs):
            if len(refs) >= NOTES_MAX_REFERENCES:
                raise NoteError(f"每篇笔记最多关联 {NOTES_MAX_REFERENCES} 个会话。")
            next_ref = {
                "sessionId": session,
                "number": max((ref["number"] for ref in refs), default=0) + 1,
            }
            refs = notes_store._resolve_references(root, owner, refs, [*refs, next_ref], set())
            db.execute(
                """INSERT INTO note_references(note_id,items) VALUES (?,?)
                ON CONFLICT(note_id) DO UPDATE SET items=excluded.items""",
                (note_id, compact(refs)),
            )
            db.execute(
                "UPDATE notes SET revision=revision+1,updated_at=? WHERE id=?",
                (time.time_ns() // 1_000_000, row["id"]),
            )
        linked_at = (
            prior["linked_at"] if prior and prior["note_id"] == note_id else str(time.time_ns())
        )
        db.execute("DELETE FROM note_memory_detached WHERE session_id=?", (session,))
        db.execute(
            """INSERT INTO note_memory_sessions(session_id,note_id,enabled,linked_at) VALUES (?,?,?,?)
            ON CONFLICT(session_id) DO UPDATE SET
            note_id=excluded.note_id, enabled=excluded.enabled, linked_at=excluded.linked_at""",
            (session, note_id, True, linked_at),
        )


def plain_paragraph(node):
    children = node.get("content", [])
    if node.get("type") not in ("paragraph", "heading") or any(
        part.get("type") != "text"
        or any(mark.get("type") in ("code", "link") for mark in part.get("marks", []))
        for part in children
    ):
        return ""
    return "".join(part["text"] for part in children)


def _kind(label):
    return next((key for key, labels in LABELS.items() if label.strip() in labels), None)


def _signal(text):
    marker = MARKER.fullmatch(text)
    if marker:
        return _kind(marker["label"]), marker["text"]
    if re.match(r"^(?:我(?:目前|暂时|个人)?(?:认为|判断|倾向于|觉得)|我的结论是)", text):
        return "judgment", text
    if re.match(r"^(?:我想|还需|下一步(?:要|想)?|接下来(?:要|想)?)验证", text):
        return "question", text
    if re.match(r"^(?:固定|保持|沿用).{0,25}(?:划分|种子|训练集|测试集|评价范围|目标列)", text):
        return "constraint", text
    if re.match(r"^(?:下一步|接下来|计划|下次)(?:先|再|继续|比较|对比|尝试|测试|检查|换用)", text):
        return "plan", text
    return None, text


def paragraph_hash(body):
    return _id("paragraph", body.strip())


def _table_rows(table):
    headers = []
    for index, row in enumerate(table.get("content", [])):
        cells = row.get("content", [])
        values = [" ".join(text for _, text in _paragraphs(cell)) for cell in cells]
        if index == 0 and cells and all(cell["type"] == "tableHeader" for cell in cells):
            headers = values
            continue
        labels = headers if len(headers) == len(values) else []
        yield (
            "tableRow",
            "；".join(
                f"{labels[i] if labels and labels[i] else f'列{i + 1}'}={value}"
                for i, value in enumerate(values)
            ),
        )


def _paragraphs(node):
    if node["type"] == "table":
        yield from _table_rows(node)
        return
    if node["type"] in ("heading", "paragraph", "detailsSummary"):
        yield (
            node["type"],
            "".join(
                part.get("text", "") if part["type"] == "text" else " "
                for part in node.get("content", [])
            ).strip(),
        )
    elif node["type"] not in ("codeBlock", "noteFormula", "noteImage"):
        for child in node.get("content", []):
            yield from _paragraphs(child)


def _experiment_citations(node):
    attrs = node.get("attrs", {})
    if node["type"] == "noteCitation" and attrs.get("experiment"):
        yield attrs["sessionId"], attrs["experiment"], attrs["version"]
    for child in node.get("content", []):
        yield from _experiment_citations(child)


def excerpts(row, links, unavailable=()):
    section = None
    headings = {}
    for index, node in enumerate(json.loads(row["body"]).get("content", [])):
        if index in unavailable:
            continue
        experiments = list(_experiment_citations(node))
        for part, (node_type, body) in enumerate(_paragraphs(node)):
            if node_type == "heading":
                level = node.get("attrs", {}).get("level", 2)
                headings = {key: title for key, title in headings.items() if key < level}
                headings[level] = body[:120]
                section = _kind(body)
                if section:
                    continue
            signal, excerpt = _signal(body)
            kind = signal or section or "note"
            key = _id("paragraph", row["id"], index, body)
            source = {"paragraph": index}
            if experiments:
                session, experiment, version = experiments[0]
                source.update(session=session, experiment=experiment, version=version)
                key = _id(key, experiments)
            if headings and node_type != "heading":
                source["section"] = " / ".join(headings.values())
            if node_type == "tableRow":
                source["row"] = part + 1
                if len(excerpt) > NOTE_MEMORY_EXCERPT_CHARS:
                    excerpt = excerpt[: NOTE_MEMORY_EXCERPT_CHARS - 2].rsplit("；", 1)[0] + " …"
            required = links.get(paragraph_hash(body), [])
            for offset in range(0, len(excerpt), NOTE_MEMORY_EXCERPT_CHARS):
                yield {
                    "id": _id(key, part, offset) if part or offset else key,
                    "noteId": row["id"],
                    "kind": kind,
                    "label": TITLES[kind],
                    "text": excerpt[offset : offset + NOTE_MEMORY_EXCERPT_CHARS],
                    "source": source,
                    "requires": required,
                }


def _experiment_source(session, result):
    return {
        "session": session,
        "experiment": result["experiment_id"],
        "version": result["experiment_version"],
        "number": result["experiment_number"],
    }


def _method_facts(result):
    for method, entry in (result.get("methods") or {}).items():
        if not isinstance(entry, dict) or entry.get("error"):
            continue
        data = entry.get("data") or result.get("data") or {}
        metrics = entry.get("metrics") or {}
        yield {
            "method": method,
            "label": entry.get("label"),
            **{key: entry.get(key, result.get(key)) for key in FACT_FIELDS},
            "target": data.get("target"),
            "task": data.get("task"),
            "rows": data.get("rows"),
            "split": entry.get("split") or {},
            "evaluation": metrics.get("evaluation_scope"),
            "params": entry.get("params") or {},
            "metrics": {
                key: value
                for key, value in metrics.items()
                if isinstance(value, (int, float, bool, str))
            },
        }


def _comparison(items):
    facts = [
        item
        for item in items
        if item["kind"] == "fact" and item["valid"] and item["status"] in ("accepted", "pending")
    ]
    columns = {"数据集": set(), "目标": set(), "划分": set(), "评价范围": set()}
    incomplete = set()
    for item in facts:
        for method in item["methods"]:
            split = method["split"].get("fingerprint") or method["metrics"].get("split_fingerprint")
            if (
                not split
                or not method["dataset"]
                or not method["evaluation"]
                or not method["target"]
            ):
                incomplete.add(item["id"])
            columns["数据集"].add((method["dataset"], method["rows"]))
            columns["目标"].add((method["task"], method["target"]))
            columns["划分"].add(split)
            columns["评价范围"].add(
                (method["evaluation"], method["metrics"].get("evaluation_rows"))
            )
    different = "、".join(key for key, values in columns.items() if len(values) > 1)
    for item in facts:
        if different:
            item["comparison"] = f"{different}有差异，请分别解读各自的指标。"
        elif item["id"] in incomplete:
            item["comparison"] = "部分数据、划分或评价范围未记录，比较时请先核对来源。"


def _session_events(root, owner, session):
    log = eventlog.SessionLog(root, owner, session)
    if not log.exists():
        return {}
    return {
        eventlog.turn_id(block["user"]): block["user"].get("text", "")
        for block in eventlog.turn_blocks(eventlog.active_events(log.events()))
    }


def _read_sources(root, owner, rows):
    experiments, messages = {}, {}
    for row in rows:
        source = json.loads(row["source"])
        session = source["session"]
        if row["kind"] == "fact" and session not in experiments:
            try:
                state = experiment_store.saved_state(root, owner, session)
                experiments[session] = {
                    (item["id"], version["version"]): version["result"]
                    for item in state["experiments"]
                    if _eligible(item)
                    for version in item["versions"]
                }
            except (ValueError, OSError, eventlog.LogError):
                experiments[session] = {}
        elif row["kind"] != "fact" and session not in messages:
            messages[session] = _session_events(root, owner, session)
    return experiments, messages


def _entries(db, root, owner, note_id, statuses):
    rows = [
        row
        for row in db.execute(
            "SELECT * FROM note_memory_entries WHERE note_id=? ORDER BY rowid DESC", (note_id,)
        )
        if row["status"] in statuses
    ]
    experiments, messages = _read_sources(root, owner, rows)
    refs = {item["sessionId"]: item["number"] for item in notes_store._references(db, note_id)}
    items = []
    for row in rows:
        source = json.loads(row["source"])
        session = source["session"]
        source["reference"] = refs.get(session)
        kind = row["kind"]
        if kind == "fact":
            data = experiments[session].get((source["experiment"], source["version"]))
            methods = list(_method_facts(data)) if data else []
            valid = bool(methods) and _datasets_exist(root, owner, methods)
            text = f"实验 {source['number']} · 第 {source['version']} 版"
        else:
            text = row["text"]
            valid = source["event"] in messages[session]
            methods = []
        items.append(
            {
                "id": row["id"],
                "noteId": note_id,
                "kind": kind,
                "label": TITLES[kind],
                "text": text,
                "source": source,
                "methods": methods,
                "valid": valid,
                "status": row["status"],
            }
        )
    _comparison(items)
    return items


def _datasets_exist(root, owner, methods):
    for method in methods:
        dataset = method["dataset"]
        if isinstance(dataset, str) and dataset.startswith("file:"):
            try:
                account_datasets.summary(root, owner, dataset[5:])
            except (ValueError, OSError):
                return False
    return True


def _terms(text):
    text = text.casefold()
    words = re.findall(r"[a-z0-9_]+", text)
    pairs = re.findall(r"(?=([\u4e00-\u9fff]{2}))", text)
    return set(words + pairs)


def experiment_evidence(db, root, owner, note_id, refs, references=None):
    labels, facts = [], []
    for session, experiment, version in refs:
        try:
            saved = _saved_result(root, owner, session, experiment, version)
        except (ValueError, eventlog.LogError, OSError):
            return [], []
        key = _experiment_id(session, saved)
        entry = db.execute(
            "SELECT status FROM note_memory_entries WHERE note_id=? AND id=?", (note_id, key)
        ).fetchone()
        methods = list(_method_facts(saved))
        if (
            (entry and entry["status"] != "accepted")
            or not methods
            or not _datasets_exist(root, owner, methods)
        ):
            return [], []
        prefix = f"会话 [{references[session]}] · " if references and session in references else ""
        labels.append(f"{prefix}实验 {saved['experiment_number']} · 第 {version} 版")
        facts.extend(
            dict(method, number=saved["experiment_number"], version=version) for method in methods
        )
    return labels, facts


def _context(db, root, owner, row, question="", *, snapshot=None):
    entries = _entries(db, root, owner, row["id"], {"accepted"})
    valid = {item["id"] for item in entries if item["valid"]}
    links = {
        link["paragraph_hash"]: json.loads(link["evidence"])
        for link in db.execute("SELECT * FROM note_revision_sources WHERE note_id=?", (row["id"],))
    }
    unavailable = set()
    if '"experiment"' in row["body"]:
        for index, node in enumerate(json.loads(row["body"]).get("content", [])):
            refs = list(_experiment_citations(node))
            if refs and not experiment_evidence(db, root, owner, row["id"], refs)[0]:
                unavailable.add(index)
    items = [
        item for item in excerpts(row, links, unavailable) if valid.issuperset(item["requires"])
    ]
    items.extend(entry for entry in entries if entry["valid"])
    if snapshot is not None:
        snapshot["valid_ids"] = {item["id"] for item in items}
    terms = _terms(question) if isinstance(question, str) else set()

    def priority(item):
        rank = RANK[item["kind"]]
        if item["kind"] == "note" and terms:
            overlap = len(terms.intersection(_terms(item["text"]))) * 2
            overlap += len(terms.intersection(_terms(item["source"].get("section", ""))))
            if overlap:
                return RANK["fact"], -overlap
        return rank, 0

    return sorted(items, key=priority)[:NOTE_MEMORY_CONTEXT_ITEMS]


def inspect_note(root, owner, note_id):
    path = notes_store._path(root, owner)
    if not path.is_file():
        raise notes_store._not_found()
    with notes_store._connect(path) as db:
        _note(db, note_id)
        return {
            "autoFacts": True,
            "linked": bool(notes_store._references(db, note_id))
            or db.execute(
                "SELECT 1 FROM note_memory_sessions WHERE note_id=? LIMIT 1", (note_id,)
            ).fetchone()
            is not None,
            "entries": _entries(
                db, root, owner, note_id, {"pending", "accepted", "rejected", "revoked"}
            ),
        }


def inspect_session(root, owner, session, *, load_suggestions):
    _session(root, owner, session)
    empty = {"note": None, "enabled": False, "available": [], "experiments": [], "related": []}
    path = notes_store._path(root, owner)
    if not path.is_file():
        return empty
    with notes_store._connect(path) as db:
        related = _related(db, session)
        binding = _binding(db, session, related)
        if not binding:
            empty["related"] = [{"id": item["id"], "title": item["title"]} for item in related]
            return empty
        row = _note(db, binding["note_id"])
        recorded = {
            entry["id"]
            for entry in db.execute(
                "SELECT id FROM note_memory_entries WHERE note_id=?", (row["id"],)
            )
        }
        state = experiment_store.saved_state(root, owner, session)
        sources = [
            _experiment_source(session, version["result"])
            for item in reversed(state["experiments"])
            if _eligible(item)
            for version in reversed(item["versions"])
            if _experiment_id(session, version["result"]) not in recorded
            and any(_method_facts(version["result"]))
        ]
        return {
            "note": notes_store._public(row),
            "enabled": True,
            "available": _context(db, root, owner, row),
            "experiments": sources,
            "suggestions": load_suggestions(db, root, owner, row),
        }


def _visible_facts(items, session, sidebar):
    allowed = {
        (entry["id"], entry["version"]): entry["result"].get("methods") or {}
        for entry in sidebar["experiments"]
    }
    recalled = []
    for item in items:
        if item["kind"] == "fact" and item["source"]["session"] == session:
            source = item["source"]
            methods = allowed.get((source["experiment"], source["version"]), {})
            item["methods"] = [m for m in item["methods"] if m["method"] in methods]
            if not item["methods"]:
                continue
        item.pop("comparison", None)
        recalled.append(item)
    _comparison(recalled)
    return recalled


def recall(root, owner, session, selection, sidebar, question="", *, snapshot=None):
    if selection is not None and not isinstance(selection, dict):
        raise NoteError("本轮使用的记忆格式无效。")
    keys = selection.get("include") if selection is not None else None
    if selection is not None and (
        not isinstance(keys, list)
        or len(keys) > NOTE_MEMORY_CONTEXT_ITEMS
        or not all(isinstance(key, str) and re.fullmatch(r"[0-9a-f]{32}", key) for key in keys)
    ):
        raise NoteError("本轮使用的记忆格式无效。")
    path = notes_store._path(root, owner)
    if not path.is_file():
        return []
    with notes_store._connect(path) as db:
        binding = _binding(db, session)
        if not binding or (selection is not None and binding["note_id"] != selection.get("noteId")):
            return []
        row = _note(db, binding["note_id"])
        if snapshot is not None:
            snapshot.update(
                association=_identity(binding),
                revision=row["revision"],
                title=row["title"],
                body=row["body"],
            )
        if selection is None:
            items = _context(db, root, owner, row, question, snapshot=snapshot)
            return _visible_facts(items, session, sidebar)
        selected = set(keys)
        available = _context(db, root, owner, row)
        omitted = {
            (item["source"]["experiment"], item["source"]["version"])
            for item in available
            if item["kind"] == "fact"
            and item["source"]["session"] == session
            and item["id"] not in selected
        }
        if omitted:
            sidebar["experiments"] = [
                item
                for item in sidebar["experiments"]
                if (item["id"], item["version"]) not in omitted
            ]
            if not any(item["id"] == sidebar["selected_id"] for item in sidebar["experiments"]):
                sidebar["selected_id"] = None
        recalled = [
            item
            for item in available
            if item["id"] in selected and selected.issuperset(item.get("requires", []))
        ]
        return _visible_facts(recalled, session, sidebar)


def _insert(db, note_id, key, source, kind, text, status):
    db.execute(
        """INSERT OR IGNORE INTO note_memory_entries(note_id,id,source,kind,text,status)
        VALUES (?,?,?,?,?,?)""",
        (note_id, key, compact(source), kind, text, status),
    )


def _experiment_id(session, result):
    return _id("experiment", session, result["experiment_id"], result["experiment_version"])


def _eligible(item):
    return not item.get("deleted") and item["source_key"].startswith(("manual:", "runtime:"))


def _saved_result(root, owner, session, experiment, version):
    state = experiment_store.saved_state(root, owner, session)
    item = experiment_store._item(state, experiment)
    if not _eligible(item):
        raise ValueError("实验没有可核对的执行记录。")
    return experiment_store._version(item, version)["result"]


def _record_experiment(db, note_id, session, result, status):
    if any(_method_facts(result)):
        _insert(
            db,
            note_id,
            _experiment_id(session, result),
            _experiment_source(session, result),
            "fact",
            "",
            status,
        )


def experiment_saved(root, owner, session, result, association):
    if not association:
        return
    path = notes_store._path(root, owner)
    if not path.is_file():
        return
    try:
        saved = _saved_result(
            root,
            owner,
            session,
            result["experiment_id"],
            integer(result["experiment_version"], 1, 2**31 - 1),
        )
        with notes_store._connect(path, write=True) as db:
            binding = _binding(db, session)
            if _identity(binding) == association:
                note_id = binding["note_id"]
                _record_experiment(db, note_id, session, saved, "accepted")
    except (NoteError, OSError, ValueError, sqlite3.Error, eventlog.LogError):
        LOGGER.exception("Could not record saved experiment as note memory")


def propose_experiment(root, owner, session, experiment, version):
    _session(root, owner, session)
    path = notes_store._path(root, owner)
    with notes_store._connect(path, write=True) as db:
        binding = _binding(db, session)
        if not binding:
            raise notes_store._not_found()
        try:
            result = _saved_result(root, owner, session, experiment, version)
        except ValueError as error:
            raise NoteError(str(error), 404, "experiment_missing") from error
        _record_experiment(db, binding["note_id"], session, result, "pending")


def after_turn(log, event_id, question, association):
    if not association or not event_id:
        return
    matches = []
    for line in re.split(r"(?<=[。！？])|\n", question):
        kind, text = _signal(line.strip())
        if (
            kind in ("judgment", "question")
            and text.strip()
            and len(text) <= NOTE_MEMORY_EXCERPT_CHARS
        ):
            matches.append((kind, text))
    if not matches:
        return
    path = notes_store._path(log.root, log.owner)
    try:
        with notes_store._connect(path, write=True) as db:
            binding = _binding(db, log.session_id)
            if _identity(binding) == association:
                note_id = binding["note_id"]
                source = {"session": log.session_id, "event": event_id}
                for kind, text in matches:
                    existing = db.execute(
                        """SELECT 1 FROM note_memory_entries
                        WHERE note_id=? AND kind=? AND text=? AND status IN ('accepted','pending')""",
                        (note_id, kind, text),
                    ).fetchone()
                    if not existing:
                        _insert(db, note_id, _id(kind, source, text), source, kind, text, "pending")
    except (NoteError, OSError, sqlite3.Error):
        LOGGER.exception("Could not record learning note candidate")


def association(root, owner, session):
    path = notes_store._path(root, owner)
    try:
        if path.is_file():
            with notes_store._connect(path) as db:
                return _identity(_binding(db, session))
    except (NoteError, OSError, sqlite3.Error):
        LOGGER.exception("Could not read active learning note")
    return None


def transition(root, owner, note_id, key, action):
    if action not in ("accepted", "rejected", "revoked"):
        raise NoteError("记忆操作无效。")
    with notes_store._connect(notes_store._path(root, owner), write=True) as db:
        _note(db, note_id)
        entry = db.execute(
            "SELECT * FROM note_memory_entries WHERE note_id=? AND id=?", (note_id, key)
        ).fetchone()
        if not entry:
            raise NoteError("找不到更新。", 404)
        if entry["status"] == action:
            return
        expected = "accepted" if action == "revoked" else "pending"
        if entry["status"] != expected:
            raise NoteError("更新状态已变化，请刷新后重试。", 409)
        if action == "accepted":
            experiments, messages = _read_sources(root, owner, [entry])
            source = json.loads(entry["source"])
            session = source["session"]
            if entry["kind"] == "fact":
                data = experiments[session].get((source["experiment"], source["version"]))
                valid = data and _datasets_exist(root, owner, _method_facts(data))
            else:
                valid = source["event"] in messages[session]
            if not valid:
                raise NoteError("来源已失效，请重新查看。", 409, "memory_source_missing")
        db.execute(
            "UPDATE note_memory_entries SET status=? WHERE note_id=? AND id=?",
            (action, note_id, key),
        )
