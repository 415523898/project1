import json

from agent.experiments import experiment_references, experiment_store, result_evidence
from config import EXPERIMENT_DETAIL_CHARS, EXPERIMENT_DETAIL_ROWS, EXPERIMENT_SUMMARY_VALUE_CHARS
from engine import datasets

NAME = "read_experiment_detail"
SECTIONS = (
    "metrics",
    "params",
    "parameters",
    "table",
    "diagnostics",
    "data",
    "split",
    "explanation",
)
TOOL = {
    "type": "function",
    "function": {
        "name": NAME,
        "description": (
            "只读可见实验或本轮新实验的一个方法。params 是实际值，parameters 是参数定义，"
            "table 需指定表名，diagnostics 为备注和警告。默认读展示版本，仅用户要求历史对照时指定其他版本。"
            "表格按 next_offset 续读，长 JSON 按 next_char_offset 续读同一页。"
        ),
        "parameters": {
            "type": "object",
            "additionalProperties": False,
            "required": ["experiment_id", "method", "section"],
            "properties": {
                "experiment_id": {"type": "string"},
                "method": {"type": "string"},
                "section": {"type": "string", "enum": list(SECTIONS)},
                "version": {"type": "integer", "minimum": 1},
                "table": {"type": "string"},
                "offset": {"type": "integer", "minimum": 0},
                "limit": {"type": "integer", "minimum": 1, "maximum": EXPERIMENT_DETAIL_ROWS},
                "char_offset": {"type": "integer", "minimum": 0},
            },
        },
    },
}


def _encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def _brief(values):
    return {
        key: value
        for key, value in (values or {}).items()
        if len(_encode(value)) <= EXPERIMENT_SUMMARY_VALUE_CHARS
    }


def _data(data):
    fields = (
        "rows",
        "columns",
        "features",
        "target",
        "task",
        "time",
        "group",
        "preprocessing_scope",
    )
    return _brief({k: data[k] for k in fields if k in data}) if isinstance(data, dict) else {}


def summary(result, order=None):
    if result.get("error") or not result.get("experiment_id"):
        return {k: v for k, v in result.items() if k != "methods_available"}
    order = experiment_references.figure_order(result) if order is None else order
    data = _data(result.get("data"))
    output = {
        key: result[key]
        for key in (
            "experiment_id",
            "experiment_number",
            "experiment_version",
            "dataset",
            "dataset_label",
            "source",
            "failures",
            "warnings",
        )
        if result.get(key)
    }
    output.update(data=data, methods={}, figure_order=order)
    for name, entry in (result.get("methods") or {}).items():
        if not isinstance(entry, dict):
            continue
        params = _brief(entry.get("params"))
        raw_split = entry.get("split") or result.get("split")
        split = _brief(raw_split)
        metrics = _brief(entry.get("metrics"))
        method = {"label": entry.get("label", name), "metrics": metrics, "params": params}
        for section, raw, brief in (
            ("params", entry.get("params"), params),
            ("metrics", entry.get("metrics"), metrics),
            ("split", raw_split, split),
        ):
            omitted = [key for key in raw or {} if key not in brief]
            if omitted:
                method["omitted_" + section] = omitted
        for key in list(metrics):
            if key in ("label", "category", "group") or (
                key in params and metrics[key] == params[key]
            ):
                del metrics[key]
            elif key.startswith("split_") and metrics[key] == split.get(key[6:]):
                del metrics[key]
        if split:
            method["split"] = split
        if result_evidence.inference_state(entry) is False:
            method["metrics"]["inference_available"] = False
        for key in ("dataset", "dataset_label", "source", "error"):
            if entry.get(key) and entry[key] != output.get(key):
                method[key] = entry[key]
        local = _data(entry.get("data"))
        if local and local != data:
            method["data"] = local
        if entry.get("tables"):
            method["tables"] = list(entry["tables"])
        if entry.get("warnings"):
            method["warnings"] = entry["warnings"]
        names = {figure.get("name") for figure in entry.get("figures") or []}
        if names:
            method["figure_numbers"] = [f["number"] for f in order if f["name"] in names]
        output["methods"][name] = method
    return output


