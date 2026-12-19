import json
import time
from pathlib import Path
from urllib.parse import quote

import pandas as pd

from agent.experiments import algorithm_execution
from agent.experiments.capacity import experiment
from config import (
    ML_TOOLS_MAX_FEATURES as MAX_FEATURES,
)
from config import (
    ML_TOOLS_MAX_METHODS as MAX_METHODS,
)
from config import (
    ML_TOOLS_MAX_ROWS as MAX_ROWS,
)
from config import (
    ML_TOOLS_MAX_RUN_SECONDS as MAX_RUN_SECONDS,
)
from engine import catalog, dataset_selection, datasets, registry
from engine import params as method_params
from engine import report as engine_report

FIGURES_DIR = Path("figures")


class UnknownMethods(ValueError):
    def __init__(self, methods):
        self.methods = methods
        super().__init__(
            f"不支持的方法：{'、'.join(methods)}。请从 available_methods 选择真实标识后重新调用，不能自行命名。"
        )

    def result(self):
        return {
            "error": str(self),
            "invalid_methods": self.methods,
            "available_methods": [
                {"id": item["id"], "label": item["label"], "tasks": list(item["tasks"])}
                for item in catalog.CATALOG
            ],
        }


_registry_ready = False


def ensure_methods():
    global _registry_ready
    if _registry_ready:
        return
    for layer in (
        "prepare",
        "stats",
        "evaluate",
        "modeling",
        "machine",
        "domain",
        "series",
        "causal",
    ):
        try:
            registry.load_implementations(layer)
        except ImportError:
            continue
    _registry_ready = True


def _figure_root():
    from config import FIGURE_ROOT

    return Path(FIGURE_ROOT)


def _tools_dir(session_id=None, run_id=None):
    from agent.experiments import figure_scope

    return figure_scope.scope_in(_figure_root(), session_id, run_id)


def _relative_dir(target):
    return Path(target).resolve().relative_to(_figure_root().resolve()).as_posix()


def _friendly(error, label):
    message = str(error)
    if "Singular" in message or "singular" in message:
        return (
            f"{label}求解时矩阵奇异：自变量之间高度相关，或量纲差异过大。"
            "先做标准化、去掉共线的自变量，再重试。"
        )
    if "overflow" in message or "divide by zero" in message:
        return f"{label}数值溢出：先做标准化或变换量纲，再重试。"
    return message


def _run_one(name, table, subset, root, figures_dir, session_id, figures):
    values = dataset_selection.prepare(name, table, subset)
    return algorithm_execution.run_method(
        name,
        table,
        values,
        root=root,
        figures_dir=figures_dir,
        session_id=session_id,
        figures=bool(figures),
    )


def _run_methods(methods, table, params, root, figures_dir, session_id, figures):
    results = []
    failures = []
    for index, name in enumerate(methods):
        if name not in catalog.BY_ID:
            failures.append(
                {
                    "method": name,
                    "error": "这个方法标识不在方法库里，请先调用 search_ml_methods 确认。",
                }
            )
            continue
        entry = catalog.BY_ID[name]
        label = entry["label"]
        absent = catalog.missing_for(entry)
        if absent:
            failures.append(
                {
                    "method": name,
                    "label": entry["label"],
                    "error": f"需要 {', '.join(absent)}，当前环境未安装。",
                }
            )
            continue
        try:
            algorithm_execution.check()
            subset = method_params.for_method(name, params)
            label = method_params.run_label(label, subset)
            outcome = _run_one(name, table, subset, root, figures_dir, session_id, figures)
        except algorithm_execution.AlgorithmCancelled:
            raise
        except algorithm_execution.AlgorithmTimeout as error:
            failures.extend(
                {"method": pending, "error": str(error), "code": error.code}
                for pending in methods[index:]
            )
            break
        except Exception as error:
            failures.append({"method": name, "label": label, "error": _friendly(error, label)})
            continue
        results.append(outcome)

    return results, failures


def _report(arguments, bundle, source, table, figures_dir, results, failures, started):
    folder = _relative_dir(figures_dir) if figures_dir else None
    if folder:
        for outcome in results:
            for figure in outcome.get("figures") or []:
                stem = figure.get("name")
                if stem:
                    figure["url"] = "/api/figures/" + quote(f"{folder}/{stem}")
    report = {
        "reason": arguments.get("reason"),
        "source": source,
        "dataset": bundle.get("dataset"),
        "dataset_label": bundle.get("label"),
        "task": table.task,
        "data": table.summary(),
        "methods": engine_report.methods(results),
        "failures": failures,
        "failures_note": (
            "以下方法没有跑成功，请如实说明原因："
            + "；".join(
                f"{item.get('label') or item['method']}：{item['error']}" for item in failures
            )
        )
        if failures
        else None,
        "figures": engine_report.figures_of(results),
        "figures_dir": folder,
        "elapsed_ms": round((time.perf_counter() - started) * 1000),
        "methods_available": sorted(catalog.BY_ID),
    }
    return datasets.with_metadata(report)


