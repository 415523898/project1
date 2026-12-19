from agent import eventlog, session_access
from agent.experiments import experiment_store, result_explanation
from agent.experiments import manual as experiments
from agent.notes import note_memory
from engine import account_datasets, datasets


def _explanation_context(root, owner, session, payload):
    if payload.get("experiment_id"):
        version = experiment_store.get(
            root, owner, session, payload["experiment_id"], payload.get("experiment_version")
        )
        actual = datasets.with_metadata(version["result"])
        method = payload.get("method")
        entry = actual if method == "__result" else actual.get("methods", {}).get(method)
        if not isinstance(entry, dict):
            raise ValueError("解读方法不属于该实验版本。")
        payload = {**payload, "data": entry.get("data") or actual.get("data")}
    return result_explanation.context(payload)


def explain(root, owner, session, settings, payload):
    value = _explanation_context(root, owner, session, payload)
    result = result_explanation.explain(
        owner, session, settings, value, payload.get("force") is True, root=root
    )
    session_access.check_session(root, owner, session)
    experiment_store.explanation(
        root,
        owner,
        session,
        payload.get("experiment_id"),
        payload.get("experiment_version"),
        payload.get("method"),
        result,
    )
    return result


def saved_explanation(root, owner, session, payload):
    value = _explanation_context(root, owner, session, payload)
    saved = result_explanation.saved(root, owner, session, value)
    if saved is None:
        saved = result_explanation.saved(root, owner, session, result_explanation.context(payload))
    saved = saved or {"text": ""}
    if saved.get("text"):
        experiment_store.explanation(
            root,
            owner,
            session,
            payload.get("experiment_id"),
            payload.get("experiment_version"),
            payload.get("method"),
            saved,
        )
    return saved


def prepare_run(root, owner, payload, context):
    session = payload.get("session")
    if not session:
        session = eventlog.Store(root, owner).save(None, {"title": "本地实验"})["id"]
    selected = account_datasets.selection(root, owner, session)
    if selected and payload.get("source") == selected["dataset"]:
        context["selected_dataset"] = selected
    return session, context


def register(root, owner, session, result, source_key, association):
    saved = experiment_store.register(root, owner, session, result, source_key)
    note_memory.experiment_saved(root, owner, session, saved, association)
    return saved


def _rerun_selection(previous, methods):
    if (
        not isinstance(methods, list)
        or not methods
        or not all(isinstance(name, str) for name in methods)
    ):
        raise ValueError("请选择要重跑的方法。")
    selected = None
    for name in methods:
        entry = (previous.get("methods") or {}).get(name) or {}
        source = entry.get("dataset") or previous.get("dataset")
        data = entry.get("data") or previous.get("data") or {}
        if not source or not data:
            raise ValueError("原版本缺少数据集或字段记录，请重新发起实验。")
        fields = {"dataset": source, "task": data.get("task") or previous.get("task")}
        for key in ("target", "time", "group"):
            fields[key] = data.get(key)
        if selected is not None and selected != fields:
            raise ValueError("所选方法使用了不同的数据或字段，请分别重跑。")
        selected = fields
    return selected


def run(root, owner, project, payload, session, context):
    from agent import data_store

    association = note_memory.association(root, owner, session)
    runner = experiments.run_catalog if payload.get("methods") else experiments.run
    identifier = payload.get("experiment_id")
    base_version = payload.get("experiment_version")
    methods = payload.get("methods") or [payload.get("method")]
    if identifier:
        saved = experiment_store.get(root, owner, session, identifier, base_version)
        base_version = saved["version"]
        selected = _rerun_selection(saved["result"], methods)
        if payload.get("source") and payload["source"] != selected["dataset"]:
            raise ValueError("数据集与原实验版本不一致，请重新打开实验或另建实验。")
        payload = {**payload, "source": selected["dataset"]}
        context = {**(context or {}), "selected_dataset": selected}
        if selected["dataset"] != "page":
            context.pop("data_version", None)
    result = runner(
        payload,
        context or {},
        data_store.STORE,
        project,
        session_id=session,
        data_access=(root, owner),
    )
    if identifier:
        result = experiment_store.rerun(
            root,
            owner,
            session,
            identifier,
            base_version,
            result,
            methods,
        )
    else:
        import uuid

        return register(root, owner, session, result, "manual:" + uuid.uuid4().hex, association)
    note_memory.experiment_saved(root, owner, session, result, association)
    return result
