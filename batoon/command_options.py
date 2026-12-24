"""Bounded, explicit command option and positional argument parsing."""
from dataclasses import dataclass, field
from typing import Literal, TypeVar

from .command_tokens import CommandTokens
from .forms import FormField, FormReason
from .form_schema import FormSchema

_RuleT = TypeVar('_RuleT', bound=FormField[int] | FormField[str])
_Reason = Literal['invalid_tokens', 'invalid_option', 'unknown_option', 'duplicate_option',
                  'missing_value', 'missing_option', 'invalid_value']
_MAX_OPTIONS = 32


def _valid_name(name: object) -> bool:
    return (type(name) is str and 1 <= len(name) <= 32 and name.isascii()
            and name[0].isalpha() and all(char.isalnum() or char in '_-' for char in name))


@dataclass(frozen=True, slots=True, init=False)
class CommandOptionsResult:
    """Complete parsed option values and positional tokens, or a neutral failure."""

    _values: tuple[tuple[str, int | str], ...] | None = field(repr=False)
    positionals: tuple[str, ...] | None = field(repr=False)
    reason: _Reason | None
    option: str | None = field(repr=False, compare=False)
    field_reason: FormReason | None = field(repr=False, compare=False)

    def __init__(self) -> None:
        raise TypeError('Use CommandOptions.parse() to obtain a result.')

    def __setstate__(self, state: object) -> None:
        raise TypeError('CommandOptionsResult cannot restore serialized state.')

    @classmethod
    def _create(cls, values: tuple[tuple[str, int | str], ...] | None,
                positionals: tuple[str, ...] | None, reason: _Reason | None, *,
                option: str | None = None, field_reason: FormReason | None = None) -> 'CommandOptionsResult':
        result = object.__new__(cls)
        object.__setattr__(result, '_values', values)
        object.__setattr__(result, 'positionals', positionals)
        object.__setattr__(result, 'reason', reason)
        object.__setattr__(result, 'option', option)
        object.__setattr__(result, 'field_reason', field_reason)
        return result

    @property
    def ok(self) -> bool:
        return self.reason is None

    @property
    def values(self) -> dict[str, int | str] | None:
        """Fresh canonical supplied values on success, otherwise None."""
        return None if self._values is None else dict(self._values)


@dataclass(frozen=True, slots=True, init=False)
class CommandOptions:
    """Explicit named options using detached FormField rules and bounded CommandTokens.

    Names match ASCII letters followed by letters, digits, underscores or
    hyphens, at most 32 characters. All configured options are optional unless
    named in the explicit required tuple; omissions have no defaults.
    No shell, route, authorization, automatic reply or state mutation occurs.
    """

    _schema: FormSchema = field(repr=False)
    _names: frozenset[str] = field(repr=False)
    _required: tuple[str, ...] = field(repr=False)

    def __init__(self, fields: dict[str, _RuleT], *, required: tuple[str, ...] = ()) -> None:
        if hasattr(self, '_schema'):
            raise TypeError('CommandOptions cannot be initialized more than once.')
        if type(fields) is not dict:
            raise TypeError('Command option fields must be a plain dictionary.')
        if not 1 <= len(fields) <= _MAX_OPTIONS:
            raise ValueError('Command options require 1 to 32 fields.')
        copied: dict[str, _RuleT] = {}
        for name, rule in fields.items():
            if type(name) is not str:
                raise TypeError('Command option names must be plain strings.')
            if not _valid_name(name):
                raise ValueError('Command option name has invalid syntax.')
            if len(copied) >= _MAX_OPTIONS:
                raise ValueError('Command options require 1 to 32 fields.')
            copied[name] = rule
        if type(required) is not tuple:
            raise TypeError('Required command options must be a plain tuple.')
        if len(required) > _MAX_OPTIONS:
            raise ValueError('Too many required command options.')
        mandatory = required
        seen: set[str] = set()
        for name in mandatory:
            if type(name) is not str:
                raise TypeError('Required command option names must be plain strings.')
            if not _valid_name(name) or name not in copied or name in seen:
                raise ValueError('Required command options must be distinct configured names.')
            seen.add(name)
        schema = FormSchema(copied)
        object.__setattr__(self, '_schema', schema)
        object.__setattr__(self, '_names', frozenset(copied))
        object.__setattr__(self, '_required', mandatory)

    def __setstate__(self, state: object) -> None:
        raise TypeError('CommandOptions cannot restore serialized state.')

    def parse(self, tokens: CommandTokens) -> CommandOptionsResult:
        """Parse --name value or --name=value; -- ends option recognition.

        A token not starting with two hyphens is positional unless consumed
        as an option value. A following --token is not a separate value;
        use --name=--literal instead. No partial values are returned.
        """
        def rejected(reason: _Reason, *, option: str | None = None,
                     field_reason: FormReason | None = None) -> CommandOptionsResult:
            return CommandOptionsResult._create(None, None, reason, option=option, field_reason=field_reason)

        if type(tokens) is not CommandTokens:
            return rejected('invalid_tokens')
        try:
            snapshot = CommandTokens(tokens.tokens, tokens.reason)
        except (AttributeError, TypeError, ValueError):
            return rejected('invalid_tokens')
        parts = snapshot.tokens
        if parts is None:
            return rejected('invalid_tokens')
        raw: dict[str, str] = {}
        positionals: list[str] = []
        index = 0
        while index < len(parts):
            token = parts[index]
            index += 1
            if token == '--':
                positionals.extend(parts[index:])
                break
            if not token.startswith('--'):
                positionals.append(token)
                continue
            name, equals, value = token[2:].partition('=')
            if not _valid_name(name):
                return rejected('invalid_option')
            if name not in self._names:
                return rejected('unknown_option')
            if name in raw:
                return rejected('duplicate_option', option=name)
            if not equals:
                if index == len(parts) or parts[index].startswith('--'):
                    return rejected('missing_value', option=name)
                value = parts[index]
                index += 1
            raw[name] = value
        for name in self._required:
            if name not in raw:
                return rejected('missing_option', option=name)
        validated = self._schema.validate_partial(raw)
        if not validated.ok:
            for issue in validated.issues:
                if issue.kind == 'invalid':
                    return rejected('invalid_value', option=issue.key, field_reason=issue.reason)
            return rejected('invalid_value')
        return CommandOptionsResult._create(tuple(validated.values.items()), tuple(positionals), None)