def _run_catalog(arguments, methods, bundle, source, root, session_id, data_store=None):
    figures = arguments.get("figures", True)
    figures_dir = _tools_dir(session_id) if figures else None
    version = arguments.get("data_version")
    table = registry.from_bundle(bundle, data_store, version)
    target = arguments.get("target")
    group = arguments.get("group")
    time_column = arguments.get("time")
    task = arguments.get("task") or table.task
    if task not in ("classification", "regression", "clustering"):
        raise dataset_selection.SelectionError(
            "任务应为 classification、regression 或 clustering。"
        )
    if (
        (target and target != table.target_name)
        or (group and group != table.group_name)
        or (time_column and time_column != table.time_name)
        or task != table.task
    ):
        from engine import tabular

        table = tabular.build(
            table.raw,
            target=target or table.target_name,
            group=group or table.group_name,
            time=time_column or table.time_name,
            task=task,
        )
    if (
        table.task == "regression"
        and table.target_name
        and not pd.api.types.is_numeric_dtype(table.raw[table.target_name])
    ):
        raise dataset_selection.SelectionError("回归目标列必须是数值。", "dataset_incompatible")
    params = arguments.get("params")
    if not isinstance(params, dict):
        params = {}
    params = dict(params)

    allowed = set()
    for name in methods:
        allowed.update(method_params.keys(name))
    if arguments.get("standardize") is True and "standardize" in allowed:
        params.setdefault("standardize", True)
    if arguments.get("pca") is True and "pca" in allowed:
        params.setdefault("pca", True)
    if arguments.get("pca_components") and "pca_components" in allowed:
        params.setdefault("pca_components", arguments["pca_components"])
    if arguments.get("parallel_coordinates") and "parallel_coordinates" in allowed:
        params.setdefault("parallel_coordinates", True)
    seed = arguments.get("seed", 42)
    if type(seed) is not int or not 0 <= seed <= 1000000:
        raise ValueError("随机种子需为 0–1000000 的整数。")
    if "seed" in allowed:
        params.setdefault("seed", seed)
    if (
        arguments.get("use_page_split")
        and "split_mode" in allowed
        and getattr(table, "page_split", None)
    ):
        params.setdefault("split_mode", "page")

    started = time.perf_counter()
    results, failures = _run_methods(methods, table, params, root, figures_dir, session_id, figures)
    return _report(arguments, bundle, source, table, figures_dir, results, failures, started)


@experiment
def run(arguments, context, data_store, root, session_id=None, data_access=None):
    with algorithm_execution.execution_scope(seconds=MAX_RUN_SECONDS):
        return _run(arguments, context, data_store, root, session_id, data_access)


