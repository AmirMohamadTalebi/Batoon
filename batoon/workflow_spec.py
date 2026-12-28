"""Ordered local previews of a bounded list of declarative v1 message rules."""
import json
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any, Literal, Self, cast, NoReturn

from .action_spec import ActionSpec, _action_palette, _json_nesting_is_bounded
from .filter_spec import FilterSpec, _CHAT_TYPES, _MAX_FILTER_JSON_DEPTH, _MEDIA_KINDS, _filter_palette, _media_kind_list
from .filters import MessageFilter
from .models import Message, WebAppData, _MediaKind


_MAX_FIXTURE_TEXT = 4096
_MAX_RULES = 16
_MAX_CASES = 64
_CaseMismatch = Literal["rule", "action"]
_MAX_JSON_BYTES = 512 * 1024
_MAX_WORKFLOW_JSON_DEPTH = _MAX_FILTER_JSON_DEPTH + 3  # Workflow object, rules array and rule object.


def _fields(raw: object, a: str, b: str) -> dict[str, Any]:
    if (type(raw) is not dict or len(raw) != 2 or any(type(k) is not str for k in raw)
            or raw.keys() != {a, b}):
        raise ValueError("Missing or unsupported workflow fields.")
    return raw


def _json_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    obj = {}
    for k, v in pairs:
        if k in obj:
            raise ValueError("Duplicate workflow document field.")
        obj[k] = v
    return obj


@dataclass(frozen=True, slots=True, repr=False)
class _ChatFixture:
    type: str


@dataclass(frozen=True, slots=True, repr=False)
class _MessageFixture:
    text: str | None
    chat: _ChatFixture
    web_app_data: WebAppData | None
    media_types: tuple[_MediaKind, ...]
    caption: str | None

    @classmethod
    def parse(cls, raw: object) -> Self:
        if (type(raw) is not dict or not 2 <= len(raw) <= 5
                or any(type(k) is not str for k in raw)
                or not {"text", "chat_type"} <= raw.keys()
                or not raw.keys() <= {"text", "chat_type", "web_app_data", "media_types", "caption"}):
            raise ValueError("Missing or unsupported workflow fixture fields.")
        obj = raw
        chat_type, text = obj["chat_type"], obj["text"]
        if type(chat_type) is not str or chat_type not in _CHAT_TYPES:
            raise ValueError("Unsupported synthetic chat type.")
        if text is not None and (type(text) is not str or len(text) > _MAX_FIXTURE_TEXT
                                 or any(0xD800 <= ord(c) <= 0xDFFF for c in text)):
            raise ValueError("Invalid synthetic message text.")
        web_data = obj.get("web_app_data")
        if web_data is not None and (type(web_data) is not str or len(web_data) > _MAX_FIXTURE_TEXT
                                     or any(0xD800 <= ord(c) <= 0xDFFF for c in web_data)):
            raise ValueError("Invalid synthetic Mini App data.")
        media = _media_kind_list(obj.get("media_types", []), allow_empty=True)
        caption = obj.get("caption")
        if caption is not None and (type(caption) is not str or len(caption) > _MAX_FIXTURE_TEXT
                                    or any(0xD800 <= ord(c) <= 0xDFFF for c in caption)):
            raise ValueError("Invalid synthetic message caption.")
        return cls(text, _ChatFixture(chat_type), WebAppData(web_data) if web_data is not None else None,
                   media, caption)


@dataclass(frozen=True, slots=True, init=False)
class WorkflowCaseReport:
    """Only counts and 1-based mismatches for local synthetic cases."""

    total: int
    passed: int
    mismatches: tuple[tuple[int, _CaseMismatch], ...]

    def __init__(self) -> None:
        raise TypeError("Use WorkflowSpec.check_cases to obtain a report.")

    @classmethod
    def _create(cls, total: int, mismatches: tuple[tuple[int, _CaseMismatch], ...]) -> Self:
        result = object.__new__(cls)
        object.__setattr__(result, "total", total)
        object.__setattr__(result, "passed", total - len(mismatches))
        object.__setattr__(result, "mismatches", mismatches)
        return result

    @property
    def ok(self) -> bool:
        return not self.mismatches

    def __copy__(self) -> Self:
        return self

    def __deepcopy__(self, memo: object) -> Self:
        return self

    def __reduce_ex__(self, protocol: object) -> NoReturn:
        raise TypeError("Workflow case reports cannot be serialized.")

    def __setstate__(self, state: object) -> None:
        raise TypeError("Workflow case reports cannot be restored.")


