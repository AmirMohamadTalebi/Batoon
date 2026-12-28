"""Strict, local version-1 message filter descriptions. No Python object reconstruction."""
import json
from dataclasses import dataclass, field
from typing import Any, Self, cast, get_args

from . import filters
from .action_spec import _json_nesting_is_bounded
from .models import _MediaKind

_MAX_JSON_BYTES = 256 * 1024
_MAX_DEPTH = 8
_MAX_FILTER_JSON_DEPTH = 2 * _MAX_DEPTH + 1  # Includes the deepest media kinds array.
_MAX_CHILDREN = 8
_MAX_NODES = 64
_MAX_TEXT = 512
_MAX_CAPTION_COMMAND_NAME = 128
_TEXT_OPS = (
    "text_exact", "text_contains", "text_starts_with", "text_ends_with", "web_app_data_exact",
    "caption_exact", "caption_contains", "caption_starts_with", "caption_ends_with",
)
_PERSIAN_OPS = ("persian_text_exact", "persian_caption_exact")
_GROUP_OPS = ("and", "or")
_CHAT_TYPES = ("private", "group", "channel", "supergroup")
_MEDIA_KINDS = get_args(_MediaKind)


def _media_kind_list(value: object, *, allow_empty: bool = False) -> tuple[_MediaKind, ...]:
    if type(value) is not list or not (0 if allow_empty else 1) <= len(value) <= 7:
        raise ValueError("Media kinds must be a bounded list.")
    if any(type(kind) is not str or kind not in _MEDIA_KINDS for kind in value):
        raise ValueError("Media kinds must be supported plain strings.")
    if len(set(value)) != len(value):
        raise ValueError("Media kinds must be distinct.")
    return cast(tuple[_MediaKind, ...], tuple(value))


def _filter_palette() -> dict[str, Any]:
    """Field descriptors exclude the discriminator (the operator key itself)."""
    operators = {
        op: {
            "value": {"type": "string", "required": True, "min_codepoints": 1,
                      "max_codepoints": _MAX_TEXT},
            "ignore_case": {"type": "boolean", "required": False, "default": False},
        } for op in _TEXT_OPS
    }
    for op in _PERSIAN_OPS:
        operators[op] = {
            "value": {"type": "string", "required": True, "min_codepoints": 1,
                      "max_codepoints": _MAX_TEXT},
        }
    operators["media_types"] = {
        "kinds": {"type": "array", "items": "string", "required": True,
                  "choices": list(_MEDIA_KINDS), "min_items": 1, "max_items": 7, "unique_items": True},
        "exact": {"type": "boolean", "required": False, "default": False},
    }
    operators["command_for"] = {
        "username": {"type": "string", "required": True, "min_codepoints": 1, "max_codepoints": 128},
        "include_unaddressed": {"type": "boolean", "required": False, "default": True},
    }
    operators["caption_command"] = {
        "name": {"type": "string", "required": True, "min_codepoints": 1,
                 "max_codepoints": _MAX_CAPTION_COMMAND_NAME},
        "username": {"type": "string", "nullable": True, "required": False, "default": None,
                     "min_codepoints": 1, "max_codepoints": 128},
    }
    operators["chat_type"] = {
        "value": {"type": "string", "required": True, "choices": list(_CHAT_TYPES)},
    }
    operators["not"] = {"child": {"type": "filter_node", "required": True}}
    for op in _GROUP_OPS:
        operators[op] = {"children": {"type": "array", "items": "filter_node", "required": True,
                                      "min_items": 1, "max_items": _MAX_CHILDREN}}
    return {"operators": operators, "max_depth": _MAX_DEPTH, "max_nodes": _MAX_NODES,
            "max_json_bytes": _MAX_JSON_BYTES}


def _object(value: object) -> dict[str, Any]:
    # Do not call mapping adapters, iterators or user-defined comparisons.
    if type(value) is not dict or len(value) > 3 or any(type(k) is not str for k in value):
        raise ValueError("Expected a plain filter object with supported fields.")
    return value


