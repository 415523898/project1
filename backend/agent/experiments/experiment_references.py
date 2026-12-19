def figures(result):
    items = list(result.get("figures") or [])
    for entry in (result.get("methods") or {}).values():
        if isinstance(entry, dict):
            items.extend(entry.get("figures") or [])
    seen = set()
    ordered = []
    for item in items:
        if not isinstance(item, dict) or not item.get("name") or not item.get("url"):
            continue
        key = (item["name"], item["url"])
        if key not in seen:
            seen.add(key)
            ordered.append(item)
    return ordered


def figure_order(result):
    return [
        {"number": index, "name": item["name"]}
        for index, item in enumerate(figures(result), start=1)
    ]