def _run(arguments, context, data_store, root, session_id=None, data_access=None):
    ensure_methods()
    if not isinstance(arguments, dict):
        raise ValueError("工具参数格式无效。")
    arguments = dict(arguments)
    selected = context.get("selected_dataset") if data_access else None
    if selected:
        requested = arguments.get("dataset")
        if requested and requested != selected["dataset"]:
            raise ValueError(
                f"当前会话已选择 {selected['dataset']}，请使用这份数据；换数据请点击选择数据集。"
            )
        for key in ("dataset", "target", "time", "group"):
            arguments[key] = selected.get(key)
    reason = arguments.get("reason")
    if not isinstance(reason, str) or not 10 <= len(reason.strip()) <= 400:
        raise ValueError("调用工具须说明具体不确定之处。")
    methods = arguments.get("methods")
    if not isinstance(methods, list) or not 1 <= len(methods) <= MAX_METHODS:
        raise ValueError(f"需要 1–{MAX_METHODS} 个方法。")
    resolved = []
    overrides = {}
    for item in methods:
        if isinstance(item, dict):
            name = str(item.get("method") or item.get("id") or "")
            if any(item.get(key) for key in ("dataset", "target", "group", "time", "task")):
                overrides[name] = {
                    key: item[key]
                    for key in ("dataset", "target", "group", "time", "task")
                    if item.get(key)
                }
                if selected and any(
                    value != selected.get(key) for key, value in overrides[name].items()
                ):
                    raise ValueError(
                        "当前会话已选择数据与字段角色，方法参数不能覆盖；请在右侧数据集恢复自动选择或修改指定。"
                    )
        else:
            name = str(item)
        if name not in resolved:
            resolved.append(name)
    unknown = [name for name in resolved if not isinstance(name, str) or not registry.known(name)]
    if unknown:
        raise UnknownMethods(unknown)
    every = overrides and all(name in overrides for name in resolved)
    if every and (
        arguments.get("dataset") or all(overrides[name].get("dataset") for name in resolved)
    ):
        return _run_mixed(
            arguments,
            resolved,
            overrides,
            None,
            None,
            root,
            session_id,
            data_store,
            context,
            data_access,
        )
    bundle, source = _resolve_data(arguments, context, data_store, root, session_id, data_access)
    task = bundle["task"]
    legacy = [name for name in resolved if name not in catalog.BY_ID]
    if (
        legacy
        and task == "classification"
        and all(registry.method_task(name) == "regression" for name in legacy)
    ):
        raise ValueError("这份数据是分类任务，请选择分类方法。")
    if (
        legacy
        and task == "regression"
        and all(registry.method_task(name) == "classification" for name in legacy)
    ):
        raise ValueError("这份数据是回归任务，请选择回归方法。")
    if overrides:
        return _run_mixed(
            arguments,
            resolved,
            overrides,
            bundle,
            source,
            root,
            session_id,
            data_store,
            context,
            data_access,
        )
    arguments = dict(arguments)
    arguments["methods"] = resolved
    previous = (context.get("automatic_dataset") or {}).get("dataset")
    result = _run_catalog(arguments, resolved, bundle, source, root, session_id, data_store)
    result["dataset_choice"] = {
        "mode": "manual" if selected else "automatic",
        "previous_dataset": previous,
        "changed": bool(previous and previous != result.get("dataset")),
        "reason": reason,
    }
    _remember(result, context, data_access, session_id)
    return result


def _remember(result, context, data_access, session_id):
    if not data_access or not session_id or context.get("selected_dataset"):
        return
    from engine import account_datasets

    account_datasets.remember_automatic(*data_access, session_id, result)
    if result.get("methods") and result.get("dataset"):
        context["automatic_dataset"] = account_datasets.automatic(*data_access, session_id)


def _run_mixed(
    arguments,
    resolved,
    overrides,
    bundle,
    source,
    root,
    session_id,
    data_store,
    context=None,
    data_access=None,
):
    groups = []
    for name in resolved:
        key = json.dumps(overrides.get(name, {}), sort_keys=True)
        for group in groups:
            if group["key"] == key:
                group["methods"].append(name)
                break
        else:
            groups.append({"key": key, "fields": overrides.get(name, {}), "methods": [name]})
    merged = None
    used = []
    for group in groups:
        fields = group["fields"]
        payload = dict(arguments)
        payload["methods"] = group["methods"]
        for key, value in fields.items():
            payload[key] = value
        if fields:
            selected = (context or {}).get("selected_dataset") if data_access else None
            if selected and fields.get("dataset", selected["dataset"]) != selected["dataset"]:
                raise ValueError("当前会话已选择数据集，不能在方法参数中切换到其他数据。")
            if not payload.get("dataset") and bundle:
                payload["dataset"] = bundle.get("dataset")
            group_bundle, group_source = _resolve_data(
                payload, context or {}, data_store, root, session_id, data_access
            )
        else:
            group_bundle, group_source = bundle, source
        report = _run_catalog(
            payload, group["methods"], group_bundle, group_source, root, session_id, data_store
        )
        _remember(report, context or {}, data_access, session_id)
        used.append(
            {
                "dataset": report.get("dataset"),
                "label": report.get("dataset_label"),
                "source": report.get("source"),
                "methods": group["methods"],
            }
        )
        for name, entry in (report.get("methods") or {}).items():
            entry["dataset"] = report.get("dataset")
            entry["dataset_label"] = report.get("dataset_label")
            entry["source"] = report.get("source")
        if merged is None:
            merged = report
        else:
            merged["methods"].update(report.get("methods") or {})
            merged["failures"].extend(report.get("failures") or [])
            merged["figures"].extend(report.get("figures") or [])
            merged["elapsed_ms"] = merged.get("elapsed_ms", 0) + report.get("elapsed_ms", 0)
            if report.get("failures_note"):
                merged["failures_note"] = (
                    (merged.get("failures_note") or "") + " " + report["failures_note"]
                ).strip()
    merged["datasets"] = used
    if len(used) > 1:
        merged["source"] = "、".join(item["source"] for item in used if item["source"])
        merged["dataset"] = None
    return merged


def _data_dir(root):
    return Path(root) / "data"


