import json
import re
import uuid
from urllib.parse import urlsplit

from agent.eventlog import SESSION_ID
from config import NOTES_MAX_DOCUMENT_BYTES, NOTES_MAX_REFERENCES

INLINE = {"text", "hardBreak", "noteCitation", "noteInlineFormula"}
BLOCKS = {
    "paragraph",
    "heading",
    "blockquote",
    "horizontalRule",
    "codeBlock",
    "bulletList",
    "orderedList",
    "taskList",
    "noteImage",
    "noteFormula",
    "details",
    "table",
}
CHILDREN = {
    "doc": BLOCKS,
    "paragraph": INLINE,
    "heading": INLINE,
    "detailsSummary": INLINE,
    "blockquote": BLOCKS,
    "detailsContent": BLOCKS,
    "bulletList": {"listItem"},
    "orderedList": {"listItem"},
    "taskList": {"taskItem"},
    "listItem": BLOCKS,
    "taskItem": BLOCKS,
    "codeBlock": {"text"},
    "table": {"tableRow"},
    "tableRow": {"tableCell", "tableHeader"},
    "tableCell": BLOCKS,
    "tableHeader": BLOCKS,
    "details": {"detailsSummary", "detailsContent"},
}
LEAF = {
    "noteInlineFormula",
    "text",
    "hardBreak",
    "horizontalRule",
    "noteFormula",
    "noteImage",
    "noteCitation",
}
REQUIRED_CONTENT = set(CHILDREN) - {"paragraph", "heading", "detailsSummary", "codeBlock"}
MARKS = {"bold", "italic", "underline", "strike", "highlight", "code", "link"}


