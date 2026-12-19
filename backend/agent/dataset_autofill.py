import json
import re

from prompts.experiment import DATASET_AUTOFILL as SYSTEM

from agent.providers import provider
from config import DATASET_AUTOFILL_OUTPUT_TOKENS, MODEL_STRUCTURED_TEMPERATURE
from engine import account_datasets, dataset_selection

INVALID = "模型未返回有效的字段配置，请点击 AI 帮填重试，或手动填写。"


def context(root, owner, file_id, project):
    record = account_datasets.summary(root, owner, file_id)
    evidence = dataset_selection.inspect(project, record["dataset"], (root, owner))
    evidence["head"] = [
        [value[:160] if isinstance(value, str) else value for value in row]
        for row in evidence["head"][:5]
    ]
    evidence["sample_note"] = (
        "统计来自全表；head 仅前5行，文本单元格最多160字符，不能据此断言完整业务含义。"
    )
    return evidence


def validate(answer, evidence):
    if not isinstance(answer, str) or len(answer) > 16000:
        raise ValueError("需要 JSON 对象。")
    text = answer.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.I)
        text = re.sub(r"\s*```$", "", text)
    try:
        value = json.loads(text)
    except ValueError as error:
        raise ValueError("需要合法 JSON 对象。") from error
    if (
        not isinstance(value, dict)
        or not {"task", "target", "time", "group", "reason"} <= value.keys()
    ):
        raise ValueError("需要 task、target、time、group、reason 五个字段。")
    task = value["task"]
    if not isinstance(task, str) or task not in account_datasets.TASKS:
        raise ValueError("task 只能是 classification、regression 或 clustering。")
    roles = {}
    for key in ("target", "time", "group"):
        name = value[key]
        if name is not None and (not isinstance(name, str) or name not in evidence["column_names"]):
            raise ValueError(f"{key} 必须是数据中真实存在的完整列名或 null。")
        roles[key] = name
    names = [name for name in roles.values() if name is not None]
    if len(names) != len(set(names)):
        raise ValueError("目标、时间和分组需要选择不同的列。")
    if (task == "clustering") != (roles["target"] is None):
        raise ValueError("分类/回归必须指定目标，无目标分析必须令 target=null。")
    if task == "regression" and evidence["dtypes"].get(roles["target"]) != "number":
        raise ValueError("回归目标必须为数值列。")
    reason = value["reason"]
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError("请简要说明选择依据和不确定性。")
    return {"task": task, **roles, "reason": reason.strip()[:600]}


def suggest(root, owner, file_id, project, settings):
    evidence = context(root, owner, file_id, project)
    target, key, model = settings
    messages = [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": json.dumps(evidence, ensure_ascii=False, allow_nan=False)},
    ]
    usage = {}
    for attempt in range(2):
        reply = provider.parse_message(
            provider.call(
                target,
                key,
                {
                    "model": model,
                    "temperature": MODEL_STRUCTURED_TEMPERATURE,
                    "max_tokens": DATASET_AUTOFILL_OUTPUT_TOKENS,
                    "stream": False,
                    "messages": messages,
                },
            )
        )
        for name, count in (reply.get("usage") or {}).items():
            if isinstance(count, int) and not isinstance(count, bool):
                usage[name] = usage.get(name, 0) + count
        answer = (reply.get("answer") or "").replace(key, "[已隐藏]")
        try:
            result = validate(answer, evidence)
            return {
                "id": file_id,
                **result,
                "model": reply.get("model") or model,
                "usage": usage or None,
            }
        except ValueError as error:
            if attempt:
                raise ValueError(INVALID) from error
            messages.append(
                {
                    "role": "user",
                    "content": "上次配置未通过校验："
                    + str(error)
                    + "请重新根据原始证据只输出规定 JSON。",
                }
            )
    raise ValueError(INVALID)
