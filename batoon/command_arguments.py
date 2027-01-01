"""Typed validation of already-tokenized positional command arguments."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal, Self, TypeVar, overload

from .command_options import CommandOptionsResult, _usage_labels
from .command_tokens import CommandTokens
from .form_draft import _canonical
from .form_schema import FormSchema, _key
from .forms import FormField, FormReason
from .state import _JSONValue

_Rule = FormField[int] | FormField[str]
_RuleT = TypeVar("_RuleT", bound=_Rule)
_Value = int | str
_DefaultT = TypeVar("_DefaultT", bound=_Value)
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
    """Describe ordered positions with FormField rules and explicit optional defaults.

    Defaults must be a contiguous trailing suffix in the configured field order.
    Supply already-canonical values (an integer for an integer field, not its
    text form). No default applies when an explicitly supplied value is invalid.
    Default text collectively fits the existing command-token size limits.
    """

    _schema: FormSchema = field(repr=False)
    _defaults: tuple[tuple[str, _Value], ...] = field(repr=False)

    @overload
    def __init__(self, fields: dict[str, _Rule], *, defaults: dict[str, _Value] | None = None) -> None: ...

    @overload
    def __init__(self, fields: dict[str, _RuleT], *, defaults: dict[str, _Value] | None = None) -> None: ...

    @overload
    def __init__(self, fields: dict[str, _Rule], *, defaults: dict[str, _DefaultT]) -> None: ...

    @overload
    def __init__(self, fields: dict[str, _RuleT], *, defaults: dict[str, _DefaultT]) -> None: ...

    def __init__(self, fields: dict[str, _RuleT], *, defaults: Mapping[str, _Value] | None = None) -> None:
        if hasattr(self, "_schema"):
            raise TypeError("CommandArguments cannot be initialized more than once.")
        schema = FormSchema(fields)
        canonical = CommandArguments._snapshot_defaults(schema, defaults)
        object.__setattr__(self, "_schema", schema)
        object.__setattr__(self, "_defaults", canonical)

    @staticmethod
    def _snapshot_defaults(schema: FormSchema, defaults: Mapping[str, _Value] | None) -> tuple[tuple[str, _Value], ...]:
        if defaults is None:
            return ()
        if type(defaults) is not dict:
            raise TypeError("Command argument defaults must be a plain dictionary.")
        entries = schema._fields
        if len(defaults) > len(entries):
            raise ValueError("Command argument defaults must match trailing fields.")
        copied: dict[str, _Value] = {}
        for raw_key, value in defaults.items():
            key, _ = _key(raw_key)
            if len(copied) >= len(entries):
                raise ValueError("Command argument defaults must match trailing fields.")
            copied[key] = value
        suffix = entries[len(entries) - len(copied):]
        if copied.keys() != {key for key, _ in suffix}:
            raise ValueError("Command argument defaults must match trailing fields.")

        validated: list[tuple[str, _Value]] = []
        for key, rule in suffix:
            try:
                canonical, _ = _canonical(rule, copied[key])
            except TypeError:
                raise TypeError("Command argument defaults must be plain strings or integers.") from None
            except ValueError:
                raise ValueError("Command argument defaults must already be canonical for their fields.") from None
            validated.append((key, canonical))

        # Apply the existing aggregate token budget without interpreting a
        # configured value as a quoted command or allowing arbitrary adapters.
        CommandTokens(tuple(str(value) for _, value in validated), None)
        return tuple(validated)

    def usage(self) -> str:
        """Render literal positional help from developer-owned configuration.

        Fields appear in configured order. Required positions are annotated;
        trailing positions with explicit defaults have square brackets and
        a default-configured note. Hints are broad input types shared with
        CommandOptions.usage(), not complete validation rules. Field names
        containing characters other than letters, numbers, underscore or
        hyphen use quoted string representation for unambiguous display.

        No command name, actual default values or choice literals are
        included. The result is display text, not executable command syntax.
        The caller chooses localization and how to present it.
        """
        labels = _usage_labels()
        entries = self._schema._fields
        required = len(entries) - len(self._defaults)
        lines: list[str] = []
        for index, (key, rule) in enumerate(entries):
            label = key if all(char.isalnum() or char in "_-" for char in key) else repr(key)
            hint = f"<{label}:{labels[rule._kind]}>"
            if index < required:
                lines.append(hint + " (required)")
            else:
                lines.append("[" + hint + "] (default configured)")
        return "\n".join(lines)

    def to_dict(self) -> dict[str, _JSONValue]:
        """Return fresh version-1 JSON-compatible developer configuration.

        The nested FormSchema preserves field order and native rule
        definitions. Defaults are explicit canonical values in trailing
        field order. No submitted tokens, parsed answers, code or file
        operations are included.
        """
        defaults: dict[str, _JSONValue] = dict(self._defaults)
        return {
            "schema_version": 1,
            "schema": self._schema.to_dict(),
            "defaults": defaults,
        }

    @classmethod
    def from_dict(cls, payload: object) -> Self:
        """Restore exact version-1 developer configuration.

        Rebuild the existing bounded FormSchema via its native factories,
        then use the ordinary constructor for canonical trailing-default
        validation and aggregate token limits. Unknown keys, incompatible
        versions and unsupported rules or default values are rejected.
        This does not read files, interpret source or restore bot state.
        """
        if type(payload) is not dict:
            raise TypeError("Command arguments snapshot must be a plain dictionary.")
        allowed = {"schema_version", "schema", "defaults"}
        if len(payload) != len(allowed):
            raise ValueError("Command arguments snapshot requires exactly its supported fields.")
        record: dict[str, object] = {}
        for key, value in payload.items():
            if type(key) is not str:
                raise TypeError("Command arguments snapshot keys must be plain strings.")
            if len(key) > 32 or key not in allowed or len(record) >= len(allowed):
                raise ValueError("Command arguments snapshot requires exactly its supported fields.")
            record[key] = value
        if record.keys() != allowed:
            raise ValueError("Command arguments snapshot requires exactly its supported fields.")
        version = record["schema_version"]
        if type(version) is not int:
            raise TypeError("Command arguments snapshot version must be a plain integer.")
        if version != 1:
            raise ValueError("Unsupported command arguments snapshot version.")

        schema = FormSchema.from_dict(record["schema"])
        raw_defaults = record["defaults"]
        if type(raw_defaults) is not dict:
            raise TypeError("Command arguments snapshot defaults must be a plain dictionary.")
        if len(raw_defaults) > len(schema._fields):
            raise ValueError("Command argument defaults must match trailing fields.")
        defaults: dict[str, _Value] = {}
        for raw_key, value in raw_defaults.items():
            key, _ = _key(raw_key)
            if type(value) not in (str, int):
                raise TypeError("Command argument defaults must be plain strings or integers.")
            defaults[key] = value
        return cls(dict(schema._fields), defaults=defaults)

    def __setstate__(self, state: object) -> None:
        raise TypeError("CommandArguments cannot restore serialized state.")

    def parse(self, tokens: CommandTokens | CommandOptionsResult) -> CommandArgumentsResult:
        """Validate positions using the existing lexer and configured arity.

        Only omitted trailing positions receive their configured defaults.
        With no defaults, the original exact number of arguments is required.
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
        required = len(entries) - len(self._defaults)
        if not required <= len(parts) <= len(entries):
            return CommandArgumentsResult._create(None, "wrong_count")

        values: list[tuple[str, _Value]] = []
        for (key, rule), raw in zip(entries[:len(parts)], parts, strict=True):
            parsed = rule.parse(raw)
            if not parsed.ok or parsed.value is None:
                return CommandArgumentsResult._create(None, "invalid_value", key=key, field_reason=parsed.reason)
            values.append((key, parsed.value))
        values.extend(self._defaults[len(parts) - required:])
        return CommandArgumentsResult._create(tuple(values), None)
