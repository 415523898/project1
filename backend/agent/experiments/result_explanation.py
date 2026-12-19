import hashlib
import json
import math
import re
import threading
from collections import OrderedDict
from pathlib import Path

from prompts import experiment

from agent import eventlog
from agent.experiments import result_evidence
from agent.providers import provider
from config import (
    RESULT_EXPLANATION_MAX_ATTEMPTS as MAX_ATTEMPTS,
)
from config import (
    RESULT_EXPLANATION_MAX_CACHE as MAX_CACHE,
)
from config import (
    RESULT_EXPLANATION_MAX_LENGTH as MAX_LENGTH,
)
from config import (
    RESULT_EXPLANATION_MIN_LENGTH as MIN_LENGTH,
)
from config import (
    RESULT_EXPLANATION_OUTPUT_TOKENS,
    RESULT_EXPLANATION_RETRY_OUTPUT_TOKENS,
    RESULT_EXPLANATION_TEMPERATURE,
)
from engine import catalog

_guard = threading.Lock()
_locks = {}
_cache = OrderedDict()
FORMAT_ERROR = "模型未按要求返回解读，请点击重新解读。"
EVIDENCE_ERROR = "模型结果说明未通过证据核对，请点击重新解读。"
_file_locks = {}


def fingerprint(value):
    sample = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(sample.encode("utf-8")).hexdigest()


def _path(root, owner, session):
    return Path(root) / owner / "result-explanations" / (session + ".json")


def _file_lock(path):
    with _guard:
        return _file_locks.setdefault(str(path), threading.Lock())


def _read(path):
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def saved(root, owner, session, value):
    path = _path(root, owner, session)
    with _file_lock(path):
        values = _read(path)
        candidates = [value]
        data = value.get("data")
        if isinstance(data, dict) and "column_metadata" in data:
            candidates.append(
                {**value, "data": {k: v for k, v in data.items() if k != "column_metadata"}}
            )
        result = None
        for candidate in candidates:
            result = values.get(fingerprint(candidate))
            if result is None and value.get("evaluation_scope") in (
                None,
                value["metrics"].get("evaluation_scope"),
            ):
                legacy = {
                    k: v for k, v in candidate.items() if k not in ("kind", "evaluation_scope")
                }
                result = values.get(fingerprint(legacy))
            if result is not None:
                break
    if not isinstance(result, dict) or not isinstance(result.get("text"), str):
        return None
    return {**result, "cached": True}


def _save(root, owner, session, result):
    path = _path(root, owner, session)
    with _file_lock(path):
        if not eventlog.SessionLog(root, owner, session).exists():
            raise ValueError("会话已删除，解读未保存。")
        values = _read(path)
        values[result["fingerprint"]] = result
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        try:
            temporary.write_text(json.dumps(values, ensure_ascii=False), encoding="utf-8")
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def explanation_length(text):
    return len(re.sub(r"\s", "", text))


def _answer(response, secret):
    text = response.get("answer", "").strip().replace(secret, "[已隐藏]")
    text = re.sub(
        r"\*\*(.*?)\*\*|__(.*?)__|`([^`]+)`",
        lambda match: next(value for value in match.groups() if value is not None),
        text,
        flags=re.S,
    )
    return re.sub(r"\s+", " ", text).strip()


def _usage(responses):
    usages = [
        response.get("usage") for response in responses if isinstance(response.get("usage"), dict)
    ]
    if not usages:
        return None
    result = dict(usages[-1])
    for field in ("prompt_tokens", "completion_tokens", "total_tokens"):
        values = [usage[field] for usage in usages if isinstance(usage.get(field), (int, float))]
        if values:
            result[field] = sum(values)
    return result


def compact(value, depth=0):
    if depth > 6:
        return None
    if isinstance(value, str):
        return value[:1000]
    if value is None or type(value) is bool or type(value) is int:
        return value
    if type(value) is float:
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {
            str(key)[:120]: compact(item, depth + 1)
            for key, item in list(value.items())[:80]
            if str(key).lower() not in ("api_key", "authorization", "password", "notes")
        }
    if isinstance(value, list):
        return [compact(item, depth + 1) for item in value[:40]]
    return None


