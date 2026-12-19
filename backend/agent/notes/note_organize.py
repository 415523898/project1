from prompts.notes import ORGANIZE as SYSTEM

from agent.notes.note_document import NoteError, check_text
from agent.providers import provider
from agent.study import study_model
from config import NOTE_ORGANIZE_INPUT_CHARS, NOTE_ORGANIZE_OUTPUT_TOKENS


def stream(title, markdown, settings, emit):
    target, key, model = settings
    title = check_text(title, 200).strip()
    body = check_text(markdown, NOTE_ORGANIZE_INPUT_CHARS).strip()
    if not body:
        raise NoteError("笔记正文为空，无法整理。")
    sample = f"笔记标题：{title or '未命名笔记'}\n\n{body}"

    def token(value):
        text = str(value)
        if key:
            text = text.replace(key, "[已隐藏]")
        if text:
            emit({"type": "token", "text": text})

    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": sample},
        ],
        **study_model.options(model, NOTE_ORGANIZE_OUTPUT_TOKENS),
        "stream": True,
    }
    answer, calls, _, actual, _ = provider.stream(target, key, payload, token)
    if calls:
        raise provider.ProviderError("模型返回了工具调用，整理未完成。", code="unexpected_tool")
    if not str(answer or "").strip():
        raise provider.ProviderError("模型没有返回整理结果。", code="empty_response")
    return actual or model
