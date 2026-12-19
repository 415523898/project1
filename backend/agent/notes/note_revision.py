import json
import re

from prompts.notes import REVISION as SYSTEM

from agent.notes import note_memory, notes_store
from agent.notes.note_document import NoteError, check_text, compact, integer
from agent.providers import provider
from config import NOTE_MEMORY_EDIT_OUTPUT_TOKENS, NOTE_MEMORY_SELECTION_CHARS

NUMBER = re.compile(r"[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?%?")
PLACEHOLDER = re.compile(r"\{\{([EV]\d+)\}\}")
FENCE = "```"


def _utf16(text):
    return text.encode("utf-16-le")


def _selection(row, value):
    if row["revision"] != integer(value.get("revision"), 1, 2**53 - 1):
        raise NoteError(
            "这篇笔记已有更新，请重新打开笔记并选段。",
            409,
            "note_conflict",
            revision=row["revision"],
        )
    index = integer(value.get("paragraph"), 0, 2**31 - 1)
    before = check_text(value.get("before"), NOTE_MEMORY_SELECTION_CHARS)
    start = integer(value.get("start"), 0, 2**31 - 1)
    end = start + len(_utf16(before)) // 2
    nodes = json.loads(row["body"]).get("content", [])
    plain = (
        note_memory.plain_paragraph(nodes[index])
        if index < len(nodes) and nodes[index]["type"] == "paragraph"
        else ""
    )
    encoded = _utf16(plain)
    if not before.strip() or encoded[start * 2 : end * 2] != _utf16(before):
        raise NoteError("选段已发生变化，请重新选段。", 409, "selection_changed")
    adjacent = []
    for position in (index - 1, index + 1):
        if 0 <= position < len(nodes):
            neighbor = nodes[position]
            text = note_memory.plain_paragraph(neighbor)
            if neighbor["type"] == "heading" or note_memory._signal(text)[0]:
                adjacent.append(text[:280])
    return {
        "selection": before,
        "before": encoded[max(0, start - 400) * 2 : start * 2].decode("utf-16-le", errors="ignore"),
        "after": encoded[end * 2 : (end + 400) * 2].decode("utf-16-le", errors="ignore"),
        "adjacent": list(filter(None, adjacent)),
    }


def _validate(db, root, owner, row, session, value):
    note_id = row["id"]
    keys = value.get("evidence", [])
    if not isinstance(keys, list) or len(keys) > 4 or not all(isinstance(key, str) for key in keys):
        raise NoteError("实验依据格式无效。")
    binding = note_memory._binding(db, session)
    if not binding or binding["note_id"] != note_id:
        raise NoteError("当前会话的关联笔记已变化。", 409, "selection_changed")
    source = _selection(row, value)
    items = note_memory._entries(db, root, owner, note_id, {"accepted"}) if keys else []
    allowed = {item["id"]: item for item in items if item["kind"] == "fact" and item["valid"]}
    if not allowed.keys() >= set(keys):
        raise NoteError("实验依据的授权或来源已变化，请重新生成。", 409, "memory_source_missing")
    selected = [allowed[key] for key in dict.fromkeys(keys)]
    for item in selected:
        item.pop("comparison", None)
    note_memory._comparison(selected)
    return source, selected


def _inputs(root, owner, note_id, session, value):
    note_memory._session(root, owner, session)
    path = notes_store._path(root, owner)
    if not path.is_file():
        raise notes_store._not_found()
    with notes_store._connect(path) as db:
        return _validate(db, root, owner, note_memory._note(db, note_id), session, value)


