import copy
import json
import re
from collections import defaultdict

from agent import eventlog
from agent.study import self_check_protocol, self_check_quality, study_sources
from agent.study.study_graph import fail
from agent.study.study_tools import validate

VERSION = "self-check-v5"
GENERATION_VERSION = 5
RULES = {
    "objective_points": 15,
    "short_points": 40,
    "total_points": 100,
    "pass_total": 80,
    "pass_short": 24,
    "minimum_turns": 0,
}
TEXT = {"type": "string"}


def obj(fields):
    return {
        "type": "object",
        "properties": fields,
        "required": list(fields),
        "additionalProperties": False,
    }


def arr(item, low=0, high=100):
    return {"type": "array", "items": item, "minItems": low, "maxItems": high}


EVIDENCE = obj({"id": TEXT, "quote": TEXT})
RUBRIC = obj({"id": TEXT, "text": TEXT, "points": {"type": "integer", "minimum": 2, "maximum": 40}})
QUESTION = obj(
    {
        "id": TEXT,
        "type": {"type": "string", "enum": ["true_false", "single", "short"]},
        "prompt": TEXT,
        "point_ids": arr(TEXT, 1, 4),
        "evidence": arr(EVIDENCE, 1, 6),
        "lesson_quote": TEXT,
        "basis_kind": {"type": "string", "enum": ["learning", "experiment", "example"]},
        "options": arr(obj({"id": TEXT, "text": TEXT}), 0, 4),
        "answer": TEXT,
        "explanation": TEXT,
        "rubric": arr(RUBRIC, 0, 4),
        "unique_answer_reason": TEXT,
    }
)
PREPARE = obj(
    {
        "ready": {"type": "boolean"},
        "reason": TEXT,
        "valid_turns": arr({"type": "integer", "minimum": 1}, 0, 10000),
        "questions": arr(QUESTION, 0, 5),
        "missing_points": arr(TEXT, 0, 12),
        "advice": arr(TEXT, 0, 8),
    }
)
WIRE_PREPARE = copy.deepcopy(PREPARE)
WIRE_PREPARE["properties"].pop("valid_turns")
WIRE_PREPARE["properties"]["learning_evidence_ids"] = arr(TEXT, 0, 18)
WIRE_PREPARE["required"] = ["ready", "learning_evidence_ids", "questions"]
wire_question = WIRE_PREPARE["properties"]["questions"]["items"]
for key in ("evidence", "lesson_quote"):
    wire_question["properties"].pop(key)
    wire_question["required"].remove(key)
wire_question["properties"]["evidence_ids"] = arr(TEXT, 1, 2)
wire_question["required"] = ["prompt", "point_ids", "evidence_ids", "answer", "explanation"]
GRADE = obj(
    {
        "evaluations": arr(
            obj(
                {
                    "id": TEXT,
                    "level": {"type": "string", "enum": ["met", "partial", "missing"]},
                    "evidence": TEXT,
                    "reason": TEXT,
                }
            ),
            2,
            4,
        ),
        "feedback": TEXT,
        "advice": arr(TEXT, 0, 8),
        "misconceptions": arr(TEXT, 0, 4),
    }
)
WIRE_GRADE = copy.deepcopy(GRADE)
WIRE_GRADE["required"] = ["evaluations", "feedback"]


def generation_input(material):
    sample = copy.deepcopy(material)
    anchors = {}
    sample["evidence"] = []
    actual_turns = sorted({e["turn"] for e in material["evidence"]})
    units = {turn: f"u{i + 1}" for i, turn in enumerate(actual_turns)}
    sample.pop("candidate_turns", None)
    sample["learning_units"] = [{"id": units[turn], "evidence_ids": []} for turn in actual_turns]
    for index, point in enumerate(sample["blueprint"]["points"]):
        point["id"] = f"p{index + 1}"
        point.pop("implementation", None)
        point["title"] = point["title"].replace("实现变体", "统计口径")
    sample["blueprint"].pop("method_id", None)
    sample["blueprint"].pop("implementation", None)
    for original in material["evidence"]:
        item = copy.deepcopy(original)
        if len(item["text"].strip()) < 6:
            sample.setdefault("brief_context", []).append(
                {"unit": units[item["turn"]], "kind": item["kind"], "text": item["text"]}
            )
            continue
        alias = f"e{len(anchors) + 1}"
        anchors[alias] = copy.deepcopy(item)
        item["id"] = alias
        unit = units[item.pop("turn")]
        item["unit"] = unit
        next(group for group in sample["learning_units"] if group["id"] == unit)[
            "evidence_ids"
        ].append(alias)
        sample["evidence"].append(item)
    return sample, anchors


