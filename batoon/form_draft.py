"""Immutable step-by-step validation for a developer-owned form schema."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal, NoReturn, TypeVar, cast

from .client import Bot
from .form_schema import FormSchema, _key
from .forms import FormField, FormReason, _MAX_INTEGER
from .models import Message
from .prompt_binding import PromptBinding, PromptResult

_Value = int | str
_ValueT = TypeVar("_ValueT", bound=_Value)
_RawT = TypeVar("_RawT")
_Rule = FormField[int] | FormField[str]
_Reason = Literal["invalid_input", "draft_too_large", "complete"]
_ReplyReason = _Reason | Literal["wrong_target", "wrong_actor"]
_MAX_BYTES = 128 * 1024


def _schema_copy(schema: FormSchema) -> FormSchema:
    if type(schema) is not FormSchema:
        raise TypeError("FormDraft requires a native FormSchema.")
    try:
        entries = schema._fields
    except AttributeError:
        raise ValueError("FormDraft requires an initialized schema.") from None
    if type(entries) is not tuple or not 1 <= len(entries) <= 32:
        raise ValueError("FormDraft requires a valid bounded schema.")
    rules: dict[str, _Rule] = {}
    for key, rule in entries:
        name, _ = _key(key)
        if name in rules:
            raise ValueError("FormDraft schema keys must be distinct.")
        rules[name] = rule
    return FormSchema(rules)


def _canonical(rule: _Rule, value: object) -> tuple[_Value, int]:
    if type(value) is int:
        if not -_MAX_INTEGER <= value <= _MAX_INTEGER:
            raise ValueError("FormDraft integer exceeds its canonical range.")
        raw = str(value)
    elif type(value) is str:
        raw = value
    else:
        raise TypeError("FormDraft values must be plain strings or integers.")
    result = rule.parse(raw)
    if not result.ok or type(result.value) is not type(value) or result.value != value:
        raise ValueError("FormDraft restored values must already be canonical for their fields.")
    return value, len(raw.encode("utf-8"))


@dataclass(frozen=True, slots=True, init=False)
class FormDraftStep:
    """A local submission or correction; on rejection no new draft is returned."""

    draft: FormDraft | None = field(repr=False)
    key: str | None = field(repr=False)
    reason: _Reason | None
    field_reason: FormReason | None

    def __init__(self) -> None:
        raise TypeError("Use FormDraft.submit or FormDraft.revise to obtain a step.")

    @classmethod
    def _create(
        cls, draft: FormDraft | None, key: str | None, reason: _Reason | None,
        field_reason: FormReason | None = None,
    ) -> FormDraftStep:
        result = object.__new__(cls)
        object.__setattr__(result, "draft", draft)
        object.__setattr__(result, "key", key)
        object.__setattr__(result, "reason", reason)
        object.__setattr__(result, "field_reason", field_reason)
        return result

    @property
    def ok(self) -> bool:
        return self.reason is None

    def __copy__(self) -> FormDraftStep:
        return self

    def __deepcopy__(self, memo: object) -> FormDraftStep:
        return self

    def __getstate__(self) -> NoReturn:
        raise TypeError("FormDraftStep cannot be serialized.")

    def __reduce__(self) -> NoReturn:
        raise TypeError("FormDraftStep cannot be serialized.")

    def __reduce_ex__(self, protocol: object) -> NoReturn:
        raise TypeError("FormDraftStep cannot be serialized.")

    def __setstate__(self, state: object) -> NoReturn:
        raise TypeError("FormDraftStep cannot be restored.")


@dataclass(frozen=True, slots=True, init=False)
class FormDraftReplyStep:
    """A local correlated reply result; on rejection no new draft is returned."""

    draft: FormDraft | None = field(repr=False)
    key: str | None = field(repr=False)
    reason: _ReplyReason | None
    field_reason: FormReason | None

    def __init__(self) -> None:
        raise TypeError("Use FormDraft.submit_reply to obtain a step.")

    @classmethod
    def _create(
        cls, draft: FormDraft | None, key: str | None, reason: _ReplyReason | None,
        field_reason: FormReason | None = None,
    ) -> FormDraftReplyStep:
        result = object.__new__(cls)
        object.__setattr__(result, "draft", draft)
        object.__setattr__(result, "key", key)
        object.__setattr__(result, "reason", reason)
        object.__setattr__(result, "field_reason", field_reason)
        return result

    @property
    def ok(self) -> bool:
        return self.reason is None

    def __copy__(self) -> FormDraftReplyStep:
        return self

    def __deepcopy__(self, memo: object) -> FormDraftReplyStep:
        return self

    def __getstate__(self) -> NoReturn:
        raise TypeError("FormDraftReplyStep cannot be serialized.")

    def __reduce__(self) -> NoReturn:
        raise TypeError("FormDraftReplyStep cannot be serialized.")

    def __reduce_ex__(self, protocol: object) -> NoReturn:
        raise TypeError("FormDraftReplyStep cannot be serialized.")

    def __setstate__(self, state: object) -> NoReturn:
        raise TypeError("FormDraftReplyStep cannot be restored.")


@dataclass(frozen=True, slots=True, init=False, repr=False)
class FormDraft:
    """An ordered, validated prefix of a form; save explicit values yourself.

    A successful submission returns a new draft without changing this one.
    This does not save state, authorize input, or prevent replay.
    """

    _schema: FormSchema = field(repr=False)
    _values: tuple[tuple[str, _Value], ...] = field(repr=False)
    _bytes: int = field(repr=False)

    def __init__(self, schema: FormSchema, *, values: dict[str, _ValueT] | None = None) -> None:
        if hasattr(self, "_schema"):
            raise TypeError("FormDraft cannot be initialized more than once.")
        detached = _schema_copy(schema)
        entries = detached._fields
        if values is not None and type(values) is not dict:
            raise TypeError("FormDraft restored values must be a plain dictionary.")
        count = 0 if values is None else len(values)
        if count > len(entries):
            raise ValueError("FormDraft values must form a configured prefix.")
        prefix = entries[:count]
        expected = {key for key, _ in prefix}
        known: dict[str, object] = {}
        if values is not None:
            for raw_key, value in values.items():
                key, _ = _key(raw_key)
                if key not in expected or len(known) >= count:
                    raise ValueError("FormDraft values must form a configured prefix.")
                known[key] = value
        if known.keys() != expected:
            raise ValueError("FormDraft values must form a configured prefix.")
        copied: list[tuple[str, _Value]] = []
        total = 0
        for key, rule in prefix:
            canonical, size = _canonical(rule, known[key])
            total += len(key.encode("utf-8")) + size
            if total > _MAX_BYTES:
                raise ValueError("FormDraft exceeds its canonical text budget.")
            copied.append((key, canonical))
        object.__setattr__(self, "_schema", detached)
        object.__setattr__(self, "_values", tuple(copied))
        object.__setattr__(self, "_bytes", total)

    @property
    def values(self) -> dict[str, _Value]:
        return dict(self._values)

    @property
    def next_key(self) -> str | None:
        index = len(self._values)
        return None if index == len(self._schema._fields) else self._schema._fields[index][0]

    @property
    def complete(self) -> bool:
        return self.next_key is None

    def __repr__(self) -> str:
        return f"FormDraft(filled={len(self._values)}, total={len(self._schema._fields)})"

    def rewind(self, key: str) -> FormDraft:
        """Return a new draft before an already-filled field; discard it and all later values."""
        name, _ = _key(key)
        for index, (stored, _) in enumerate(self._values):
            if stored == name:
                prefix = self._values[:index]
                total = sum(
                    len(field_key.encode("utf-8")) + len(str(value).encode("utf-8"))
                    for field_key, value in prefix
                )
                draft = object.__new__(FormDraft)
                object.__setattr__(draft, "_schema", self._schema)
                object.__setattr__(draft, "_values", prefix)
                object.__setattr__(draft, "_bytes", total)
                return draft
        raise ValueError("FormDraft rewind requires an already-filled field.")

    def revise(self, key: str, raw: object) -> FormDraftStep:
        """Validate one filled field again, retaining all other answers and order.

        No condition is inferred between fields; use rewind() instead if
        changing this answer should invalidate or recalculate later answers.
        """
        name, _ = _key(key)
        for index, (stored, previous) in enumerate(self._values):
            if stored != name:
                continue
            rule = self._schema._fields[index][1]
            parsed = rule.parse(raw)
            canonical = parsed.value
            if not parsed.ok or canonical is None:
                return FormDraftStep._create(None, name, "invalid_input", parsed.reason)
            total = self._bytes - len(str(previous).encode("utf-8")) + len(str(canonical).encode("utf-8"))
            if total > _MAX_BYTES:
                return FormDraftStep._create(None, name, "draft_too_large")
            draft = object.__new__(FormDraft)
            object.__setattr__(draft, "_schema", self._schema)
            object.__setattr__(draft, "_values", (*self._values[:index], (name, canonical), *self._values[index + 1:]))
            object.__setattr__(draft, "_bytes", total)
            return FormDraftStep._create(draft, name, None)
        raise ValueError("FormDraft revise requires an already-filled field.")

    def revise_many(self, changes: dict[str, _RawT]) -> FormDraftStep:
        """Atomically validate raw corrections to several already-filled fields.

        Supply a nonempty plain dictionary of exact filled keys. Apply their
        existing rules in schema order, and enforce the canonical byte budget
        on the final snapshot, not intermediate answers. On invalid input,
        return the first failed field and no draft; a total-budget failure
        has no single failed key. Success returns a new draft and key=None.

        Preserve the filled prefix, order and all unmodified answers.
        No cross-field dependency, authorization, persistence or I/O
        is inferred or performed; use rewind() for dependent answers.
        """
        if type(changes) is not dict:
            raise TypeError("FormDraft revisions must be a plain dictionary.")
        if not 1 <= len(changes) <= len(self._values):
            raise ValueError("FormDraft revisions require one or more already-filled fields.")
        filled = {key for key, _ in self._values}
        supplied: dict[str, object] = {}
        for raw_key, raw_value in changes.items():
            key, _ = _key(raw_key)
            if key not in filled or key in supplied:
                raise ValueError("FormDraft revisions require distinct already-filled fields.")
            supplied[key] = raw_value
        if not supplied:
            raise ValueError("FormDraft revisions require one or more already-filled fields.")

        total = self._bytes
        updated: list[tuple[str, _Value]] = []
        for index, (key, previous) in enumerate(self._values):
            if key not in supplied:
                updated.append((key, previous))
                continue
            rule = self._schema._fields[index][1]
            parsed = rule.parse(supplied[key])
            canonical = parsed.value
            if not parsed.ok or canonical is None:
                return FormDraftStep._create(None, key, "invalid_input", parsed.reason)
            total += len(str(canonical).encode("utf-8")) - len(str(previous).encode("utf-8"))
            updated.append((key, canonical))
        if total > _MAX_BYTES:
            return FormDraftStep._create(None, None, "draft_too_large")
        draft = object.__new__(FormDraft)
        object.__setattr__(draft, "_schema", self._schema)
        object.__setattr__(draft, "_values", tuple(updated))
        object.__setattr__(draft, "_bytes", total)
        return FormDraftStep._create(draft, None, None)

    def submit_many(self, values: dict[str, _RawT]) -> FormDraftStep:
        """Atomically submit raw answers for a consecutive prefix of remaining fields.

        Supply between one and 32 answers in a plain dictionary. Its exact keys
        must be the next unfilled fields, with no omissions, regardless of the
        dictionary's order. Validate in schema order using the same rules and
        canonical byte budget as submit(). Invalid input or a budget failure
        identifies the first rejected field without returning a partial draft.
        A complete draft returns reason="complete". A successful batch returns
        a new draft and key=None, preserving all previously accepted answers.

        This does not infer cross-field dependencies, authorize the sender,
        persist anything, or perform I/O. Use revise_many() for corrections.
        """
        if type(values) is not dict:
            raise TypeError("FormDraft submissions must be a plain dictionary.")
        count = len(values)
        if not 1 <= count <= 32:
            raise ValueError("FormDraft submissions require between one and 32 answers.")
        index = len(self._values)
        if index == len(self._schema._fields):
            return FormDraftStep._create(None, None, "complete")
        remaining = self._schema._fields[index:index + count]
        if len(remaining) != count:
            raise ValueError("FormDraft submissions must match the next unfilled fields.")
        expected = {key for key, _ in remaining}
        supplied: dict[str, object] = {}
        for raw_key, raw_value in values.items():
            key, _ = _key(raw_key)
            if key not in expected or key in supplied:
                raise ValueError("FormDraft submissions must match the next unfilled fields.")
            supplied[key] = raw_value
        if supplied.keys() != expected:
            raise ValueError("FormDraft submissions must match the next unfilled fields.")

        total = self._bytes
        accepted: list[tuple[str, _Value]] = []
        for key, rule in remaining:
            parsed = rule.parse(supplied[key])
            canonical = parsed.value
            if not parsed.ok or canonical is None:
                return FormDraftStep._create(None, key, "invalid_input", parsed.reason)
            total += len(key.encode("utf-8")) + len(str(canonical).encode("utf-8"))
            if total > _MAX_BYTES:
                return FormDraftStep._create(None, key, "draft_too_large")
            accepted.append((key, canonical))
        draft = object.__new__(FormDraft)
        object.__setattr__(draft, "_schema", self._schema)
        object.__setattr__(draft, "_values", (*self._values, *accepted))
        object.__setattr__(draft, "_bytes", total)
        return FormDraftStep._create(draft, None, None)

    def submit(self, value: object) -> FormDraftStep:
        index = len(self._values)
        if index == len(self._schema._fields):
            return FormDraftStep._create(None, None, "complete")
        key, rule = self._schema._fields[index]
        parsed = rule.parse(value)
        canonical = parsed.value
        if not parsed.ok or canonical is None:
            return FormDraftStep._create(None, key, "invalid_input", parsed.reason)
        return FormDraft._accept(self, key, canonical)

    def _accept(self, key: str, canonical: _Value) -> FormDraftStep:
        total = self._bytes + len(key.encode("utf-8")) + len(str(canonical).encode("utf-8"))
        if total > _MAX_BYTES:
            return FormDraftStep._create(None, key, "draft_too_large")
        draft = object.__new__(FormDraft)
        object.__setattr__(draft, "_schema", self._schema)
        object.__setattr__(draft, "_values", (*self._values, (key, canonical)))
        object.__setattr__(draft, "_bytes", total)
        return FormDraftStep._create(draft, key, None)

    def bind_prompt(self, prompt: Message, *, user_id: int) -> FormDraftPromptBinding:
        """Bind this draft's next field to an ordinary reported prompt receipt.

        Capture the exact reported bot/chat/message/topic (including the
        absence of a topic) using PromptBinding.from_message(). The actor is
        always explicit. A completed draft cannot bind another field.
        """
        index = len(self._values)
        if index == len(self._schema._fields):
            raise ValueError("A completed FormDraft has no next field to bind.")
        key, rule = self._schema._fields[index]
        binding: PromptBinding[int] | PromptBinding[str]
        if rule._kind == "integer":
            binding = PromptBinding.from_message(prompt, user_id=user_id, field=cast(FormField[int], rule))
        else:
            binding = PromptBinding.from_message(prompt, user_id=user_id, field=cast(FormField[str], rule))
        return FormDraftPromptBinding._create(self, key, binding)

    def submit_reply(
        self, message: Message, *, bot: Bot, chat_id: int, prompt_id: int,
        user_id: int, thread_id: int | None = None,
    ) -> FormDraftReplyStep:
        """Match a reported reply to the current prompt and validate the next field."""
        index = len(self._values)
        if index == len(self._schema._fields):
            return FormDraftReplyStep._create(None, None, "complete")
        key, rule = self._schema._fields[index]
        decoded: PromptResult[int] | PromptResult[str]
        if rule._kind == "integer":
            decoded = PromptBinding(
                bot, chat_id=chat_id, prompt_id=prompt_id, user_id=user_id,
                thread_id=thread_id, field=cast(FormField[int], rule),
            ).decode(message)
        else:
            decoded = PromptBinding(
                bot, chat_id=chat_id, prompt_id=prompt_id, user_id=user_id,
                thread_id=thread_id, field=cast(FormField[str], rule),
            ).decode(message)
        if decoded.reason is not None:
            return FormDraftReplyStep._create(None, key, decoded.reason, decoded.field_reason)
        canonical = decoded.value
        assert canonical is not None
        step = FormDraft._accept(self, key, canonical)
        return FormDraftReplyStep._create(step.draft, step.key, step.reason, step.field_reason)

    def __copy__(self) -> FormDraft:
        return self

    def __deepcopy__(self, memo: object) -> FormDraft:
        return self

    def __getstate__(self) -> NoReturn:
        raise TypeError("FormDraft cannot be serialized.")

    def __reduce__(self) -> NoReturn:
        raise TypeError("FormDraft cannot be serialized.")

    def __reduce_ex__(self, protocol: object) -> NoReturn:
        raise TypeError("FormDraft cannot be serialized.")

    def __setstate__(self, state: object) -> NoReturn:
        raise TypeError("FormDraft cannot be restored.")


@dataclass(frozen=True, slots=True, init=False, repr=False)
class FormDraftPromptBinding:
    """One immutable draft and its next field's reported prompt receipt.

    submit() reuses PromptBinding's local reported metadata correlation and
    current field validation, then the draft's normal canonical byte budget.
    A successful submission returns a new draft; this binding is not consumed.
    The caller must independently authorize and atomically persist changes,
    then bind the new draft to its next prompt. No identity/authentication,
    freshness, replay prevention, implicit reply, storage or I/O occurs.
    """

    _draft: FormDraft = field(repr=False)
    _key: str = field(repr=False)
    _binding: PromptBinding[int] | PromptBinding[str] = field(repr=False)

    def __init__(self) -> None:
        raise TypeError("Use FormDraft.bind_prompt() to create a binding.")

    @classmethod
    def _create(
        cls, draft: FormDraft, key: str, binding: PromptBinding[int] | PromptBinding[str],
    ) -> FormDraftPromptBinding:
        result = object.__new__(cls)
        object.__setattr__(result, "_draft", draft)
        object.__setattr__(result, "_key", key)
        object.__setattr__(result, "_binding", binding)
        return result

    def __repr__(self) -> str:
        return "FormDraftPromptBinding()"

    def submit(self, message: Message) -> FormDraftReplyStep:
        """Validate a reported reply and return the usual immutable draft step."""
        decoded = self._binding.decode(message)
        if decoded.reason is not None:
            return FormDraftReplyStep._create(None, self._key, decoded.reason, decoded.field_reason)
        canonical = decoded.value
        assert canonical is not None
        step = FormDraft._accept(self._draft, self._key, canonical)
        return FormDraftReplyStep._create(step.draft, step.key, step.reason, step.field_reason)

    def __copy__(self) -> FormDraftPromptBinding:
        return self

    def __deepcopy__(self, memo: object) -> FormDraftPromptBinding:
        return self

    def __getstate__(self) -> NoReturn:
        raise TypeError("FormDraftPromptBinding cannot be serialized.")

    def __reduce_ex__(self, protocol: object) -> NoReturn:
        raise TypeError("FormDraftPromptBinding cannot be serialized.")

    def __reduce__(self) -> NoReturn:
        raise TypeError("FormDraftPromptBinding cannot be serialized.")

    def __setstate__(self, state: object) -> NoReturn:
        raise TypeError("FormDraftPromptBinding cannot be restored.")