def _resolve_data(arguments, context, data_store, root, session_id=None, data_access=None):
    version = context.get("data_version")
    if version:
        stored = data_store.get(version)
        if stored is None:
            raise ValueError("本轮确认的数据不在服务端，请重新确认数据后再试。")
        bundle = dict(stored)
        bundle.setdefault("dataset", "page")
        bundle.setdefault("label", "数据入口确认的数据")
        _check_size(bundle)
        return bundle, "数据入口确认的数据"
    dataset_id = arguments.get("dataset")
    if not dataset_id and context.get("dataset_policy", {}).get("mode") == "auto":
        previous = context.get("automatic_dataset") or {}
        identifier = previous.get("dataset")
        if identifier:
            profile = dataset_selection.with_roles(
                dataset_selection.inspect(root, identifier, data_access), previous
            )
            names = [
                item.get("method") if isinstance(item, dict) else item
                for item in arguments.get("methods", [])
            ]
            if all(dataset_selection.suitable(name, profile) for name in names):
                dataset_id = identifier
        if not dataset_id:
            raise dataset_selection.SelectionError(
                "请根据方法要求从 dataset_catalog 选择合适数据，并显式填写 dataset；可用 inspect_datasets 查看字段。没有适合的数据时请说明原因，不要使用默认 iris。"
            )
    if not dataset_id:
        dataset_id = _attached_dataset(context)
    if not dataset_id:
        raise ValueError(
            "请指定本地数据集（iris、wine、boston）、本对话上传的文件，或先在数据页确认数据。"
        )
    if isinstance(dataset_id, str) and dataset_id.startswith("file:"):
        from engine import account_datasets, uploads

        try:
            if data_access:
                users, owner = data_access
                from agent import eventlog

                if session_id and eventlog.SessionLog(users, owner, session_id).exists():
                    account_datasets.import_legacy(users, owner, root)
                roles = context.get("selected_dataset")
                if not roles:
                    record = account_datasets.summary(users, owner, dataset_id[5:])
                    previous = context.get("automatic_dataset") or {}
                    roles = {key: record.get(key) for key in ("target", "task", "time", "group")}
                    if not record.get("configured"):
                        roles = {"target": None, "task": None, "time": None, "group": None}
                    if previous.get("dataset") == dataset_id:
                        roles.update({key: previous.get(key) for key in roles})
                    roles.update({key: arguments[key] for key in roles if key in arguments})
                    if roles.get("task") not in (
                        None,
                        "classification",
                        "regression",
                        "clustering",
                    ):
                        raise dataset_selection.SelectionError(
                            "任务应为 classification、regression 或 clustering。"
                        )
                    if roles.get("task") in ("classification", "regression") and not roles.get(
                        "target"
                    ):
                        raise dataset_selection.SelectionError(
                            "预测任务需要显式指定真实 target 列，请先查看上传数据字段。"
                        )
                    if roles.get("task") == "clustering" and roles.get("target"):
                        raise dataset_selection.SelectionError("无目标分析不能同时指定 target。")
                bundle = account_datasets.bundle(
                    users, owner, dataset_id[5:], roles=roles, allow_unconfigured=True
                )
            else:
                bundle = uploads.bundle(
                    root, session_id, dataset_id[5:], target=arguments.get("target")
                )
        except uploads.UploadError as error:
            raise ValueError(str(error)) from error
        _check_size(bundle)
        return bundle, f"本对话上传的文件（{bundle.get('label')}）"
    bundle = datasets.load(dataset_id, _data_dir(root))
    bundle["label"] = datasets.DATASETS[dataset_id]["label"]
    _check_size(bundle)
    return bundle, f"本地数据集 {dataset_id}"


def _attached_dataset(context):
    if not isinstance(context, dict):
        return None
    if isinstance(context.get("selected_dataset"), dict):
        return context["selected_dataset"].get("dataset")
    files = context.get("files")
    if isinstance(files, list):
        for item in files:
            if isinstance(item, dict) and isinstance(item.get("dataset"), str):
                return item["dataset"]
    draft = context.get("draft")
    if isinstance(draft, dict) and isinstance(draft.get("dataset"), str):
        return draft["dataset"]
    return None


def _check_size(bundle):
    rows = len(bundle["X"])
    columns = len(bundle["X"][0]) if rows else 0
    if (MAX_ROWS is not None and rows > MAX_ROWS) or (
        MAX_FEATURES is not None and columns > MAX_FEATURES
    ):
        limits = []
        if MAX_ROWS is not None:
            limits.append(f"{MAX_ROWS} 行")
        if MAX_FEATURES is not None:
            limits.append(f"{MAX_FEATURES} 个特征")
        raise ValueError("数据规模超出限制：最多 " + "、".join(limits) + "。")
    if rows < 1:
        raise ValueError("没有可用记录。")
