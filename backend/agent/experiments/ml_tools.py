from agent import retriever
from agent.experiments import experiment_runner
from config import (
    ML_TOOLS_MAX_METHODS as MAX_METHODS,
)
from engine import catalog, dataset_selection, datasets, registry

SEARCH_TOOL = {
    "type": "function",
    "function": {
        "name": "search_ml_methods",
        "description": (
            "检索本机方法库，覆盖九大类共 116 个方法（数据准备与特征工程、基础统计与描述性分析、"
            "差异性检验与假设检验、关系与影响建模、分类聚类与机器学习、时间序列与空间计量、"
            "因果推断与实验设计、综合评价与决策分析、特定行业与场景分析）。"
            "返回方法标识、所属类别、适用任务、输出、可调参数与限制，并给出可直接运行的方法标识。"
            "需要先了解可用方法、确认方法标识、确认可调参数、或决定跑哪个方法时先调用它。"
        ),
        "parameters": {
            "type": "object",
            "additionalProperties": False,
            "required": ["query"],
            "properties": {
                "query": {"type": "string", "minLength": 2, "maxLength": 400},
                "top_k": {"type": "integer", "minimum": 1, "maximum": 10},
            },
        },
    },
}

RUN_TOOL = {
    "type": "function",
    "function": {
        "name": "run_ml_suite",
        "description": (
            "在服务端真正运行方法并生成图。methods 里放方法库里的条目标识，"
            "先用 search_ml_methods 检索得到，例如 ml.random_forest、ml.xgboost、"
            "model.linear、test.anova、eval.topsis、series.arima。"
            "dataset 从每轮 dataset_catalog 或 inspect_datasets 返回的目录里挑：本地数据集 21 份"
            "（含 iris、wine、boston、auto_mpg、cps_wages、air_passengers 等，各自标了任务），"
            "或当前账号上传的表格（形如 file:ab12cd34ef56），或数据入口确认的数据。"
            "由你按方法要求与字段业务含义选择，写真实 id 而不是中文标签。"
            "首次显式填写 dataset；延续同一流程可沿用 automatic_dataset。auto_run 仅为建议；"
            "只想知道某个方法是什么请先调用 search_ml_methods。"
        ),
        "parameters": {
            "type": "object",
            "additionalProperties": False,
            "required": ["reason", "methods"],
            "properties": {
                "reason": {
                    "type": "string",
                    "minLength": 10,
                    "maxLength": 400,
                    "description": "本次要验证的问题，以及所选数据为什么适合该方法；换数据时说明原因。",
                },
                "dataset": {
                    "type": "string",
                    "description": "由模型按问题和字段选择的目录ID，或当前账号上传表格的 file:<id>；首次运行需显式指定。",
                },
                "methods": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": MAX_METHODS,
                    "items": {
                        "oneOf": [
                            {"type": "string", "enum": sorted(catalog.BY_ID)},
                            {
                                "type": "object",
                                "additionalProperties": False,
                                "properties": {
                                    "method": {"type": "string", "enum": sorted(catalog.BY_ID)},
                                    "dataset": {"type": "string"},
                                    "target": {"type": "string"},
                                    "group": {"type": "string"},
                                    "time": {"type": "string"},
                                    "task": {
                                        "type": "string",
                                        "enum": ["classification", "regression", "clustering"],
                                    },
                                },
                                "required": ["method"],
                            },
                        ]
                    },
                    "description": (
                        "方法标识，或带自己数据来源的对象 "
                        '{"method": "ml.random_forest", '
                        '"dataset": "wine"}。'
                        "不给 dataset 就用顶层 dataset。"
                    ),
                },
                "params": {
                    "type": "object",
                    "description": (
                        '共享参数直接写字段，例如 {"split_mode":"random","test_size":0.3}；'
                        '单方法独立参数按方法ID分组，例如 {"ml.knn":{"neighbours":5}}。'
                        "独立同名字段覆盖共享字段，合法字段与取值仍以该方法参数表为准。"
                    ),
                },
                "standardize": {"type": "boolean"},
                "pca": {"type": "boolean"},
                "pca_components": {"type": "integer", "minimum": 1, "maximum": 50},
                "seed": {"type": "integer", "minimum": 0, "maximum": 1000000},
                "use_page_split": {"type": "boolean"},
                "figures": {"type": "boolean"},
                "parallel_coordinates": {"type": "boolean"},
                "target": {"type": "string", "description": "方法库条目要用的结果列名。"},
                "task": {
                    "type": "string",
                    "enum": ["classification", "regression", "clustering"],
                    "description": "上传数据本次运行的目标任务；先看真实字段，预测需同时指定 target。不修改账号数据的保存配置。",
                },
                "group": {
                    "type": "string",
                    "description": "方法库条目要用的分组列名（面板/混合模型需要）。",
                },
                "time": {"type": "string", "description": "方法库条目要用的时间列名。"},
            },
        },
    },
}

