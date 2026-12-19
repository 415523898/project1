import json

from prompts.assessment import SUMMARY as SYSTEM

from agent.providers import provider
from agent.study import self_check_contract as contract
from agent.study import study_model


def rounds(root, owner, session, limit=8):
    blocks = contract.eligible_blocks(root, owner, session)
    material = []
    for block in blocks[-limit:]:
        question = " ".join(str(block["user"].get("text") or "").split())[:1500]
        messages = [
            item
            for item in block["events"]
            if item["kind"] == "assistant/message"
            and item.get("phase") != "working"
            and str(item.get("text") or "").strip()
        ]
        final = [item for item in messages if item.get("phase") == "final"] or messages
        answer = "\n".join(str(item["text"]) for item in final)[-5000:]
        if question and answer.strip():
            material.append({"question": question, "answer": answer})
    return material


def _text(value, limit):
    if not isinstance(value, str):
        return ""
    return " ".join(value.split())[:limit]


def parse(answer):
    answer = str(answer or "").strip()
    if answer.startswith("```") and answer.endswith("```"):
        answer = answer.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
    start, end = answer.find("{"), answer.rfind("}")
    try:
        value = json.loads(answer[start : end + 1])
    except ValueError:
        raise ValueError("会话总结没有返回有效内容，请重试。") from None
    if not isinstance(value, dict):
        raise ValueError("会话总结格式无效，请重试。")
    summary = _text(value.get("summary"), 800)
    points = []
    raw = value.get("points")
    if isinstance(raw, list):
        for item in raw[:5]:
            if not isinstance(item, dict):
                continue
            title, body = _text(item.get("title"), 40), _text(item.get("body"), 500)
            if title and len(body) >= 8:
                points.append({"title": title, "body": body})
    if not summary:
        raise ValueError("会话总结为空，请重试。")
    return {"summary": summary, "points": points}


def generate(target, key, model, label, material):
    request = {
        "model": model,
        "messages": [
            {"role": "system", "content": SYSTEM},
            {
                "role": "user",
                "content": json.dumps({"method": label, "turns": material}, ensure_ascii=False),
            },
        ],
        "stream": False,
        **study_model.options(model, 4096),
    }
    parsed = provider.parse_message(provider.call(target, key, request))
    result = parse(parsed["answer"])
    if not result["points"]:
        raise ValueError("本会话还没有足够的数学原理或定义可供自测，请先补充学习。")
    result["usage"] = parsed.get("usage") or {}
    return result


def blueprint(method_id, label, summary, points):
    title = (label + " · 自测") if label else "本会话 · 自测"
    return {
        "method_id": method_id,
        "label": title,
        "version": 1,
        "lesson_version": 0,
        "implementation": "",
        "variant": "",
        "sources": [],
        "summary": summary,
        "points": [
            {
                "id": "math:" + str(index + 1),
                "dimension": "principle" + str(index + 1),
                "title": item["title"],
                "expected": item["body"],
                "implementation": "",
            }
            for index, item in enumerate(points)
        ],
    }


def placeholder(method_id):
    from engine import catalog

    label = catalog.label_of(method_id) if method_id else "本会话"
    return {
        "method_id": method_id,
        "label": label,
        "version": 1,
        "lesson_version": 0,
        "implementation": "",
        "variant": "",
        "sources": [],
        "summary": "",
        "points": [
            {
                "id": "math:0",
                "dimension": "pending",
                "title": "本会话的数学内容",
                "expected": "本会话的数学原理与定义。",
                "implementation": "",
            }
        ],
    }
