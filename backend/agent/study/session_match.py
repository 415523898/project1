import json

from prompts.learning import SESSION_MATCH as SYSTEM

from agent import eventlog
from agent.providers import provider
from agent.study import learning_exploration, study_binding, study_model
from engine import catalog


def compact(text):
    return " ".join(str(text or "").split())


def parse_answer(reply):
    answer = provider.parse_message(reply)["answer"].strip()
    if answer.startswith("```") and answer.endswith("```"):
        answer = answer.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
    try:
        value = json.loads(answer)
    except ValueError:
        raise ValueError("方法匹配未返回有效结果，请重试。") from None
    if not isinstance(value, dict):
        raise ValueError("方法匹配结果格式无效。")
    return value, answer


def match(root, owner, session, settings):
    current = study_binding.public(root, owner, session)
    if current:
        return {"binding": current, "matched": True, "existing": True}
    log = eventlog.Store(root, owner).log(session)
    events = log.events()
    rounds = learning_exploration.completed_rounds(events)
    if not rounds:
        raise ValueError("请先完成至少一轮学习对话，再匹配方法。")
    lock = learning_exploration.locks(learning_exploration.state_path(root, owner, session))[1]
    if not lock.acquire(blocking=False):
        raise ValueError("正在匹配本会话的方法，请稍候。")
    try:
        current = study_binding.public(root, owner, session)
        if current:
            return {"binding": current, "matched": True, "existing": True}
        sample = [
            {"question": turn["question"][:1800], "answer": turn["answer"][:8000]}
            for turn in rounds[-3:]
        ]
        sources = [
            compact(turn["question"]) + " " + compact(turn["answer"]) for turn in rounds[-3:]
        ]
        target, key, model = settings
        request = {"model": model, "stream": False, **study_model.options(model, 1024)}
        messages = [
            {"role": "system", "content": SYSTEM},
            {
                "role": "user",
                "content": json.dumps(
                    {
                        "conversation": sample,
                        "methods": [
                            {"id": item["id"], "name": catalog.label_of(item["id"])}
                            for item in catalog.CATALOG
                        ],
                    },
                    ensure_ascii=False,
                ),
            },
        ]
        problem = ""
        for attempt in range(2):
            value, answer = parse_answer(
                provider.call(target, key, {**request, "messages": messages})
            )
            if value.get("relevant") is False:
                return {
                    "matched": False,
                    "binding": None,
                    "related": False,
                    "reason": str(
                        value.get("reason") or "这段会话与参考路线的方法无关，未建立绑定。"
                    )[:300],
                }
            method = value.get("method_id")
            if method is None:
                return {
                    "matched": False,
                    "binding": None,
                    "reason": str(value.get("reason") or "请明确希望学习的方法或想解决的问题。")[
                        :300
                    ],
                }
            if not isinstance(method, str) or method not in catalog.BY_ID:
                raise ValueError("匹配方法不在方法库中，未生成卡片。")
            summary, evidence = value.get("summary"), value.get("evidence")
            quote = compact(evidence)
            if not isinstance(summary, str) or not 1 <= len(summary.strip()) <= 60:
                problem = "学习小结需要是1–60字的概况。"
            elif (
                not isinstance(evidence, str)
                or not 2 <= len(quote) <= 400
                or not any(quote in source for source in sources)
            ):
                problem = "evidence 不是输入会话中的连续原文片段。"
            else:
                break
            if attempt:
                raise ValueError(f"{problem}未生成卡片。")
            messages += [
                {"role": "assistant", "content": answer},
                {
                    "role": "user",
                    "content": f"上一次结果未通过校验：{problem}请重新输出同样的 JSON，evidence 直接复制输入会话里的一段连续原文，不要改写、概括或添加省略号。",
                },
            ]
        from agent.study.study_session import _validate_card

        _validate_card(
            {"method_id": method, "summary": summary.strip()},
            "\n".join(item[field] for item in sample for field in ("question", "answer")),
            method_ids=[method],
        )
        binding = study_binding.confirm(
            root,
            owner,
            session,
            method,
            summary=summary.strip(),
            expected_event_id=events[-1]["id"],
        )
        return {
            "matched": True,
            "binding": binding,
            "method": {"id": method, "name": catalog.label_of(method)},
        }
    finally:
        lock.release()