def _canonical(document: object) -> dict[str, Any]:
    doc = _object(document)
    if doc.keys() != {"schema_version", "filter"}:
        raise ValueError("A filter document requires exactly schema_version and filter.")
    if type(doc["schema_version"]) is not int or doc["schema_version"] != 1:
        raise ValueError("Unsupported filter schema version.")
    count = 0

    def visit(raw: object, depth: int) -> dict[str, Any]:
        nonlocal count
        count += 1
        if depth > _MAX_DEPTH or count > _MAX_NODES:
            raise ValueError("Filter tree exceeds the size or depth limit.")
        node = _object(raw)
        op = node.get("op")
        if type(op) is not str:
            raise ValueError("A filter operator must be a string.")
        if op in _TEXT_OPS or op in _PERSIAN_OPS:
            if op in _PERSIAN_OPS:
                if node.keys() != {"op", "value"}:
                    raise ValueError("Persian text/caption matching requires exactly one value.")
            elif node.keys() not in ({"op", "value"}, {"op", "value", "ignore_case"}):
                raise ValueError("Invalid fields on text filter.")
            text = node["value"]
            if type(text) is not str or not 1 <= len(text) <= _MAX_TEXT:
                raise ValueError("Filter text must contain 1 to 512 characters.")
            if any(0xD800 <= ord(ch) <= 0xDFFF for ch in text):
                raise ValueError("Filter text must contain valid Unicode.")
            if op in _PERSIAN_OPS:
                return {"op": op, "value": text}
            option = node.get("ignore_case", False)
            if type(option) is not bool:
                raise ValueError("ignore_case must be a boolean.")
            return {"op": op, "value": text, "ignore_case": option}
        if op == "media_types":
            if node.keys() not in ({"op", "kinds"}, {"op", "kinds", "exact"}):
                raise ValueError("Media types requires kinds and optional exact.")
            kinds = _media_kind_list(node["kinds"])
            exact = node.get("exact", False)
            if type(exact) is not bool:
                raise ValueError("exact must be a boolean.")
            return {"op": op, "kinds": list(kinds), "exact": exact}
        if op == "command_for":
            if node.keys() not in ({"op", "username"}, {"op", "username", "include_unaddressed"}):
                raise ValueError("command_for requires a username and optional include_unaddressed.")
            username = node["username"]
            if filters._bounded_sender_label(username) is None or not filters._is_bare_username(username):
                raise ValueError("Command username must be a valid bounded bare username.")
            include = node.get("include_unaddressed", True)
            if type(include) is not bool:
                raise ValueError("include_unaddressed must be a boolean.")
            return {"op": op, "username": username, "include_unaddressed": include}
        if op == "caption_command":
            if node.keys() not in ({"op", "name"}, {"op", "name", "username"}):
                raise ValueError("Caption command requires a name and optional username.")
            name = node["name"]
            if (type(name) is not str or len(name) > _MAX_CAPTION_COMMAND_NAME
                    or not filters._is_local_command_token(name)):
                raise ValueError("Caption command name must be a bounded valid local command key.")
            username = node.get("username")
            if username is not None and (filters._bounded_sender_label(username) is None
                                         or not filters._is_bare_username(username)):
                raise ValueError("Caption command username must be a bounded valid bare username.")
            return {"op": op, "name": name, "username": username}
        if op == "chat_type":
            if (node.keys() != {"op", "value"} or type(node["value"]) is not str
                    or node["value"] not in _CHAT_TYPES):
                raise ValueError("chat_type requires one supported chat type.")
            return {"op": op, "value": node["value"]}
        if op == "not":
            if node.keys() != {"op", "child"}:
                raise ValueError("not requires exactly one child.")
            return {"op": op, "child": visit(node["child"], depth + 1)}
        if op in _GROUP_OPS:
            if node.keys() != {"op", "children"}:
                raise ValueError("and/or require a children array.")
            children = node["children"]
            if type(children) is not list or not 1 <= len(children) <= _MAX_CHILDREN:
                raise ValueError("and/or require 1 to 8 children.")
            return {"op": op, "children": [visit(child, depth + 1) for child in children]}
        raise ValueError("Unsupported filter operator.")

    return {"schema_version": 1, "filter": visit(doc["filter"], 1)}


def _pairs(items: list[tuple[str, object]]) -> dict[str, object]:
    obj = {}
    for key, value in items:
        if key in obj:
            raise ValueError("Repeated field in filter document.")
        obj[key] = value
    return obj