def hydrate(value, anchors, blueprint):
    result = self_check_protocol.generation(value, anchors, blueprint)
    validate(result, PREPARE)
    return result


def candidates(root, owner, session_id):
    log = eventlog.Store(root, owner).log(session_id)
    if not log.exists():
        fail("会话不存在或不属于当前账号。", "source_deleted", 404)
    events = []
    for position, line in enumerate(log.path.read_text(encoding="utf-8").splitlines()):
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and event.get("kind") in eventlog.KINDS:
            event.setdefault("seq", position)
            events.append(event)
    events = eventlog.active_events(events)
    blocks = eventlog.turn_blocks(events)
    return [
        block
        for block in blocks
        if not (
            isinstance(block["user"].get("context"), dict)
            and block["user"]["context"].get("self_check")
        )
    ]


def eligible_blocks(root, owner, session_id):
    result = []
    for block in candidates(root, owner, session_id):
        ends = [e for e in block["events"] if e["kind"] == "turn/end"]
        if not ends or ends[-1].get("interrupted") or ends[-1].get("empty"):
            continue
        if not str(block["user"].get("text", "")).strip():
            continue
        if not any(
            e["kind"] == "assistant/message"
            and e.get("phase") != "working"
            and str(e.get("text", "")).strip()
            for e in block["events"]
        ):
            continue
        result.append(block)
    return result