def validate_save(db, root, owner, row, edit, encoded):
    if not isinstance(edit, dict):
        raise NoteError("选段保存格式无效。")
    session = note_memory._session(root, owner, edit.get("session"))
    _validate(db, root, owner, row, session, edit)
    position = edit["paragraph"]
    nodes = json.loads(encoded)["content"]
    previous = json.loads(row["body"])["content"]
    if (
        len(nodes) != len(previous)
        or nodes[position]["type"] != "paragraph"
        or nodes[:position] != previous[:position]
        or nodes[position + 1 :] != previous[position + 1 :]
    ):
        raise NoteError("段落结构已变化，请重新选段。", 409, "selection_changed")
    original = note_memory.plain_paragraph(previous[position])
    updated = note_memory.plain_paragraph(nodes[position])
    start = edit["start"] * 2
    end = start + len(_utf16(edit["before"]))
    replacement = check_text(edit.get("replacement"), NOTE_MEMORY_SELECTION_CHARS)
    if _utf16(updated) != _utf16(original)[:start] + _utf16(replacement) + _utf16(original)[end:]:
        raise NoteError("所选文字已变化，请重新选段。", 409, "selection_changed")
    if updated and edit.get("evidence"):
        db.execute(
            """INSERT INTO note_revision_sources(note_id,paragraph_hash,evidence) VALUES (?,?,?)
            ON CONFLICT(note_id,paragraph_hash) DO UPDATE SET evidence=excluded.evidence""",
            (row["id"], note_memory.paragraph_hash(updated), compact(edit["evidence"])),
        )


def check(root, owner, note_id, session, value):
    _inputs(root, owner, note_id, session, value)


def suggest(root, owner, note_id, session, value, config):
    source, items = _inputs(root, owner, note_id, session, value)
    target, key, model = config
    instruction = check_text(value.get("instruction"), 1000).strip()
    if not instruction:
        raise NoteError("请输入希望怎样修改。")
    facts, tokens = {}, {}
    for index, item in enumerate(items, 1):
        name = f"E{index}"
        reference = item["source"].get("reference")
        prefix = f"会话 [{reference}] 的" if reference else ""
        tokens[name] = (
            name,
            f"{prefix}实验 {item['source']['number']}（第 {item['source']['version']} 版）",
        )
        summary = {"methods": item["methods"], "comparison": item.get("comparison"), "values": {}}
        for method in item["methods"]:
            for group in ("metrics", "params"):
                for field, data in method[group].items():
                    if type(data) in (int, float):
                        token = f"V{len(tokens)}"
                        tokens[token] = (name, str(data))
                        summary["values"][token] = [method["method"], group, field, data]
        facts[name] = summary
    answer = provider.parse_message(
        provider.call(
            target,
            key,
            {
                "model": model,
                "messages": [
                    {"role": "system", "content": SYSTEM},
                    {
                        "role": "user",
                        "content": compact(
                            {**source, "instruction": instruction, "experiments": facts}
                        ),
                    },
                ],
                "max_tokens": NOTE_MEMORY_EDIT_OUTPUT_TOKENS,
                "stream": False,
            },
        )
    )["answer"]
    if key:
        answer = answer.replace(key, "[已隐藏]")
    raw = answer.strip()
    if raw.startswith(FENCE) and raw.endswith(FENCE):
        raw = raw.partition("\n")[2][:-3].strip()
    try:
        output = json.loads(raw)
        replacement, used = output["replacement"], output["evidence"]
        if (
            not isinstance(replacement, str)
            or not isinstance(used, list)
            or not all(isinstance(item, str) and item in facts for item in used)
        ):
            raise ValueError
        known_numbers = set(NUMBER.findall(compact(source)))
        if re.search(r"[\r\n\x00]", replacement) or not known_numbers.issuperset(
            NUMBER.findall(PLACEHOLDER.sub("", replacement))
        ):
            raise ValueError
        if re.search(r"\d\{\{|\}\}\d", replacement):
            raise ValueError
        for marker in PLACEHOLDER.findall(replacement):
            if marker not in tokens or tokens[marker][0] not in used:
                raise ValueError
        replacement = PLACEHOLDER.sub(lambda match: tokens[match[1]][1], replacement)
        if (
            "{{" in replacement
            or "}}" in replacement
            or len(replacement) > NOTE_MEMORY_SELECTION_CHARS
        ):
            raise ValueError
    except (ValueError, KeyError, TypeError) as error:
        raise NoteError(
            "模型未返回可应用的单段建议，或使用了无法核对的实验数值。请调整要求后重试。",
            422,
            "invalid_suggestion",
        ) from error
    evidence = [items[int(name[1:]) - 1] for name in dict.fromkeys(used)]
    check(root, owner, note_id, session, {**value, "evidence": [item["id"] for item in evidence]})
    return {"replacement": replacement, "evidence": evidence}
