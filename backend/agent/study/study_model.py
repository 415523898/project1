import copy

from agent.providers.provider_options import Target
from config import (
    MODEL_DEFAULT_OUTPUT_TOKENS,
    MODEL_STRUCTURED_OUTPUT_TOKENS,
    MODEL_STRUCTURED_TEMPERATURE,
)


def structured_target(target, model):
    settings = copy.deepcopy(getattr(target, "options", {}))
    manual = settings.get("model_options") or {}
    levels = manual.get("efforts") or settings.get("capability", {}).get("efforts", [])
    effort = next((value for value in ("low", "minimal", "off", "none") if value in levels), None)
    if effort is None:
        return target
    mapping = manual.get("effort_mapping", {}).get(effort, {})
    settings.update(effort="auto" if mapping else effort, manual_mapping=mapping)
    return Target(str(target), settings)


def options(model, output_limit=None):
    name = model.lower().split("/")[-1]
    mimo, deepseek = name.startswith("mimo-"), "deepseek" in name
    limit = output_limit or (
        MODEL_STRUCTURED_OUTPUT_TOKENS if mimo or deepseek else MODEL_DEFAULT_OUTPUT_TOKENS
    )
    if mimo:
        return {
            "max_completion_tokens": limit,
            "thinking": {"type": "disabled"},
            "temperature": MODEL_STRUCTURED_TEMPERATURE,
        }
    return {
        "max_tokens": limit,
        **(
            {"reasoning_effort": "low"}
            if deepseek
            else {"temperature": MODEL_STRUCTURED_TEMPERATURE}
        ),
    }


def streaming(model):
    return not model.lower().split("/")[-1].startswith("mimo-")