def context(payload):
    method = payload.get("method")
    if not isinstance(method, str) or not method.strip() or len(method) > 160:
        raise ValueError("实验方法无效。")
    metrics, tables = payload.get("metrics"), payload.get("tables")
    if not isinstance(metrics, dict) or not isinstance(tables, list):
        raise ValueError("实验指标或结果表格式无效。")
    entry = catalog.BY_ID.get(method, {})
    table_samples = []
    for table in tables[:8]:
        if not isinstance(table, dict):
            continue
        sample = compact(table)
        if isinstance(sample.get("rows"), list):
            sample["rows"] = sample["rows"][:12]
        table_samples.append(sample)
    value = {
        "method": method,
        "name": entry.get("label") or str(payload.get("label") or method)[:160],
        "purpose": entry.get("note") or "",
        "kind": entry.get("kind") or "",
        "metrics": compact(metrics),
        "tables": table_samples,
        **{
            field: compact(payload.get(field))
            for field in (
                "params",
                "data",
                "split",
                "evaluation_scope",
                "source",
                "warnings",
                "figures",
            )
        },
    }
    if value["evaluation_scope"] is None:
        value["evaluation_scope"] = compact(metrics.get("evaluation_scope"))
    if len(json.dumps(value, ensure_ascii=False)) > 60000:
        raise ValueError("实验结果过大，请减少结果表内容后再解读。")
    return value


def explain(owner, session, settings, value, force=False, root=None):
    target, key, model = settings
    sample = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    identity = fingerprint(value)
    inference = result_evidence.inference_state(value)
    system = experiment.explanation_prompt(value, inference)
    cache_key = (
        owner,
        session,
        target,
        model,
        hashlib.sha256(system.encode("utf-8")).hexdigest() + identity,
    )
    with _guard:
        lock = _locks.setdefault(cache_key, threading.Lock())
    with lock:
        with _guard:
            cached = _cache.get(cache_key)
            if cached and not force:
                _cache.move_to_end(cache_key)
                return {**cached, "cached": True}
        if root is not None and not force:
            previous = saved(root, owner, session, value)
            if previous:
                return previous
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": sample},
        ]
        responses = []

        def generate(attempt):
            response = provider.parse_message(
                provider.call(
                    target,
                    key,
                    {
                        "model": model,
                        "temperature": RESULT_EXPLANATION_TEMPERATURE,
                        "max_tokens": RESULT_EXPLANATION_RETRY_OUTPUT_TOKENS
                        if attempt
                        else RESULT_EXPLANATION_OUTPUT_TOKENS,
                        "stream": False,
                        "messages": [dict(message) for message in messages],
                    },
                )
            )
            responses.append(response)
            return _answer(response, key)

        for attempt in range(MAX_ATTEMPTS):
            answer = generate(attempt)
            size = explanation_length(answer)
            problems = result_evidence.inference_violations(answer, inference)
            if MIN_LENGTH <= size <= MAX_LENGTH and not problems:
                break
            correction = experiment.correction(size, problems)
            messages = [
                {"role": "system", "content": system},
                {"role": "user", "content": sample},
                *([{"role": "assistant", "content": answer[:1000]}] if answer else []),
                {"role": "user", "content": correction},
            ]
        else:
            raise ValueError(EVIDENCE_ERROR if problems else FORMAT_ERROR)
        result = {
            "text": answer,
            "model": responses[-1].get("model") or model,
            "usage": _usage(responses),
            "fingerprint": identity,
        }
        if root is not None:
            _save(root, owner, session, result)
        with _guard:
            _cache[cache_key] = result
            _cache.move_to_end(cache_key)
            while len(_cache) > MAX_CACHE:
                stale, _ = _cache.popitem(last=False)
                _locks.pop(stale, None)
        return {**result, "cached": False}


def purge(owner, session, root=None):
    if root is not None:
        path = _path(root, owner, session)
        with _file_lock(path):
            path.unlink(missing_ok=True)
    with _guard:
        for key in list(_cache):
            if key[:2] == (owner, session):
                _cache.pop(key, None)
                _locks.pop(key, None)