class NoteError(Exception):
    def __init__(self, message, status=400, code="invalid_note", *, revision=None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.revision = revision


def identifier(value):
    try:
        parsed = uuid.UUID(value)
        if parsed.version == 4 and str(parsed) == value:
            return value
    except (ValueError, AttributeError, TypeError):
        pass
    raise NoteError("笔记或图片编号无效。")


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def check_text(value, limit):
    if not isinstance(value, str) or len(value) > limit or "\x00" in value:
        raise NoteError("文字内容超出范围或格式无效。")
    return value


def safe_link(value):
    href = check_text(value, 2000)
    if "\\" in href or any(character.isspace() or ord(character) < 33 for character in href):
        raise NoteError("链接格式无效。")
    if href.startswith("/") and not href.startswith("//"):
        return href
    try:
        parsed = urlsplit(href)
        if parsed.scheme in {"https", "http"} and parsed.hostname:
            return href
    except ValueError:
        pass
    raise NoteError("请使用站内路径或 HTTP、HTTPS 链接。")


def integer(value, minimum, maximum):
    if type(value) is not int or not minimum <= value <= maximum:
        raise NoteError("笔记数值超出范围。")
    return value


def boolean(value):
    if type(value) is not bool:
        raise NoteError("笔记状态无效。")
    return value


def citation_reference(value):
    if not isinstance(value, dict):
        raise NoteError("会话引用格式无效。")
    session_id = value.get("sessionId")
    if not isinstance(session_id, str) or not SESSION_ID.fullmatch(session_id):
        raise NoteError("会话引用编号无效。")
    return {"sessionId": session_id, "number": integer(value.get("number"), 1, 2**31 - 1)}


def reference_list(value):
    if not isinstance(value, list) or len(value) > NOTES_MAX_REFERENCES:
        raise NoteError(f"每篇笔记最多关联 {NOTES_MAX_REFERENCES} 个会话。")
    references = [citation_reference(item) for item in value]
    if len({item["sessionId"] for item in references}) != len(references) or len(
        {item["number"] for item in references}
    ) != len(references):
        raise NoteError("会话引用或序号重复。")
    return sorted(references, key=lambda item: item["number"])


def _node_attrs(kind, attrs):
    if kind in ("paragraph", "heading"):
        output = {}
        if kind == "heading":
            output["level"] = integer(attrs.get("level", 2), 1, 3)
        alignment = attrs.get("textAlign")
        if alignment in ("center", "right"):
            output["textAlign"] = alignment
        return output
    if kind == "orderedList":
        output = {"start": integer(attrs.get("start", 1), 1, 99999)}
        if attrs.get("type") in ("1", "a", "A", "i", "I"):
            output["type"] = attrs["type"]
        return output
    if kind == "taskItem":
        return {"checked": boolean(attrs.get("checked", False))}
    if kind == "details":
        return {"open": boolean(attrs.get("open", False))}
    if kind == "codeBlock":
        language = attrs.get("language")
        return (
            {"language": language}
            if isinstance(language, str) and re.fullmatch(r"[\w-]{1,30}", language)
            else {}
        )
    if kind == "noteImage":
        return {
            "assetId": identifier(attrs.get("assetId")),
            "caption": check_text(attrs.get("caption", ""), 300),
        }
    if kind in ("noteFormula", "noteInlineFormula"):
        return {"latex": check_text(attrs.get("latex", ""), 4000)}
    if kind == "noteCitation":
        source = citation_reference(attrs)
        if attrs.get("experiment"):
            if not re.fullmatch(r"exp_[0-9a-f]{8,64}", check_text(attrs["experiment"], 68)):
                raise NoteError("实验引用无效。")
            source.update(
                experiment=attrs["experiment"], version=integer(attrs.get("version"), 1, 2**31 - 1)
            )
        elif attrs.get("message"):
            source["message"] = check_text(attrs["message"], 128)
        return source
    if kind in {"tableCell", "tableHeader"}:
        cols = integer(attrs.get("colspan", 1), 1, 20)
        rows = integer(attrs.get("rowspan", 1), 1, 100)
        output = {"colspan": cols, "rowspan": rows}
        width = attrs.get("colwidth")
        if isinstance(width, list) and len(width) == cols:
            output["colwidth"] = [integer(item, 0, 3000) for item in width]
        return output
    return {}


def _marks(value):
    if not isinstance(value, list) or len(value) > len(MARKS):
        raise NoteError("笔记文字格式无效。")
    result = []
    for mark in value:
        if (
            not isinstance(mark, dict)
            or not isinstance(mark.get("type"), str)
            or mark["type"] not in MARKS
        ):
            raise NoteError("笔记文字格式无效。")
        clean = {"type": mark["type"]}
        if mark["type"] == "link":
            attrs = mark.get("attrs")
            if not isinstance(attrs, dict):
                raise NoteError("链接格式无效。")
            clean["attrs"] = {"href": safe_link(attrs.get("href"))}
        result.append(clean)
    return result


def normalize_document(value):
    text = []
    images = []
    citations = set()
    visited = 0

    def clean(node, options, depth):
        nonlocal visited
        visited += 1
        if depth > 32 or visited > 16000:
            raise NoteError("笔记结构过大。")
        if (
            not isinstance(node, dict)
            or not isinstance(node.get("type"), str)
            or node["type"] not in options
        ):
            raise NoteError("笔记包含不支持的内容。")
        kind = node["type"]
        result = {"type": kind}
        if kind == "text":
            value = check_text(node.get("text"), NOTES_MAX_DOCUMENT_BYTES)
            if not value:
                raise NoteError("文字节点为空。")
            result["text"] = value
            text.append(value)
        attrs = node.get("attrs", {})
        if not isinstance(attrs, dict):
            raise NoteError("笔记内容属性无效。")
        attrs = _node_attrs(kind, attrs)
        if attrs:
            result["attrs"] = attrs
        if kind == "noteImage":
            images.append(attrs["assetId"])
            text.extend((" ", attrs["caption"], " "))
        if kind in ("noteFormula", "noteInlineFormula"):
            text.extend((" ", attrs["latex"], " "))
        if kind == "noteCitation":
            citations.add((attrs["sessionId"], attrs["number"]))
            text.append(f"[{attrs['number']}]")
        if kind in {"text", "hardBreak"} and node.get("marks"):
            result["marks"] = _marks(node["marks"])
        children = node.get("content", [])
        if (
            not isinstance(children, list)
            or (kind in LEAF and children)
            or (kind in REQUIRED_CONTENT and not children)
        ):
            raise NoteError("笔记段落结构无效。")
        if children:
            result["content"] = [clean(child, CHILDREN[kind], depth + 1) for child in children]
            order = [child["type"] for child in result["content"]]
            if kind == "details" and order != ["detailsSummary", "detailsContent"]:
                raise NoteError("折叠内容结构无效。")
            if kind in {"listItem", "taskItem"} and order[0] != "paragraph":
                raise NoteError("列表条目结构无效。")
        if kind not in {"text", "doc"}:
            text.append(" ")
        return result

    try:
        encoded = compact(clean(value, {"doc"}, 0))
        size = len(encoded.encode("utf-8"))
    except (UnicodeError, TypeError, RecursionError) as error:
        raise NoteError("笔记内容编码无效。") from error
    if size > NOTES_MAX_DOCUMENT_BYTES:
        raise NoteError("笔记正文过大，请拆成几篇笔记。", 413)
    return encoded, " ".join("".join(text).split()), list(dict.fromkeys(images)), citations


def payload(value):
    if not isinstance(value, dict):
        raise NoteError("笔记请求格式无效。")
    revision = integer(value.get("revision"), 0, 2**53 - 1)
    title = check_text(value.get("title", ""), 120).strip()
    tags = value.get("tags", [])
    if not isinstance(tags, list) or len(tags) > 12:
        raise NoteError("每篇笔记最多添加 12 个标签。")
    unique = {}
    for tag in tags:
        label = check_text(tag, 24).strip()
        if label:
            unique.setdefault(label.casefold(), label)
    pinned = boolean(value.get("pinned", False))
    encoded, plain, images, citations = normalize_document(value.get("body"))
    references = reference_list(value["references"]) if "references" in value else None
    return (
        revision,
        (title, encoded, plain, compact(list(unique.values())), pinned),
        images,
        citations,
        references,
    )
