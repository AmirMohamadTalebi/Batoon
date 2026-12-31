"""Typed validation of already-tokenized positional command arguments."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal, Self, TypeVar, overload

from .command_options import CommandOptionsResult
from .command_tokens import CommandTokens
from .form_schema import FormSchema
from .forms import FormField, FormReason

_Rule = FormField[int] | FormField[str]
_RuleT = TypeVar("_RuleT", bound=_Rule)
_Value = int | str
_Reason = Literal["invalid_tokens", "wrong_count", "invalid_value"]


@dataclass(frozen=True, slots=True, init=False)
class CommandArgumentsResult:
    """Complete canonical arguments or neutral failure, with no raw text retained."""

    _values: tuple[tuple[str, _Value], ...] | None = field(repr=False)
    reason: _Reason | None
    key: str | None = field(repr=False)
    field_reason: FormReason | None

    def __init__(self) -> None:
        raise TypeError("Use CommandArguments.parse() to obtain a result.")

    def __setstate__(self, state: object) -> None:
        raise TypeError("CommandArgumentsResult cannot restore serialized state.")

    @classmethod
    def _create(
        cls, values: tuple[tuple[str, _Value], ...] | None, reason: _Reason | None,
        *, key: str | None = None, field_reason: FormReason | None = None,
    ) -> Self:
        result = object.__new__(cls)
        object.__setattr__(result, "_values", values)
        object.__setattr__(result, "reason", reason)
        object.__setattr__(result, "key", key)
        object.__setattr__(result, "field_reason", field_reason)
        return result

    @property
    def ok(self) -> bool:
        return self.reason is None

    @property
    def values(self) -> dict[str, _Value] | None:
        """Fresh canonical values on success, otherwise None."""
        return None if self._values is None else dict(self._values)


@dataclass(frozen=True, slots=True, init=False)
class CommandArguments:
    """Describe the argument positions with an ordered dictionary of FormField rules."""

    _schema: FormSchema = field(repr=False)

    @overload
    def __init__(self, fields: dict[str, _Rule]) -> None: ...

    @overload
    def __init__(self, fields: dict[str, _RuleT]) -> None: ...

    def __init__(self, fields: dict[str, _RuleT]) -> None:
        if hasattr(self, "_schema"):
            raise TypeError("CommandArguments cannot be initialized more than once.")
        object.__setattr__(self, "_schema", FormSchema(fields))

    def __setstate__(self, state: object) -> None:
        raise TypeError("CommandArguments cannot restore serialized state.")

    def parse(self, tokens: CommandTokens | CommandOptionsResult) -> CommandArgumentsResult:
        """Validate only positions, using the existing lexer and exact arity.

        For an option result, parse only the leftover positional tokens, not
        its named options. Failures return no partial canonical values. This
        does not route a command, authorize the caller or send anything.
        """
        try:
            if type(tokens) is CommandTokens:
                snapshot = CommandTokens(tokens.tokens, tokens.reason)
            elif type(tokens) is CommandOptionsResult and tokens.reason is None:
                snapshot = CommandTokens(tokens.positionals, None)
            else:
                return CommandArgumentsResult._create(None, "invalid_tokens")
        except (AttributeError, TypeError, ValueError):
            return CommandArgumentsResult._create(None, "invalid_tokens")
        parts = snapshot.tokens
        if parts is None:
            return CommandArgumentsResult._create(None, "invalid_tokens")
        entries = self._schema._fields
        if len(parts) != len(entries):
            return CommandArgumentsResult._create(None, "wrong_count")

        values: list[tuple[str, _Value]] = []
        for (key, rule), raw in zip(entries, parts, strict=True):
            parsed = rule.parse(raw)
            if not parsed.ok or parsed.value is None:
                return CommandArgumentsResult._create(None, "invalid_value", key=key, field_reason=parsed.reason)
            values.append((key, parsed.value))
        return CommandArgumentsResult._create(tuple(values), None)