TOOLS = [SEARCH_TOOL, RUN_TOOL, dataset_selection.TOOL]
TOOL_NAMES = tuple(tool["function"]["name"] for tool in TOOLS)


def _runnable(results):
    methods = []
    for item in results:
        method = item.get("run_method")
        if method and registry.known(method) and method not in methods:
            methods.append(method)
    return methods


def _compatible(method, task):
    if task in (None, ""):
        return True
    item = catalog.BY_ID.get(method, {})
    if task in (item.get("tasks") or ()):
        return True
    if task == "clustering" and item.get("kind") in ("描述统计", "文本分析"):
        return True
    method_task = registry.method_task(method)
    if method_task == task:
        return True
    return method_task == "clustering" and task == "classification"


def _for_task(methods, task):
    return [method for method in methods if _compatible(method, task)]


def _dataset_choices(context_snapshot):
    snapshot = context_snapshot if isinstance(context_snapshot, dict) else {}
    if isinstance(snapshot.get("dataset_catalog"), dict):
        choices = list(snapshot["dataset_catalog"].get("datasets") or [])
        selected = snapshot.get("selected_dataset")
        if selected and not any(item["id"] == selected["dataset"] for item in choices):
            choices.append({**selected, "id": selected["dataset"]})
        return choices
    choices = [
        {
            "id": key,
            "label": value["label"],
            "task": value["task"],
            "target": value.get("target"),
            "time": value.get("time_column"),
            "text_column": value.get("text_column"),
            "group": value.get("group_column"),
            "kind": "本地数据集",
        }
        for key, value in sorted(datasets.DATASETS.items())
    ]
    seen = set(datasets.DATASETS)
    for item in snapshot.get("files") or []:
        key = item.get("dataset") if isinstance(item, dict) else None
        if isinstance(key, str) and key and key not in seen:
            seen.add(key)
            choices.append(
                {
                    "id": key,
                    "label": item.get("label") or item.get("name") or "本对话上传的表格",
                    "task": item.get("task"),
                    "target": item.get("target"),
                    "time": item.get("time"),
                    "kind": "本对话上传",
                }
            )
    page = snapshot.get("dataset")
    if isinstance(page, str) and page and page not in seen:
        choices.append(
            {
                "id": page,
                "label": snapshot.get("label") or "数据入口确认的数据",
                "task": snapshot.get("task"),
                "target": snapshot.get("target"),
                "time": snapshot.get("time"),
                "kind": "数据入口确认",
            }
        )
    return choices


