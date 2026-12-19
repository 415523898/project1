from agent.chat.turn_events import check_cancelled, mask
from agent.providers import provider
from config import REASONING_COMMIT_CHARS, REASONING_DISPLAY_CHARS


def token(session, emit, text):
    check_cancelled(session)
    masked = mask(text, session.request.key)
    if masked:
        session.message_text += masked
        session.answer += masked
        emit({"type": "token", "text": masked, "step": session.steps})


def stream_model(session, payload, emit, commit):
    session.phase = "connecting"
    session.provider_message = None
    session.message_text = ""
    session.message_saved = False
    session.reasoning_text = ""
    target = session.request.target
    thinking_retry = False

    def on_reasoning(text):
        check_cancelled(session)
        masked = mask(text, session.request.key)
        if not masked:
            return
        if len(session.reasoning_text) >= REASONING_DISPLAY_CHARS:
            return
        room = REASONING_DISPLAY_CHARS - len(session.reasoning_text)
        visible = masked[:room]
        session.reasoning_text += visible
        emit({"type": "reasoning", "text": visible, "step": session.steps})

    def retry(event):
        check_cancelled(session)
        session.phase = "connecting"
        emit({"type": "retry", "step": session.steps, **event})

    def on_activity(phase):
        check_cancelled(session)
        if session.phase != phase:
            session.phase = phase
            emit({"type": "model_status", "phase": phase, "step": session.steps})

    while True:
        with provider.request_scope(
            cancelled=session.cancelled,
            check_cancelled=lambda: check_cancelled(session),
            on_retry=retry,
            on_activity=on_activity,
            on_message=lambda message: setattr(session, "provider_message", message),
            conversation=session.request.figure_scope,
            step=session.steps,
            phase="continuation" if session.calls else "initial",
        ):
            try:
                answer, calls, usage, model, finished = provider.stream(
                    target,
                    session.request.key,
                    payload,
                    lambda text: token(session, emit, text),
                    on_reasoning,
                )
                break
            except provider.ProviderError as error:
                if error.code != "output_limit" or thinking_retry or session.message_text.strip():
                    raise
                lowered = _thinking_disabled(target)
                if lowered is None:
                    raise
                thinking_retry = True
                target = lowered
                session.phase = "connecting"
                emit(
                    {
                        "type": "retry",
                        "step": session.steps,
                        "reason": "thinking_budget",
                        "message": "上一步输出预算全部用在思考上，已关闭本步思考重试。",
                    }
                )
    check_cancelled(session)
    if session.reasoning_text:
        commit(
            session,
            "assistant/reasoning",
            {"text": session.reasoning_text[:REASONING_COMMIT_CHARS], "step": session.steps},
        )
    if calls and payload.get("tool_choice") == "none":
        raise provider.ProviderError(
            "模型在收尾阶段仍请求工具，本步工具未执行，不能视为完成。",
            code="unexpected_tool_call",
        )
    accepted = mask(answer or "", session.request.key)
    if not accepted.startswith(session.message_text):
        discard_message(session, emit)
    token(session, emit, accepted[len(session.message_text) :])
    return answer, calls, usage, model, finished


def discard_message(session, emit):
    if not session.message_text:
        return
    session.answer = session.answer[: -len(session.message_text)]
    emit({"type": "message_reset", "step": session.steps})
    session.message_text = ""


def _thinking_disabled(target):
    options = dict(getattr(target, "options", None) or {})
    effort = options.get("effort")
    if not options or effort in (None, "off"):
        return None
    options["effort"] = "off"
    return provider.provider_options.Target(str(target), options)


def provider_usage(first, second):
    if not first:
        return second
    if not second:
        return first
    return {
        name: first.get(name, 0) + second.get(name, 0)
        for name in ("prompt_tokens", "completion_tokens", "total_tokens")
        if name in first or name in second
    }