def _compile(node: dict[str, Any]) -> filters.MessageFilter:
    op = node["op"]
    if op == "text_exact":
        return filters.text(node["value"], ignore_case=node["ignore_case"])
    if op == "web_app_data_exact":
        return filters.web_app_data(node["value"], ignore_case=node["ignore_case"])
    if op == "text_contains":
        return filters.text(contains=node["value"], ignore_case=node["ignore_case"])
    if op == "text_starts_with":
        return filters.text(starts_with=node["value"], ignore_case=node["ignore_case"])
    if op == "text_ends_with":
        return filters.text(ends_with=node["value"], ignore_case=node["ignore_case"])
    if op == "caption_exact":
        return filters.caption(node["value"], ignore_case=node["ignore_case"])
    if op == "caption_contains":
        return filters.caption(contains=node["value"], ignore_case=node["ignore_case"])
    if op == "caption_starts_with":
        return filters.caption(starts_with=node["value"], ignore_case=node["ignore_case"])
    if op == "caption_ends_with":
        return filters.caption(ends_with=node["value"], ignore_case=node["ignore_case"])
    if op == "persian_text_exact":
        return filters.persian_text(node["value"])
    if op == "persian_caption_exact":
        return filters.persian_caption(node["value"])
    if op == "media_types":
        return filters.media_types(*node["kinds"], exact=node["exact"])
    if op == "command_for":
        return filters.command_for(node["username"], include_unaddressed=node["include_unaddressed"])
    if op == "caption_command":
        return filters.caption_command(node["name"], username=node["username"])
    if op == "chat_type":
        return filters.chat_type(node["value"])
    if op == "not":
        return ~_compile(node["child"])
    if op in _GROUP_OPS:
        children = iter(node["children"])
        condition = _compile(next(children))
        for child in children:
            part = _compile(child)
            condition = condition & part if op == "and" else condition | part
        return condition
    raise ValueError("Unsupported filter operator.")