@dataclass(frozen=True, slots=True, init=False)
class WorkflowSpec:
    """Immutable dual-spec rules. Preview is symbolic; this object has no run method."""
    _rules: tuple[tuple[FilterSpec, ActionSpec], ...] = field(repr=False)

    def __init__(self, document: object):
        if hasattr(self, "_rules"):
            raise TypeError("WorkflowSpec cannot be initialized more than once.")
        root = _fields(document, "schema_version", "rules")
        if type(root["schema_version"]) is not int or root["schema_version"] != 1:
            raise ValueError("Unsupported workflow schema version.")
        rows = root["rules"]
        if type(rows) is not list or not 1 <= len(rows) <= _MAX_RULES:
            raise ValueError("Workflow requires 1 to 16 ordered rules.")
        parsed = []
        for raw in rows:
            row = _fields(raw, "filter", "action")
            condition = FilterSpec.from_dict(row["filter"])
            action = ActionSpec.from_dict(row["action"])
            parsed.append((condition, action))
        object.__setattr__(self, "_rules", tuple(parsed))
        if len(self.to_json().encode("utf-8")) > _MAX_JSON_BYTES:
            raise ValueError("Workflow exceeds the 512 KiB size limit.")

    @staticmethod
    def capabilities() -> dict[str, Any]:
        """Fresh JSON-safe metadata about v1 preview blocks; not a workflow or a validator."""
        return {
            "schema_version": 1,
            "max_json_bytes": _MAX_JSON_BYTES,
            "rules": {"min_items": 1, "max_items": _MAX_RULES, "match": "first"},
            "filter": _filter_palette(),
            "action": _action_palette(),
            "fixture": {
                "text": {"type": "string", "nullable": True, "required": True,
                         "max_codepoints": _MAX_FIXTURE_TEXT},
                "chat_type": {"type": "string", "required": True, "choices": list(_CHAT_TYPES)},
                "web_app_data": {"type": "string", "nullable": True, "required": False,
                                 "max_codepoints": _MAX_FIXTURE_TEXT},
                "media_types": {"type": "array", "items": "string", "required": False,
                                "choices": list(_MEDIA_KINDS), "min_items": 0, "max_items": 7,
                                "unique_items": True, "default": []},
                "caption": {"type": "string", "nullable": True, "required": False,
                            "max_codepoints": _MAX_FIXTURE_TEXT},
            },
        }

    @classmethod
    def from_rules(cls, *rules: tuple[FilterSpec, ActionSpec]) -> Self:
        """Build an ordered preview from one to sixteen (filter, action) pairs."""
        if not 1 <= len(rules) <= _MAX_RULES:
            raise ValueError("Workflow requires 1 to 16 ordered rules.")
        for pair in rules:
            if (type(pair) is not tuple or len(pair) != 2
                    or type(pair[0]) is not FilterSpec or type(pair[1]) is not ActionSpec):
                raise ValueError("Each workflow rule must be a (FilterSpec, ActionSpec) tuple.")
        return cls({"schema_version": 1, "rules": [
            {"filter": condition.to_dict(), "action": action.to_dict()}
            for condition, action in rules
        ]})

    @classmethod
    def from_dict(cls, document: dict[str, Any]) -> Self:
        return cls(document)

    @classmethod
    def from_json(cls, text: str) -> Self:
        if type(text) is not str or len(text) > _MAX_JSON_BYTES:
            raise ValueError("Expected a workflow JSON string no larger than 512 KiB.")
        try:
            if (len(text.encode("utf-8")) > _MAX_JSON_BYTES
                    or not _json_nesting_is_bounded(text, _MAX_WORKFLOW_JSON_DEPTH)):
                raise ValueError
            doc = json.loads(text, object_pairs_hook=_json_object)
        except (ValueError, RecursionError):
            pass
        else:
            return cls(doc)
        raise ValueError("Invalid or oversized workflow JSON.")

    def to_dict(self) -> dict[str, Any]:
        return {"schema_version": 1, "rules": [
            {"filter": f.to_dict(), "action": a.to_dict()} for f, a in self._rules
        ]}

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, separators=(",", ":"))

    def _matching_rules(
        self, sample: _MessageFixture, *, compiled: dict[int, MessageFilter] | None = None,
    ) -> Iterator[tuple[int, ActionSpec]]:
        for position, (condition, action) in enumerate(self._rules, 1):
            # The fixed v1 compiler constructs stateless predicates from immutable
            # descriptions. For a batch, reuse only reached positions; never cache
            # decisions or fixtures. Single-sample calls continue compiling lazily.
            predicate = compiled.get(position) if compiled is not None else None
            if predicate is None:
                predicate = condition.compile()
                if compiled is not None:
                    compiled[position] = predicate
            # Supply only the synthetic fields used by FilterSpec v1 predicates,
            # deliberately NOT a real Message with a Bot, IDs or methods.
            if predicate.matches(cast(Message, sample)):
                yield position, action

    def preview(self, fixture: dict[str, Any]) -> dict[str, Any]:
        """First matching rule (1-based), or no action; never invoke an application handler."""
        match = next(self._matching_rules(_MessageFixture.parse(fixture)), None)
        if match is None:
            return {"matched_rule": None, "action": None}
        position, action = match
        return {"matched_rule": position, "action": action.preview()}

    def matching_rules(self, fixture: dict[str, Any]) -> tuple[int, ...]:
        """Return all 1-based matching positions for one synthetic sample, without actions."""
        return tuple(position for position, _ in self._matching_rules(_MessageFixture.parse(fixture)))


    def check_cases(
        self, *cases: tuple[dict[str, Any], int | None, ActionSpec | None],
    ) -> WorkflowCaseReport:
        """Check 1–64 synthetic first-match cases, without invoking handlers.

        Each tuple is (fixture, expected 1-based rule or None, expected
        ActionSpec or None). Validate every case before any comparison.
        A mismatch reports only its case position and whether the rule or
        action differed; a wrong rule takes precedence. No raw cases or
        actions are retained in the report. Nothing is sent or authorized.
        """
        if type(self) is not WorkflowSpec:
            raise TypeError("Workflow case checks require a native WorkflowSpec.")
        if not 1 <= len(cases) <= _MAX_CASES:
            raise ValueError("Workflow requires 1 to 64 synthetic cases.")
        parsed: list[tuple[_MessageFixture, int | None, ActionSpec | None]] = []
        for case in cases:
            if type(case) is not tuple or len(case) != 3:
                raise ValueError("Each workflow case must be a three-item tuple.")
            fixture, position, action = case
            sample = _MessageFixture.parse(fixture)
            if position is None:
                if action is not None:
                    raise ValueError("Invalid expected workflow result.")
                parsed.append((sample, None, None))
                continue
            if (type(position) is not int or not 1 <= position <= _MAX_RULES
                    or type(action) is not ActionSpec):
                raise ValueError("Invalid expected workflow result.")
            try:
                expected = ActionSpec.from_dict(action.to_dict())
            except (AttributeError, TypeError, ValueError):
                pass
            else:
                parsed.append((sample, position, expected))
                continue
            raise ValueError("Invalid expected workflow action.")
        mismatches: list[tuple[int, _CaseMismatch]] = []
        # The cache belongs to this validated batch only, not the WorkflowSpec.
        compiled: dict[int, MessageFilter] = {}
        for index, (sample, expected_rule, expected_action) in enumerate(parsed, 1):
            match = next(WorkflowSpec._matching_rules(self, sample, compiled=compiled), None)
            rule_position, actual_action = match if match is not None else (None, None)
            if rule_position != expected_rule:
                mismatches.append((index, "rule"))
            elif actual_action != expected_action:
                mismatches.append((index, "action"))
        return WorkflowCaseReport._create(len(parsed), tuple(mismatches))
