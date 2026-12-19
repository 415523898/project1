import re
from decimal import ROUND_HALF_UP, Decimal, DecimalException, InvalidOperation

from agent.experiments import result_evidence
from agent.notes import note_memory
from engine.catalog import BY_ID


def normalize(text):
    return re.sub(r"\s+|[，。！!；;]|(?<!\d)[,.]|[,.](?!\d)", "", text).casefold()


def location_for(item, lines, existing):
    anchor, original = item["anchor"], item["original"]
    removal = item.get("kind") == "删除内容"
    if removal and not original:
        return None
    if not removal and normalize(item["content"]) in existing:
        return None
    if not anchor:
        return "添加到笔记开头" if not any(lines) and not original and not removal else None
    matches = [line for line in lines if anchor in line and original in line]
    if len(matches) != 1:
        return None
    label = anchor[:60] + ("…" if len(anchor) > 60 else "")
    if removal:
        return f"删除「{label}」段落中的原文"
    return f"修改「{label}」所在段落" if original else f"添加在「{label}」所在段落后"


def sources_for(session):
    request = session.request
    current = request.log.session_id
    sources = {}
    for item in request.note_context:
        if item["kind"] == "fact":
            source = item["source"]
            sources[source["experiment"], source["version"]] = source["session"]
    for item in (request.sidebar or {}).get("experiments", []):
        sources[item["id"], item["version"]] = current
    for call in session.calls:
        data = call["result"]
        if call["name"] == "run_ml_suite" and data.get("experiment_id"):
            sources[data["experiment_id"], data["experiment_version"]] = current
    return sources


NUMBER = r"[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?%?"
METRIC = re.compile(
    r"(RMSE|MAE|MSE|AUC|准确率|accuracy|召回率|recall|精确率|precision|F1|R²|R2|OOB\s*(?:分数|评分|得分)?|袋外(?:得分|分数|评分)|重要性)\s*"
    r"(?:为|是|=|:|：|约为|约)?\s*(" + NUMBER + r")",
    re.I,
)


def _numbers(text):
    return set(re.findall(r"(?<![a-zA-Z0-9])" + NUMBER, text))


def _decimal(value):
    raw = str(value)
    if len(raw) > 64:
        raise InvalidOperation
    number = Decimal(raw.removesuffix("%"))
    return number.scaleb(-2) if raw.endswith("%") else number


def _aliases(method):
    name = method.get("method") or ""
    label = method.get("label") or ""
    model = BY_ID.get(name, {}).get("label", "")
    short = name.rsplit(".", 1)[-1].replace("_", "")
    return {
        s.casefold()
        for s in [
            name,
            short,
            model,
            model.partition(" ")[0],
            label,
            label.split(" + ")[-1],
            re.split(r"[（(]", label)[0].strip(),
        ]
        if len(s) >= 2
    }


def _matches(value, actual, approximate):
    expected = _decimal(value)
    measured = _decimal(actual)
    if expected == measured:
        return True
    if not approximate or "." not in value or "e" in value.lower():
        return False
    return measured.quantize(expected, rounding=ROUND_HALF_UP) == expected


def supported(content, labels, facts, *, replacements=None):
    keys = {
        "准确率": "accuracy",
        "召回率": "recall",
        "r²": "r2",
        "auc": "roc_auc",
        "精确率": "precision",
        "重要性": "top_importance",
    }
    content = content.replace("**", "").replace("％", "%")
    for sentence in re.split(r"[。！？；;\n]", content):
        candidates = facts
        for pattern, field in ((r"实验\s*#?\s*(\d+)", "number"), (r"第\s*(\d+)\s*版", "version")):
            refs = set(re.findall(pattern, sentence))
            if refs:
                candidates = [m for m in candidates if str(m.get(field)) in refs]
                if len(refs) != 1 or not candidates:
                    return False
                sentence = re.sub(pattern, "", sentence)
        numbers = _numbers(sentence)
        if not numbers:
            continue
        text = sentence.casefold()
        named = [m for m in facts if any(alias in text for alias in _aliases(m))]
        if named:
            candidates = [m for m in candidates if m in named]
        for key, entry in BY_ID.items():
            if entry.get("kind") == "预测模型" and entry["label"].casefold() in text:
                candidates = [
                    m
                    for m in candidates
                    if m.get("method") == key or entry["label"] in (m.get("label") or "")
                ]
        if len(candidates) != 1:
            return False
        method = candidates[0]
        metrics = method["metrics"]
        try:
            approximate = set(re.findall(r"(?:约为?|大约|≈)\s*(" + NUMBER + ")", sentence))
            for match in METRIC.finditer(sentence):
                name, value = match.groups()
                key = keys.get(name.lower(), name.lower())
                if key.startswith(("oob", "袋外")):
                    key = "oob_score"
                if key == "top_importance" and str(metrics.get("top_feature", "")) not in sentence:
                    return False
                actual = metrics.get(key, metrics.get("test_" + key, metrics.get(name.lower())))
                if key == "r2" and actual is None:
                    actual = metrics.get("r_squared")
                if not _matches(value, actual, value in approximate):
                    if (
                        replacements is None
                        or value.endswith("%")
                        or not re.fullmatch(r"[-+]?\d+\.\d{2,}", value)
                        or not _matches(value, actual, True)
                    ):
                        return False
                    old = match.group()
                    exact = old[: match.start(2) - match.start()] + str(actual)
                    if content.count(old) != 1:
                        return False
                    replacements[old] = exact
                    numbers.discard(value)
            allowed = {
                _decimal(v)
                for field in ("rows", "params", "metrics", "split")
                for v in _numeric_values(method.get(field))
            }
            if not all(
                _decimal(value) in allowed
                or (
                    value in approximate
                    and any(_matches(value, measured, True) for measured in allowed)
                )
                for value in numbers
            ):
                return False
        except DecimalException:
            return False
    return True


def _numeric_values(value):
    if type(value) in (int, float):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _numeric_values(item)
    elif isinstance(value, list):
        for item in value:
            yield from _numeric_values(item)


def validate(db, session, note_id, lines, existing, sources, candidate):
    log = session.request.log
    item = dict(candidate)
    if not location_for(item, lines, existing) or re.search(r"exp_[a-f0-9]{8,}", item["content"]):
        return None, "location_or_duplicate"
    refs = item["experiments"]
    if any(ref not in sources for ref in refs):
        return None, "unknown_source"
    item["experiments"] = [(sources[ref], *ref) for ref in refs]
    event = session.user_event_id
    if refs:
        for session_id, _, _ in item["experiments"]:
            item["content"] = item["content"].replace(session_id, "（见来源）")
        labels, facts = note_memory.experiment_evidence(
            db, log.root, log.owner, note_id, item["experiments"]
        )
        replacements = {}
        if not facts or not supported(item["content"], labels, facts, replacements=replacements):
            return None, "unsupported_result"
        for old, exact in replacements.items():
            item["content"] = item["content"].replace(old, exact)
        if not supported(item["content"], labels, facts) or result_evidence.violations(
            session, item["content"], final=False
        ):
            return None, "evidence_mismatch"
    else:
        messages = [
            *session.request.history,
            {
                "question": session.request.question,
                "answer": session.answer,
                "event_id": event,
            },
        ]
        event = next(
            (
                turn.get("event_id")
                for turn in reversed(messages)
                if item["basis"] in turn["question"] or item["basis"] in turn["answer"]
            ),
            None,
        )
        if not event or not _numbers(item["content"]) <= _numbers(item["basis"] + item["original"]):
            return None, "unsupported_text"
    item.update(session=log.session_id, event=event, turn=session.user_event_id)
    return item, None