@dataclass(frozen=True, slots=True, init=False)
class FilterSpec:
    """An immutable, validated description. Exported JSON contains the configured literals."""
    _json: str = field(repr=False)

    def __init__(self, document: object):
        if hasattr(self, "_json"):
            raise TypeError("FilterSpec cannot be initialized more than once.")
        valid = _canonical(document)
        object.__setattr__(self, "_json", json.dumps(valid, ensure_ascii=False, separators=(",", ":")))

    @classmethod
    def text_exact(cls, value: str, *, ignore_case: bool = False) -> Self:
        """Describe an exact text match."""
        return cls({"schema_version": 1, "filter": {
            "op": "text_exact", "value": value, "ignore_case": ignore_case,
        }})

    @classmethod
    def text_contains(cls, value: str, *, ignore_case: bool = False) -> Self:
        """Describe a substring match."""
        return cls({"schema_version": 1, "filter": {
            "op": "text_contains", "value": value, "ignore_case": ignore_case,
        }})

    @classmethod
    def text_starts_with(cls, value: str, *, ignore_case: bool = False) -> Self:
        """Describe a literal prefix match without trimming or normalization."""
        return cls({"schema_version": 1, "filter": {
            "op": "text_starts_with", "value": value, "ignore_case": ignore_case,
        }})

    @classmethod
    def text_ends_with(cls, value: str, *, ignore_case: bool = False) -> Self:
        """Describe a literal suffix match without trimming or normalization."""
        return cls({"schema_version": 1, "filter": {
            "op": "text_ends_with", "value": value, "ignore_case": ignore_case,
        }})

    @classmethod
    def web_app_data_exact(cls, value: str, *, ignore_case: bool = False) -> Self:
        """Describe a literal Mini App data match, not JSON interpretation or trust.

        The additive v1 operator is understood by newer readers; older readers
        may reject it as unsupported.
        """
        return cls({"schema_version": 1, "filter": {
            "op": "web_app_data_exact", "value": value, "ignore_case": ignore_case,
        }})

    @classmethod
    def caption_exact(cls, value: str, *, ignore_case: bool = False) -> Self:
        """Describe a literal caption match, not text or a media-type check.

        Additive v1 caption operators may be unsupported by older readers.
        """
        return cls({"schema_version": 1, "filter": {
            "op": "caption_exact", "value": value, "ignore_case": ignore_case,
        }})

    @classmethod
    def caption_contains(cls, value: str, *, ignore_case: bool = False) -> Self:
        """Describe a literal caption substring match."""
        return cls({"schema_version": 1, "filter": {
            "op": "caption_contains", "value": value, "ignore_case": ignore_case,
        }})

    @classmethod
    def caption_starts_with(cls, value: str, *, ignore_case: bool = False) -> Self:
        """Describe a literal caption prefix without trimming or normalization."""
        return cls({"schema_version": 1, "filter": {
            "op": "caption_starts_with", "value": value, "ignore_case": ignore_case,
        }})

    @classmethod
    def caption_ends_with(cls, value: str, *, ignore_case: bool = False) -> Self:
        """Describe a literal caption suffix without trimming or normalization."""
        return cls({"schema_version": 1, "filter": {
            "op": "caption_ends_with", "value": value, "ignore_case": ignore_case,
        }})

    @classmethod
    def persian_text_exact(cls, value: str) -> Self:
        """Whole-text match with only Arabic/Persian yeh and kaf equivalence.

        Additive v1 operator; older readers may reject it. Neither the
        configured value nor received text is rewritten. No case folding.
        """
        return cls({"schema_version": 1, "filter": {
            "op": "persian_text_exact", "value": value,
        }})

    @classmethod
    def persian_caption_exact(cls, value: str) -> Self:
        """Whole-caption match with only Arabic/Persian yeh and kaf equivalence.

        Like persian_text_exact(), this additive v1 operator applies no case
        folding, trimming or other normalization, and never matches text.
        """
        return cls({"schema_version": 1, "filter": {
            "op": "persian_caption_exact", "value": value,
        }})

    @classmethod
    def media_types(cls, *kinds: _MediaKind, exact: bool = False) -> Self:
        """Describe a set of readable media kinds, not file data or authorization."""
        return cls({"schema_version": 1, "filter": {
            "op": "media_types", "kinds": list(kinds), "exact": exact,
        }})

    @classmethod
    def command_for(cls, username: str, *, include_unaddressed: bool = True) -> Self:
        """Describe a bounded local text command destination, not authentication."""
        return cls({"schema_version": 1, "filter": {
            "op": "command_for", "username": username, "include_unaddressed": include_unaddressed,
        }})

    @classmethod
    def caption_command(cls, name: str, *, username: str | None = None) -> Self:
        """Describe a named slash command in the caption, without text fallback.

        Use the local command key (for example ``upload``), at most 128 code
        points; an optional known bare username enables addressed captions.
        Matching is case-insensitive, not command registration, identity
        verification or authorization. Older readers may reject this additive
        v1 operator.
        """
        return cls({"schema_version": 1, "filter": {
            "op": "caption_command", "name": name, "username": username,
        }})

    @classmethod
    def chat_type(cls, value: str) -> Self:
        """Describe an exact private, group, channel, or supergroup match."""
        return cls({"schema_version": 1, "filter": {"op": "chat_type", "value": value}})

    @classmethod
    def from_dict(cls, document: dict[str, Any]) -> Self:
        return cls(document)

    @classmethod
    def from_json(cls, text: str) -> Self:
        if type(text) is not str or len(text) > _MAX_JSON_BYTES:
            raise ValueError("Expected a UTF-8 filter document no larger than 256 KiB.")
        try:
            if (len(text.encode("utf-8")) > _MAX_JSON_BYTES
                    or not _json_nesting_is_bounded(text, _MAX_FILTER_JSON_DEPTH)):
                raise ValueError
            document = json.loads(text, object_pairs_hook=_pairs)
        except (ValueError, RecursionError):
            pass
        else:
            return cls(document)
        raise ValueError("Invalid or oversized filter JSON.")

    def to_dict(self) -> dict[str, Any]:
        """Return a fresh JSON-compatible description; never inspect live predicates."""
        return json.loads(self._json)

    def to_json(self) -> str:
        return self._json

    def compile(self) -> filters.MessageFilter:
        """Construct ordinary filters. Evaluation occurs only when a message is matched."""
        return _compile(self.to_dict()["filter"])