def _search_result(results, context_snapshot):
    found = _runnable(results)
    snapshot = context_snapshot if isinstance(context_snapshot, dict) else {}
    task = snapshot.get("task")
    choices = _dataset_choices(snapshot)
    if snapshot.get("dataset_policy"):
        selected = snapshot.get("selected_dataset")
        candidates = [item for item in choices if not selected or item["id"] == selected["dataset"]]
        runnable = [
            method
            for method in found
            if any(dataset_selection.suitable(method, item) for item in candidates)
        ]
        if snapshot.get("dataset_catalog", {}).get("next_offset") is not None and not selected:
            runnable = found
    else:
        runnable = _for_task(found, task)
    dropped = [method for method in found if method not in runnable]
    if not runnable:
        theirs = sorted({registry.method_task(method) for method in found})
        note = (
            "检索到的方法没有能在当前数据上运行的；"
            if found
            else "检索结果里没有可直接运行的方法；"
        )
        if theirs:
            note += "请核对所需字段与业务含义；可查看数据目录，确实无合适数据时说明限制或请求上传。"
        return {
            "available": False,
            "method": None,
            "task": None,
            "runnable_methods": [],
            "incompatible_methods": dropped,
            "note": note,
        }
    hit = runnable[0]
    required = registry.method_task(hit)
    dataset = (snapshot.get("selected_dataset") or {}).get("dataset") or snapshot.get("dataset")
    target = dataset if dataset in datasets.DATASETS else None
    call = f'run_ml_suite(methods=["{hit}"]' + (f', dataset="{target}"' if target else "") + ")"
    note = (
        f"检索到候选方法 {hit}。用户需要实验时，先根据方法要求选择最合适的数据，再调用 {call}。"
        "这是建议而非强制首选；以用户点名的方法和真实数据条件为准。"
    )
    if dropped:
        note += f"（{'、'.join(dropped)} 与当前数据任务不符，不要运行。）"
    return {
        "available": True,
        "method": hit,
        "task": required,
        "dataset": target,
        "params": _parameter_brief(hit),
        "runnable_methods": runnable,
        "incompatible_methods": dropped,
        "note": note,
    }


def search(arguments, retriever_instance=None, context_snapshot=None):
    if not isinstance(arguments, dict) or "query" not in arguments:
        raise ValueError("检索参数格式无效。")
    query = arguments["query"]
    if not isinstance(query, str) or not 2 <= len(query.strip()) <= 400:
        raise ValueError("检索关键词需为 2–400 字。")
    top_k = arguments.get("top_k", 4)
    if top_k is not None and (type(top_k) is not int or not 1 <= top_k <= 10):
        raise ValueError("top_k 需为 1–10 的整数。")
    instance = retriever_instance or retriever.RETRIEVER
    outcome, context = instance.context(query.strip(), top_k or 4)
    results = outcome["results"]
    library = _library_matches(query.strip(), top_k or 4)
    known = {item.get("run_method") for item in results}
    results_for_selection = [
        *results,
        *[
            {"run_method": item["id"]}
            for item in library
            if item["id"] not in known and item["runnable"]
        ],
    ]
    suggestion = _search_result(results_for_selection, context_snapshot)
    runnable = suggestion["runnable_methods"]
    choices = _dataset_choices(context_snapshot)
    notes = [
        "检索结果来自本机方法库，不是模型记忆。",
        "runnable_methods 就是 run_ml_suite 的 methods 参数可用的标识。",
        suggestion["note"],
        "datasets 是本次可运行的全部数据（本地数据集、本对话上传的表格、数据入口确认的数据）。"
        "数据由你根据问题、方法要求、真实字段和业务含义选择。先考虑沿用上轮合适数据，换数据时说明原因。"
        "同一比较必须保持数据和划分一致。不同数据的教学演示可在 methods 对象分别指定，但不能直接比较指标。"
        "dataset 参数写 datasets 里的 id（如 iris、wine_quality_red、file:ab12cd34ef56），"
        "不要写中文标签。",
    ]
    if library:
        notes.append(
            "方法库还有这些匹配条目，可用 run_ml_suite(methods=[...]) 直接运行："
            + "、".join(f"{item['id']}（{item['label']}）" for item in library[:4])
        )
    return {
        "query": outcome["query"],
        "channels": outcome["channels"],
        "results": results,
        "context": context,
        "runnable_methods": runnable,
        "datasets": choices,
        "dataset_requirements": {
            method: dataset_selection.requirements(method)
            for method in _runnable(results_for_selection)
        },
        "dataset_candidates": {
            method: [item["id"] for item in choices if dataset_selection.suitable(method, item)]
            for method in runnable
        },
        "datasets_next_offset": (context_snapshot or {})
        .get("dataset_catalog", {})
        .get("next_offset"),
        "auto_run": suggestion,
        "library_matches": library,
        "notes": notes,
    }


