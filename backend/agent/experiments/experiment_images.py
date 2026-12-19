import base64
import io
from pathlib import Path
from urllib.parse import unquote, urlsplit

from agent.experiments import experiment_references, experiment_store
from engine import datasets

NAME = "view_experiment_image"
TOOL = {
    "type": "function",
    "function": {
        "name": NAME,
        "description": (
            "查看本会话未删除实验的实际图像。必须使用右侧实验清单或运行结果中的experiment_id和图名；"
            "工具会把真实图像交给当前模型继续分析。需要判断曲线、残差、异常点或对比图形时调用；不能只凭图名猜图。"
        ),
        "parameters": {
            "type": "object",
            "additionalProperties": False,
            "required": ["experiment_id", "figure_name"],
            "properties": {
                "experiment_id": {"type": "string"},
                "version": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "省略时使用当前展示版本。",
                },
                "figure_name": {"type": "string", "description": "该实验版本figures中的完整图名。"},
            },
        },
    },
}


def resolve(root, owner, session, arguments):
    if not isinstance(arguments, dict):
        raise ValueError("图像查看参数无效。")
    identifier, name = arguments.get("experiment_id"), arguments.get("figure_name")
    if not isinstance(identifier, str) or not isinstance(name, str):
        raise ValueError("请提供实验ID和图名。")
    version = experiment_store.get(root, owner, session, identifier, arguments.get("version"))
    result = version["result"]
    figure = next(
        (item for item in experiment_references.figures(result) if item["name"] == name), None
    )
    if figure is None:
        raise ValueError("图像不属于这个实验版本，或该版本没有生成这张图。")
    path = unquote(urlsplit(figure["url"]).path).lstrip("/")
    prefix = next(
        (prefix for prefix in ("api/figures/", "figures/") if path.startswith(prefix)), None
    )
    if prefix is None:
        raise ValueError("仅能查看当前服务器保存的实验图。")
    relative = Path(path[len(prefix) :])
    from config import FIGURE_ROOT

    figures_root = Path(FIGURE_ROOT)
    base = (figures_root / session).resolve()
    target = (figures_root / relative).resolve()
    if not target.is_relative_to(base) or relative.parts[0] != session:
        raise ValueError("图像不属于当前会话。")
    if (
        not target.is_file()
        or target.suffix.lower() not in (".png", ".jpg", ".jpeg")
        or target.stat().st_size > 12_000_000
    ):
        raise ValueError("图像不存在、格式不支持或文件过大。")
    return version, figure, target


def view(root, owner, session, arguments):
    version, figure, target = resolve(root, owner, session, arguments)
    identifier, name = arguments["experiment_id"], figure["name"]
    from PIL import Image

    with Image.open(target) as image:
        if image.width * image.height > 40_000_000:
            raise ValueError("实验图像尺寸过大。")
        image = image.convert("RGB")
        image.thumbnail((2000, 2000))
        output = io.BytesIO()
        image.save(output, format="JPEG", quality=90)
        data_url = "data:image/jpeg;base64," + base64.b64encode(output.getvalue()).decode("ascii")
        metadata = {
            "experiment_id": identifier,
            "version": version["version"],
            "figure_name": name,
            "width": image.width,
            "height": image.height,
            "image_attached": True,
            "message": "已附上真实实验图像，请结合对应版本的指标解读。",
            **result_evidence(version["result"], figure),
        }
    return metadata, data_url


def result_evidence(result, figure):
    result = datasets.with_metadata(result)
    methods = {
        method: entry
        for method, entry in result.get("methods", {}).items()
        if figure in entry.get("figures", [])
    }
    selected = next(iter(methods.values())) if len(methods) == 1 else {}
    return {
        "experiment_number": result.get("experiment_number"),
        "figure_number": next(
            (
                index
                for index, item in enumerate(experiment_references.figures(result), 1)
                if item == figure
            ),
            None,
        ),
        "dataset": selected.get("dataset", result.get("dataset")),
        "dataset_label": selected.get("dataset_label", result.get("dataset_label")),
        "data": selected.get("data", result.get("data") if result.get("dataset") else None),
        "method_evidence": {
            method: {
                key: entry[key]
                for key in ("data", "metrics", "tables", "split", "params", "warnings")
                if key in entry
            }
            for method, entry in methods.items()
        },
    }