def sidebar_payload(sidebar):
    items = []
    for item in sidebar["experiments"]:
        entry = summary(item["result"], item["figure_order"])
        entry["version_count"] = item["version_count"]
        entry["explanations_available"] = [
            k for k in item["explanations"] if k in entry.get("methods", {})
        ]
        items.append(entry)
    return _encode({"selected_id": sidebar.get("selected_id"), "experiments": items})


def visible_results(session):
    for item in (session.request.sidebar or {}).get("experiments", []):
        yield item["result"]
    for call in session.calls:
        if call["name"] == "run_ml_suite" and call["result"].get("experiment_id"):
            yield call["result"]


def _page(value, args):
    page = {}
    offset = args.get("offset", 0)
    limit = args.get("limit", EXPERIMENT_DETAIL_ROWS)
    start = args.get("char_offset", 0)
    if (
        any(type(n) is not int or n < 0 for n in (offset, limit, start))
        or not 1 <= limit <= EXPERIMENT_DETAIL_ROWS
    ):
        raise ValueError("分页参数超出范围。")
    if (
        args["section"] == "table"
        and isinstance(value, dict)
        and isinstance(value.get("rows"), list)
    ):
        rows = value["rows"]
        if offset and offset >= len(rows):
            raise ValueError("已超出保存的表格行数。")
        page.update(offset=offset, saved_rows=len(rows))
        value = {**value, "rows": rows[offset : offset + limit]}
        if offset + limit < len(rows):
            page["next_offset"] = offset + limit
    elif offset:
        raise ValueError("仅分行表格支持 offset。")
    raw = _encode(value)
    if start >= len(raw):
        raise ValueError("已超出详情长度。")
    if start or len(raw) > EXPERIMENT_DETAIL_CHARS:
        end = start + EXPERIMENT_DETAIL_CHARS
        page.update(char_offset=start, json_fragment=raw[start:end])
        if end < len(raw):
            page["next_char_offset"] = end
    else:
        page["value"] = value
    return page


def read(session, args):
    schema = TOOL["function"]["parameters"]
    if set(args) - schema["properties"].keys() or not all(
        isinstance(args.get(k), str) and args[k] for k in schema["required"]
    ):
        raise ValueError("请指定可见实验、方法和详情类别。")
    identifier, method, section = args["experiment_id"], args["method"], args["section"]
    current = next((r for r in visible_results(session) if r["experiment_id"] == identifier), None)
    if not current or method not in (current.get("methods") or {}):
        raise ValueError("实验或方法不在本轮可见范围内。")
    version = args.get("version", current["experiment_version"])
    if type(version) is not int or version < 1 or section not in SECTIONS:
        raise ValueError("实验版本或详情类别无效。")
    log = session.request.log
    saved = experiment_store.get(log.root, log.owner, log.session_id, identifier, version)
    result = saved["result"]
    entry = (result.get("methods") or {}).get(method)
    if not isinstance(entry, dict):
        raise ValueError("该版本没有此方法。")
    response = {
        "experiment_id": identifier,
        "experiment_number": result["experiment_number"],
        "experiment_version": version,
        "displayed_version": current["experiment_version"],
        "method": method,
        "section": section,
    }
    if section == "table":
        key = args.get("table")
        tables = entry.get("tables") or {}
        if not isinstance(key, str) or key not in tables:
            raise ValueError("请指定表名，可用表：" + "、".join(tables))
        response["table"] = key
        value = tables[key]
    elif section == "diagnostics":
        value = {k: entry.get(k, []) for k in ("notes", "warnings")}
    elif section == "explanation":
        value = (saved.get("explanations", {}).get(method) or {}).get("text")
    elif section == "data":
        source = entry if entry.get("data") else result
        value = datasets.with_metadata(source, result.get("dataset")).get("data")
    elif section == "split":
        value = entry.get("split") or result.get("split")
    else:
        value = entry.get(section)
    if value is None:
        raise ValueError("该版本没有保存这项详情。")
    return {**response, **_page(value, args)}
