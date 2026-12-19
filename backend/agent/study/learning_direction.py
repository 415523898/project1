from engine import catalog

NAME = "report_learning_direction"
TOOL = {
    "type": "function",
    "function": {
        "name": NAME,
        "description": "记录主对话判断的学习方向，供顶部绑定或新会话建议使用；不自动绑定。",
        "parameters": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "intent": {"type": "string", "enum": ["learn", "related", "unsure"]},
                "method_id": {"type": ["string", "null"], "enum": [None, *sorted(catalog.BY_ID)]},
                "evidence": {
                    "type": "string",
                    "description": "最新用户问题中的原文；不确定时留空。",
                },
            },
            "required": ["intent", "method_id", "evidence"],
        },
    },
}


def validate(value, question):
    if not isinstance(value, dict) or set(value) != {"intent", "method_id", "evidence"}:
        raise ValueError("学习方向参数无效。")
    intent, method, evidence = value["intent"], value["method_id"], value["evidence"]
    if intent not in ("learn", "related", "unsure") or not isinstance(evidence, str):
        raise ValueError("学习意图或原文依据无效。")
    if method is not None and (not isinstance(method, str) or method not in catalog.BY_ID):
        raise ValueError("请使用方法库中的真实方法标识。")
    evidence = evidence.strip()
    if intent == "learn" and (not method or len(evidence) < 2 or evidence not in question):
        raise ValueError("明确学习方向必须引用最新用户问题的原文依据。")
    return {"intent": intent, "method_id": method, "evidence": evidence}
