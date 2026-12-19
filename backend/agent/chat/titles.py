from prompts.chat import TITLE as SYSTEM

from agent.providers import provider
from agent.study import study_model
from config import (
    TITLES_MAX_SAMPLE as MAX_SAMPLE,
)
from config import (
    TITLES_MAX_TITLE as MAX_TITLE,
)


def opening(events, limit=MAX_SAMPLE):
    from agent import eventlog

    for block in eventlog.turn_blocks(eventlog.active_events(events or [])):
        end = next((item for item in reversed(block["events"]) if item["kind"] == "turn/end"), None)
        if not end or end.get("interrupted"):
            continue
        messages = [
            item
            for item in block["events"]
            if item["kind"] == "assistant/message"
            and item.get("phase") != "working"
            and item.get("text", "").strip()
        ]
        final = [item for item in messages if item.get("phase") == "final"]
        answer = " ".join(str(item["text"]) for item in (final or messages))
        question = " ".join(str(block["user"].get("text") or "").split())
        if question and answer.strip():
            return (
                question[: limit // 3] + "\n" + " ".join(answer.split())[: limit - limit // 3 - 1]
            )[:limit]
    return ""


def eligible(record):
    return record.get("title_source") in {"fallback", "branch"}


def name_once(handle, session_id, settings):
    from agent import eventlog

    log = handle.log(session_id)
    lock = eventlog.lock_for(str(log.path) + ":title")[0]
    with lock:
        record = handle.get(session_id)
        if not eligible(record):
            return record
        sample = opening(record["events"])
        if not sample:
            raise ValueError("请先完成一轮问答，再生成会话标题。")
        latest = next(
            (item["id"] for item in reversed(log.events()) if item["kind"] == "session/title"), None
        )
        title = suggest(*settings, sample)
        if not title:
            raise ValueError("模型没有给出标题。")

        def unchanged(events):
            current = next(
                (item["id"] for item in reversed(events) if item["kind"] == "session/title"), None
            )
            return log.exists() and current == latest and opening(events) == sample

        log.append("session/title", {"text": title, "source": "ai"}, condition=unchanged)
        return handle.get(session_id)


def clean(value):
    text = " ".join(str(value or "").split()).strip()
    text = text.strip("\"'“”‘’《》「」【】")
    for prefix in ("标题：", "标题:", "名字：", "名字:"):
        if text.startswith(prefix):
            text = text[len(prefix) :].strip()
    return text.rstrip("。.!！")[:MAX_TITLE]


def settings(payload):
    if not isinstance(payload, dict):
        raise ValueError("请求格式无效。")
    key = provider.provider_options.request_key(payload.get("api_key"))
    model = payload.get("model")
    if not isinstance(model, str) or not model.strip() or len(model) > 200:
        raise ValueError("请填写模型名。")
    base_url = payload.get("base_url")
    target = provider.endpoint(base_url.strip() if isinstance(base_url, str) else "", payload)
    return target, key.strip(), model.strip()


def suggest(target, key, model, sample, tokens=512):
    payload = {
        "model": model,
        "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": sample}],
        **study_model.options(model, tokens),
        "stream": False,
    }
    return clean(provider.parse_message(provider.call(target, key, payload))["answer"])
