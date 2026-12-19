import numpy as np
import pandas as pd

from engine.registry import MethodError, table_of


def _transform_columns(context, matrix, train):
    raw = context.table.raw
    requested = context.want("preprocessing_columns")
    numeric_columns = set(raw.select_dtypes(include="number").columns)
    numeric = [name for name in matrix.columns if name in numeric_columns]
    if requested:
        absent = [name for name in requested if name not in numeric]
        if absent:
            raise MethodError(f"变换与缩尾只能选择参与训练的原始数值列：{'、'.join(absent)}。")
        numeric = list(dict.fromkeys(requested))
    counts = matrix.iloc[train][numeric].nunique()
    return [name for name in numeric if counts[name] > 2]


def _power(matrix, train, columns, threshold):
    from sklearn.preprocessing import PowerTransformer

    skew = matrix.iloc[train][columns].skew()
    names = list(skew.index[skew.abs() > threshold])
    if not names:
        return [("Yeo–Johnson", "—", f"训练集无数值特征超过偏度门槛 {threshold:g}")]
    model = PowerTransformer(method="yeo-johnson", standardize=False)
    try:
        model.fit(matrix.iloc[train][names])
        values = model.transform(matrix[names])
    except (ValueError, OverflowError) as error:
        raise MethodError(f"Yeo–Johnson 变换失败：{error}") from error
    if not np.isfinite(values).all():
        raise MethodError("Yeo–Johnson 变换产生非有限值，请缩小参与变换的列范围。")
    matrix[names] = values
    after = matrix.iloc[train][names].skew()
    return [
        (
            "Yeo–Johnson",
            name,
            f"训练集偏度 {skew[name]:.4g} → {after[name]:.4g}，λ = {power:.6g}",
        )
        for name, power in zip(names, model.lambdas_)
    ]


def _winsorize(matrix, train, columns, lower, upper):
    if not columns:
        return [("分位缩尾", "—", "训练集无足够不同取值的数值特征")]
    before = matrix[columns]
    quantiles = before.iloc[train].quantile([lower, upper])
    low, high = quantiles.iloc[0], quantiles.iloc[1]
    clipped = before.clip(low, high, axis=1)
    changed = clipped.ne(before)
    counts = changed.sum()
    training_counts = changed.iloc[train].sum()
    matrix[columns] = clipped
    return [
        (
            "分位缩尾",
            name,
            f"训练集边界 [{low[name]:.6g}, {high[name]:.6g}]，"
            f"改动训练 {training_counts[name]} 格、其他 {counts[name] - training_counts[name]} 格",
        )
        for name in columns
    ]


def _vif(correlation):
    values, vectors = np.linalg.eigh(correlation)
    positive = values > 1e-12
    inverse_diagonal = np.square(vectors[:, positive]) @ (1.0 / values[positive])
    dependent = np.square(vectors[:, ~positive]).sum(axis=1) > 1e-12
    return np.where(dependent, np.inf, np.maximum(inverse_diagonal, 1.0))


def _drop_collinear(matrix, train, threshold):
    names = list(matrix.columns)
    correlation = (
        np.corrcoef(matrix.iloc[train], rowvar=False) if len(names) > 1 else np.ones((1, 1))
    )
    scores = _vif(correlation)
    before = float(scores.max())
    rows = []
    while len(names) > 1 and float(scores.max()) > threshold:
        index = int(np.flatnonzero(np.isclose(scores, scores.max(), rtol=1e-9))[-1])
        rows.append(("VIF 筛列", names.pop(index), f"移除时训练集 VIF = {scores[index]:.6g}"))
        keep = np.arange(len(scores)) != index
        correlation = correlation[np.ix_(keep, keep)]
        scores = _vif(correlation) if len(names) > 1 else np.ones(1)
    rows.append(("VIF 筛列", "—", f"训练集最大 VIF {before:.6g} → {scores.max():.6g}"))
    return matrix[names], rows


def apply(context, matrix, train, imputed):
    power = context.flag("yeo_johnson")
    winsorize = context.flag("winsorize")
    vif = context.want("vif_threshold")
    if not (power or winsorize or vif is not None):
        return matrix, None

    rows = [
        ("缺失值填补", item["column"], f"{item['method']}，处理 {item['count']} 个缺失")
        for item in imputed
        if any(name == item["column"] or name.startswith(item["column"] + "=") for name in matrix)
    ]
    if not rows:
        rows.append(("缺失值填补", "—", "本次训练特征无待填补缺失"))
    matrix = matrix.copy()
    if power or winsorize:
        columns = _transform_columns(context, matrix, train)
        if power:
            transformed = _power(matrix, train, columns, context.want("skew_threshold", 1.0))
            rows.extend(transformed)
            if transformed[0][1] != "—" and context.method_id.startswith("model."):
                context.warn("Yeo–Johnson 处理列的线性系数对应变换后的量纲。")
        if winsorize:
            rows.extend(
                _winsorize(
                    matrix,
                    train,
                    columns,
                    context.want("winsor_lower", 0.01),
                    context.want("winsor_upper", 0.99),
                )
            )

    constant = list(matrix.columns[matrix.iloc[train].std(ddof=0) <= 1e-12])
    matrix = matrix.drop(columns=constant)
    rows.extend(("特征筛选", name, "预处理后在训练集为常量，已移除") for name in constant)
    if matrix.shape[1] == 0:
        raise MethodError("预处理后没有可用的训练特征。")
    if vif is not None:
        matrix, filtered = _drop_collinear(matrix, train, vif)
        rows.extend(filtered)
    return matrix, table_of(pd.DataFrame(rows, columns=["步骤", "特征", "执行记录"]), limit=100)