def _parameter_brief(method_id):
    from engine import params as method_params

    parts = []
    for spec in method_params.specs(method_id):
        if spec["key"] == "figures":
            continue
        kind = spec["type"]
        if kind == "enum":
            body = "/".join(
                "无" if option is None else str(option) for option in spec.get("options") or []
            )
        elif kind == "boolean":
            body = "是/否"
        elif kind == "columns":
            body = "列名列表"
        elif kind == "text":
            body = "文本"
        else:
            low, high = spec.get("min"), spec.get("max")
            body = f"{low}~{high}" if low is not None or high is not None else "数值"
        default = spec.get("default")
        parts.append(
            f"{spec['label']}({spec['key']}={default if default is not None else '空'}，{body})"
        )
    return "；".join(parts)


def _library_matches(query, top_k):
    scored = []
    needles = [part for part in query.lower().split() if part]
    for item in catalog.CATALOG:
        haystack = " ".join(
            [item["id"], item["label"], item.get("group") or "", item.get("note") or ""]
        ).lower()
        score = sum(1 for needle in needles if needle in haystack)
        if score == 0 and query.lower() in haystack:
            score = 1
        if score:
            scored.append((score, item))
    scored.sort(key=lambda pair: (-pair[0], pair[1]["id"]))
    picked = []
    for position, (_, item) in enumerate(scored[: max(top_k, 4)]):
        absent = catalog.missing_for(item)
        entry = {
            "id": item["id"],
            "label": item["label"],
            "category_label": catalog.CATEGORY_NAMES.get(catalog.category_of(item["id"]), ""),
            "group": item.get("group"),
            "tasks": list(item["tasks"]),
            "note": item.get("note") or "",
            "runnable": not absent,
            "missing": absent,
        }
        if position < 4:
            entry["params"] = _parameter_brief(item["id"])
        picked.append(entry)
    return picked


def _dataset_snapshot(arguments, context, data_store):
    selected = context.get("selected_dataset")
    if isinstance(selected, dict):
        return {**context, **selected}
    version = context.get("data_version")
    if version:
        stored = data_store.get(version)
        if stored is not None:
            return {
                **context,
                "data_version": version,
                "task": stored.get("task") or context.get("task"),
                "dataset": "page",
            }
    dataset_id = arguments.get("dataset")
    if dataset_id in datasets.DATASETS:
        return {**context, "dataset": dataset_id, "task": datasets.DATASETS[dataset_id]["task"]}
    return dict(context)


def execute(
    name,
    arguments,
    context,
    data_store,
    root,
    retriever_instance=None,
    session_id=None,
    data_access=None,
):
    if name == "inspect_datasets":
        try:
            return dataset_selection.inspect_tool(arguments, root, data_access)
        except (ValueError, TypeError, OSError) as error:
            return {"error": str(error)[:600]}
    if name == "search_ml_methods":
        try:
            snapshot = _dataset_snapshot(arguments, context, data_store)
        except (ValueError, TypeError, KeyError, AttributeError, IndexError):
            snapshot = {}
        return search(arguments, retriever_instance, snapshot)
    if name == "run_ml_suite":
        try:
            return experiment_runner.run(
                arguments, context, data_store, root, session_id, data_access=data_access
            )
        except dataset_selection.SelectionError as error:
            return {
                "error": str(error),
                "code": error.code,
                "next_action": "查看 inspect_datasets 的真实字段，纠正数据和角色后重试；无合适数据则解释限制，不得捏造结果。",
            }
        except (
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
            IndexError,
            ZeroDivisionError,
            OverflowError,
        ) as error:
            return {"error": str(error)[:600]}
    return {"error": f"不支持的工具 {name}。"}