def freeze(root, owner, sid, blueprint, secrets=()):
    blocks = eligible_blocks(root, owner, sid)
    if not blocks:
        fail("尚无可核对的完整学习内容，请先围绕当前方法交流。", "insufficient_evidence", 409)
    value = study_sources.snapshot(root, owner, sid)
    starts = {block["user"].get("seq") for block in blocks}
    units = [
        u
        for u in value["units"]
        if u.get("turn_start_seq") in starts
        and u.get("turn_status") == "completed"
        and not u.get("superseded_by")
    ]
    turns = sorted({u["turn"] for u in units if u["kind"] == "user/message"})
    fragments = []
    for unit in units:
        if unit["kind"] not in ("user/message", "assistant/message"):
            continue
        for fragment in study_sources.model_unit(unit)["fragments"]:
            if any(secret and secret in fragment["text"] for secret in secrets) or re.search(
                r"(?i)(bearer\s+\S{8,}|\bsk-[a-z0-9_-]{12,}|(?:api[_ -]?key|password|密码)\s*[:=]\s*\S{6,})",
                fragment["text"],
            ):
                continue
            fragments.append(
                {
                    "id": unit["unit_id"] + ":" + fragment["evidence_id"],
                    "text": fragment["text"],
                    "turn": unit["turn"],
                    "kind": unit["kind"],
                    "event_ref": unit["event_ref"],
                    "experiment_id": unit.get("experiment_id"),
                    "version": unit.get("version"),
                    "evidence_quality": unit.get("evidence_quality", "partial"),
                }
            )
    words = set(
        re.findall(
            r"[A-Za-z_]{3,}|[\u4e00-\u9fff]{2,4}",
            blueprint["label"] + " " + " ".join(p["expected"] for p in blueprint["points"]),
        )
    )

    def rank(item):
        return sum(word in item["text"] for word in words) + (
            3 if blueprint["method_id"] in item["text"] else 0
        )

    selected = {}
    for turn in turns:
        available = [
            f
            for f in fragments
            if f["turn"] == turn and f["kind"] in ("user/message", "assistant/message")
        ]
        for kind in ("user/message", "assistant/message"):
            group = [f for f in available if f["kind"] == kind]
            if group:
                item = max(group, key=rank)
                selected[item["id"]] = item
    ordered = sorted(fragments, key=lambda f: (rank(f), f["turn"]), reverse=True)
    if len(selected) > 60:
        pairs = defaultdict(list)
        for f in selected.values():
            pairs[f["turn"]].append(f)
        ordered_turns = sorted(pairs, key=lambda t: max(rank(f) for f in pairs[t]), reverse=True)
        chosen = set(ordered_turns[:20] + turns[:: max(1, len(turns) // 10)][:10])
        selected = {f["id"]: f for t in chosen for f in pairs[t]}
    for item in ordered:
        if len(selected) >= 72:
            break
        selected.setdefault(item["id"], item)
    evidence = sorted(selected.values(), key=lambda f: (f["turn"], f["id"]))
    candidate_turns = sorted({f["turn"] for f in evidence if f["kind"] == "user/message"})
    if not candidate_turns:
        fail("没有可核对的学习原文，请补充当前方法的学习内容。", "insufficient_evidence", 409)
    scanned = study_sources.public_snapshot(value)
    return {
        "snapshot": scanned,
        "candidate_turns": candidate_turns,
        "candidate_count": len(blocks),
        "evidence": evidence,
        "blueprint": copy.deepcopy(blueprint),
        "scope_note": f"完整扫描{len(blocks)}轮候选交流；本卷使用{len(evidence)}段已保存原文。",
        "selection_partial": len(evidence) < len(fragments),
    }


def text(value, maximum=2000, empty=False):
    if not isinstance(value, str) or len(value) > maximum or (not empty and not value.strip()):
        fail("模型文字为空或超出长度。", "invalid_model_response")
    return value


def validate_question(q, index, frozen, valid):
    validate(q, QUESTION)
    from engine.learner_text import INTERNAL_TRIVIA, private_content

    visible = [q["prompt"], q["explanation"], q["unique_answer_reason"]]
    visible += [option["text"] for option in q["options"]]
    visible += [item["text"] for item in q["rubric"]]
    if any(private_content(item) or INTERNAL_TRIVIA.search(item) for item in visible):
        fail(
            "题目含学习者不可获取的内部代码或隐藏默认行为；请用中文方法名和明确统计情境重写题干、选项、解析及评分要点。",
            "invalid_model_response",
        )
    points = {p["id"]: p for p in frozen["blueprint"]["points"]}
    evidence = {e["id"]: e for e in frozen["evidence"]}
    if (
        q["id"] != f"q{index + 1}"
        or q["type"] != ["true_false", "true_false", "single", "single", "short"][index]
    ):
        fail("试卷题型或顺序无效。", "invalid_model_response")
    text(q["prompt"], 1800)
    if len(q["point_ids"]) != len(set(q["point_ids"])) or not set(q["point_ids"]) <= set(points):
        fail("题目超出会话总结的数学范围。", "invalid_model_response")
    lesson_quote = text(q["lesson_quote"], 600)
    if len(lesson_quote) < 8 or not any(
        lesson_quote in points[p]["expected"] for p in q["point_ids"]
    ):
        fail("题目缺少会话总结中的数学依据。", "invalid_model_response")
    for ref in q["evidence"]:
        item = evidence.get(ref["id"])
        quote = text(ref["quote"], 600)
        if not item or len(quote) < 6 or quote not in item["text"] or item["turn"] not in valid:
            fail("题目原文依据无法核对。", "invalid_model_response")
    if q["basis_kind"] == "experiment":
        fail("本卷只考数学原理和定义，不使用实验数据题。", "invalid_model_response")
    if q["basis_kind"] == "example" and "教学示例" not in q["prompt"]:
        fail("教学例子未明确标注。", "invalid_model_response")
    text(q["explanation"], 2400)
    text(q["unique_answer_reason"], 1000)
    if index < 2:
        if q["options"] or q["answer"] not in ("true", "false") or q["rubric"]:
            fail("判断题格式无效。", "invalid_model_response")
    elif index < 4:
        if (
            [o["id"] for o in q["options"]] != list("ABCD")
            or q["answer"] not in list("ABCD")
            or q["rubric"]
        ):
            fail("单选题选项或答案无效。", "invalid_model_response")
        choices = [text(o["text"], 800).strip() for o in q["options"]]
        if len(set(choices)) != 4:
            fail("单选选项不能重复。", "invalid_model_response")
    else:
        rubric = q["rubric"]
        if (
            q["answer"]
            or q["options"]
            or not 2 <= len(rubric) <= 4
            or sum(r["points"] for r in rubric) != 40
        ):
            fail("简答题评分权重无效。", "invalid_model_response")
        if [r["id"] for r in rubric] != [f"r{i + 1}" for i in range(len(rubric))] or any(
            r["points"] % 2 for r in rubric
        ):
            fail("简答评分要点编号或分值无效。", "invalid_model_response")
        for r in rubric:
            text(r["text"], 600)


def prepare(value, frozen, previous=()):
    validate(value, PREPARE)
    text(value["reason"], 1200)
    for item in value["missing_points"] + value["advice"]:
        text(item, 500)
    valid = value["valid_turns"]
    if len(valid) != len(set(valid)) or not set(valid) <= set(frozen["candidate_turns"]):
        fail("模型引用了无效学习轮次。", "invalid_model_response")
    if not value["ready"]:
        if value["questions"]:
            fail("内容不足时不能返回试卷。", "invalid_model_response")
        return value
    if not valid or len(value["questions"]) != 5:
        fail("缺少有效学习依据或题数不符合要求。", "invalid_model_response")
    for index, q in enumerate(value["questions"]):
        validate_question(q, index, frozen, valid)
    self_check_quality.check(value["questions"], previous)
    return value


def answers(value, questions):
    if not isinstance(value, dict) or set(value) != {q["id"] for q in questions}:
        fail("请完成全部五题。", "invalid_answers")
    for q in questions:
        answer = value[q["id"]]
        if q["type"] == "short":
            if not isinstance(answer, str) or not answer.strip() or len(answer) > 1500:
                fail("简答内容为空或超出长度。", "invalid_answers")
        elif answer not in (["true", "false"] if q["type"] == "true_false" else list("ABCD")):
            fail("题目答案无效。", "invalid_answers")
    return copy.deepcopy(value)


def grade(value, attempt):
    value = self_check_protocol.grade(value, attempt)
    validate(value, GRADE)
    question = attempt["paper"]["questions"][-1]
    answer = attempt["submitted"]["q5"]
    rubric = {r["id"]: r for r in question["rubric"]}
    if len(value["evaluations"]) != len(rubric) or {r["id"] for r in value["evaluations"]} != set(
        rubric
    ):
        fail("简答评价缺少或重复评分要点。", "invalid_model_response")
    short = 0
    for evaluation in value["evaluations"]:
        quote = text(evaluation["evidence"], 1500, empty=True)
        text(evaluation["reason"], 1200)
        if evaluation["level"] != "missing" and (not quote.strip() or quote not in answer):
            fail("简答评价未引用真实作答。", "invalid_model_response")
        evaluation["points"] = (
            rubric[evaluation["id"]]["points"]
            * {"met": 1, "partial": 0.5, "missing": 0}[evaluation["level"]]
        )
        short += evaluation["points"]
    text(value["feedback"], 2000)
    for advice in value["advice"]:
        text(advice, 600)
    if not set(value["misconceptions"]) <= set(question["point_ids"]):
        fail("误区评价超出本题范围。", "invalid_model_response")
    objective = []
    for q in attempt["paper"]["questions"][:4]:
        correct = attempt["submitted"][q["id"]] == q["answer"]
        objective.append(
            {
                "id": q["id"],
                "correct": correct,
                "points": 15 if correct else 0,
                "answer": q["answer"],
                "explanation": q["explanation"],
            }
        )
    total = sum(q["points"] for q in objective) + short
    return {
        "objective": objective,
        "short": value,
        "short_points": short,
        "total": total,
        "passed": total >= 80 and short >= 24,
        "scope": "仅代表本次已测的学习范围，不等同于完整掌握整个方法。",
    }
