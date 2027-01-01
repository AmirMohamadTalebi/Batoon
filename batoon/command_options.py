"""Bounded, explicit command option and positional argument parsing."""
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal, TypeVar, overload

from .command_tokens import CommandTokens
from .forms import FormField, FormReason
from .form_schema import FormSchema
from .form_draft import _canonical
from .state import _JSONValue

_Rule = FormField[int] | FormField[str]
_RuleT = TypeVar('_RuleT', bound=_Rule)
_Value = int | str
_DefaultT = TypeVar('_DefaultT', bound=_Value)
_Reason = Literal['invalid_tokens', 'invalid_option', 'unknown_option', 'duplicate_option',
                  'missing_value', 'missing_option', 'invalid_value', 'unexpected_value']
_MAX_OPTIONS = 32
_MAX_ALIASES = 32


def _usage_labels() -> dict[str, str]:
    """Shared broad literal help hints for native form field kinds."""
    return {
        'integer': 'INTEGER', 'text': 'TEXT', 'choice': 'CHOICE',
        'iso_date': 'YYYY-MM-DD', 'fixed_decimal': 'DECIMAL',
        'phone_number': 'PHONE', 'clock_time': 'HH:MM',
        'email_address': 'EMAIL', 'duration_minutes': 'MINUTES|H:MM',
    }


def _valid_name(name: object) -> bool:
    return (type(name) is str and 1 <= len(name) <= 32 and name.isascii()
            and name[0].isalpha() and all(char.isalnum() or char in '_-' for char in name))


@dataclass(frozen=True, slots=True, init=False)
class CommandOptionsResult:
    """Complete parsed option values and positional tokens, or a neutral failure."""

    _values: tuple[tuple[str, int | str], ...] | None = field(repr=False)
    positionals: tuple[str, ...] | None = field(repr=False)
    flags: tuple[str, ...] | None = field(repr=False)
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
                option: str | None = None, field_reason: FormReason | None = None,
                flags: tuple[str, ...] = ()) -> 'CommandOptionsResult':
        result = object.__new__(cls)
        object.__setattr__(result, '_values', values)
        object.__setattr__(result, 'positionals', positionals)
        object.__setattr__(result, 'flags', flags if reason is None else None)
        object.__setattr__(result, 'reason', reason)
        object.__setattr__(result, 'option', option)
        object.__setattr__(result, 'field_reason', field_reason)
        return result

    @property
    def ok(self) -> bool:
        return self.reason is None

    @property
    def values(self) -> dict[str, int | str] | None:
        """Fresh canonical supplied and defaulted values on success, otherwise None."""
        return None if self._values is None else dict(self._values)


@dataclass(frozen=True, slots=True, init=False)
class CommandOptions:
    """Explicit named options using detached FormField rules and bounded CommandTokens.

    Names match ASCII letters followed by letters, digits, underscores or
    hyphens, at most 32 characters. All configured options are optional unless
    named in the explicit required tuple. Optional names may have explicitly
    configured, already-canonical default values; other omissions remain
    absent. Required names cannot receive defaults, and invalid supplied
    values never fall back to a default. Presence-only optional flags are
    configured separately and never consume a following value. Successful
    flags are returned in configured order; absent flags are not included.
    Optional aliases map alternate long-option names to configured canonical
    field or flag names, for example {"q": "quantity"} accepts --q. At
    most 32 aliases may be configured separately from fields and flags.
    Canonical names, required/default settings and result keys stay unchanged.
    No alias chains, single-hyphen syntax or shell behavior are added.
    No shell, route, authorization, automatic reply or state mutation occurs.
    """

    _schema: FormSchema | None = field(repr=False)
    _names: frozenset[str] = field(repr=False)
    _required: tuple[str, ...] = field(repr=False)
    _defaults: tuple[tuple[str, _Value], ...] = field(repr=False)
    _flags: tuple[str, ...] = field(repr=False)
    _aliases: tuple[tuple[str, str], ...] = field(repr=False)

    @overload
    def __init__(
        self, fields: dict[str, _Rule], *, required: tuple[str, ...] = (),
        defaults: dict[str, _Value] | None = None, flags: tuple[str, ...] = (),
        aliases: dict[str, str] | None = None,
    ) -> None: ...

    @overload
    def __init__(
        self, fields: dict[str, _RuleT], *, required: tuple[str, ...] = (),
        defaults: dict[str, _Value] | None = None, flags: tuple[str, ...] = (),
        aliases: dict[str, str] | None = None,
    ) -> None: ...

    @overload
    def __init__(
        self, fields: dict[str, _Rule], *, required: tuple[str, ...] = (),
        defaults: dict[str, _DefaultT], flags: tuple[str, ...] = (),
        aliases: dict[str, str] | None = None,
    ) -> None: ...

    @overload
    def __init__(
        self, fields: dict[str, _RuleT], *, required: tuple[str, ...] = (),
        defaults: dict[str, _DefaultT], flags: tuple[str, ...] = (),
        aliases: dict[str, str] | None = None,
    ) -> None: ...

    def __init__(
        self, fields: dict[str, _RuleT], *, required: tuple[str, ...] = (),
        defaults: Mapping[str, _Value] | None = None, flags: tuple[str, ...] = (),
        aliases: dict[str, str] | None = None,
    ) -> None:
        if hasattr(self, '_schema'):
            raise TypeError('CommandOptions cannot be initialized more than once.')
        if type(fields) is not dict:
            raise TypeError('Command option fields must be a plain dictionary.')
        if type(flags) is not tuple:
            raise TypeError('Command option flags must be a plain tuple.')
        if not 1 <= len(fields) + len(flags) <= _MAX_OPTIONS:
            raise ValueError('Command options require 1 to 32 fields and flags combined.')
        copied: dict[str, _RuleT] = {}
        for name, rule in fields.items():
            if type(name) is not str:
                raise TypeError('Command option names must be plain strings.')
            if not _valid_name(name):
                raise ValueError('Command option name has invalid syntax.')
            if len(copied) >= _MAX_OPTIONS:
                raise ValueError('Command options require 1 to 32 fields.')
            copied[name] = rule
        flag_names: set[str] = set()
        for name in flags:
            if type(name) is not str:
                raise TypeError('Command option flag names must be plain strings.')
            if not _valid_name(name) or name in copied or name in flag_names:
                raise ValueError('Command option flags must be distinct names separate from fields.')
            flag_names.add(name)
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
        schema = FormSchema(copied) if copied else None
        canonical = CommandOptions._snapshot_defaults(schema, seen, defaults)
        names = frozenset(copied) | flag_names
        alternate = CommandOptions._snapshot_aliases(names, aliases)
        object.__setattr__(self, '_schema', schema)
        object.__setattr__(self, '_names', names)
        object.__setattr__(self, '_aliases', alternate)
        object.__setattr__(self, '_flags', flags)
        object.__setattr__(self, '_required', mandatory)
        object.__setattr__(self, '_defaults', canonical)

    @staticmethod
    def _snapshot_aliases(
        names: frozenset[str], aliases: dict[str, str] | None,
    ) -> tuple[tuple[str, str], ...]:
        if aliases is None:
            return ()
        if type(aliases) is not dict:
            raise TypeError('Command option aliases must be a plain dictionary.')
        if len(aliases) > _MAX_ALIASES:
            raise ValueError('Command option aliases accept at most 32 alternate names.')
        result: list[tuple[str, str]] = []
        for alias, target in aliases.items():
            if type(alias) is not str or type(target) is not str:
                raise TypeError('Command option aliases and targets must be plain strings.')
            if (not _valid_name(alias) or not _valid_name(target)
                    or alias in names or target not in names):
                raise ValueError('Command option aliases must be distinct alternate names of configured options.')
            if len(result) >= _MAX_ALIASES:
                raise ValueError('Command option aliases accept at most 32 alternate names.')
            result.append((alias, target))
        return tuple(result)

    @staticmethod
    def _snapshot_defaults(
        schema: FormSchema | None, required: set[str], defaults: Mapping[str, _Value] | None,
    ) -> tuple[tuple[str, _Value], ...]:
        if defaults is None:
            return ()
        if type(defaults) is not dict:
            raise TypeError('Command option defaults must be a plain dictionary.')
        entries = schema._fields if schema is not None else ()
        if len(defaults) > len(entries):
            raise ValueError('Command option defaults must match configured optional names.')
        optional = {name for name, _ in entries} - required
        supplied: dict[str, _Value] = {}
        for raw_key, value in defaults.items():
            if type(raw_key) is not str:
                raise TypeError('Command option default names must be plain strings.')
            if not _valid_name(raw_key) or raw_key not in optional or len(supplied) >= len(entries):
                raise ValueError('Command option defaults must match configured optional names.')
            supplied[raw_key] = value
        canonical: list[tuple[str, _Value]] = []
        for name, rule in entries:
            if name not in supplied:
                continue
            try:
                value, _ = _canonical(rule, supplied[name])
            except TypeError:
                raise TypeError('Command option defaults must be plain strings or integers.') from None
            except ValueError:
                raise ValueError('Command option defaults must already be canonical for their fields.') from None
            canonical.append((name, value))
        # Default text has its own existing bounded token budget. Already
        # canonical defaults are literal values, not command syntax.
        CommandTokens(tuple(str(value) for _, value in canonical), None)
        return tuple(canonical)

    def usage(self) -> str:
        """Render literal option help from this developer-owned configuration.

        Fields appear in configured order, then flags. Square brackets
        indicate optional options; required options and optional options
        with defaults have explicit annotations. Alternate long names
        appear in their configured order beside the canonical option.
        Metavariables are broad input type hints, not complete validation
        rules or executable syntax. Neither default values nor choice
        literals are included. No positional arguments are inferred.
        The caller chooses the command label, locale and display method.

        Example:
            --quantity <INTEGER> (required; aliases: --q)
            [--size <CHOICE>] (default configured)
            [--brief]
        """
        labels = _usage_labels()
        required = set(self._required)
        defaulted = {name for name, _ in self._defaults}
        aliases: dict[str, list[str]] = {}
        for alias, target in self._aliases:
            aliases.setdefault(target, []).append('--' + alias)
        lines: list[str] = []

        def add(name: str, value_hint: str) -> None:
            syntax = '--' + name + value_hint
            notes: list[str] = []
            if name in required:
                notes.append('required')
            else:
                syntax = '[' + syntax + ']'
                if name in defaulted:
                    notes.append('default configured')
            if name in aliases:
                notes.append('aliases: ' + ', '.join(aliases[name]))
            if notes:
                syntax += ' (' + '; '.join(notes) + ')'
            lines.append(syntax)

        if self._schema is not None:
            for name, rule in self._schema._fields:
                add(name, ' <' + labels[rule._kind] + '>')
        for name in self._flags:
            add(name, '')
        return '\n'.join(lines)

    def to_dict(self) -> dict[str, _JSONValue]:
        """Return fresh versioned JSON-compatible developer configuration.

        The original version-1 shape is retained when no aliases are
        configured; a nonempty alias mapping uses version 2.
        Preserve the configured field, required-name and flag order, the
        supported FormSchema rule definitions, and explicit canonical default
        values. A flag-only configuration uses a null schema. This explicit
        payload contains configured names and defaults, not submitted tokens
        or parsed answers. No persistence or code execution occurs.
        """
        required: list[_JSONValue] = list(self._required)
        flags: list[_JSONValue] = list(self._flags)
        defaults: dict[str, _JSONValue] = {name: value for name, value in self._defaults}
        result: dict[str, _JSONValue] = {
            'schema_version': 2 if self._aliases else 1,
            'schema': None if self._schema is None else self._schema.to_dict(),
            'required': required,
            'flags': flags,
            'defaults': defaults,
        }
        if self._aliases:
            result['aliases'] = {alias: target for alias, target in self._aliases}
        return result

    @classmethod
    def from_dict(cls, payload: object) -> 'CommandOptions':
        """Restore only the exact supported version-1 or version-2 shape.

        Rebuild the existing FormSchema factories and call the normal
        CommandOptions constructor, which applies all option-name, count,
        required, flag, default compatibility and token-size constraints.
        This accepts only a caller-owned dictionary, not Python source,
        shell syntax, arbitrary rule callbacks or file references.
        """
        if type(payload) is not dict:
            raise TypeError('Command options snapshot must be a plain dictionary.')
        allowed = {'schema_version', 'schema', 'required', 'flags', 'defaults'}
        if len(payload) == len(allowed) + 1:
            allowed.add('aliases')
        if len(payload) != len(allowed):
            raise ValueError('Command options snapshot requires exactly its supported fields.')
        record: dict[str, object] = {}
        for key, value in payload.items():
            if type(key) is not str:
                raise TypeError('Command options snapshot keys must be plain strings.')
            if len(key) > 32 or key not in allowed or len(record) >= len(allowed):
                raise ValueError('Command options snapshot requires exactly its supported fields.')
            record[key] = value
        if record.keys() != allowed:
            raise ValueError('Command options snapshot requires exactly its supported fields.')
        version = record['schema_version']
        if type(version) is not int:
            raise TypeError('Command options snapshot version must be a plain integer.')
        if version != (2 if 'aliases' in record else 1):
            raise ValueError('Unsupported command options snapshot version.')

        def names(raw: object) -> tuple[str, ...]:
            if type(raw) is not list:
                raise TypeError('Command options snapshot names must be plain lists.')
            if len(raw) > _MAX_OPTIONS:
                raise ValueError('Command options snapshot has too many names.')
            result: list[str] = []
            for name in raw[:_MAX_OPTIONS + 1]:
                if type(name) is not str:
                    raise TypeError('Command options snapshot names must be plain strings.')
                if len(result) >= _MAX_OPTIONS or not _valid_name(name):
                    raise ValueError('Command options snapshot has invalid names.')
                result.append(name)
            return tuple(result)

        required, flags = names(record['required']), names(record['flags'])
        raw_defaults = record['defaults']
        if type(raw_defaults) is not dict:
            raise TypeError('Command options snapshot defaults must be a plain dictionary.')
        if len(raw_defaults) > _MAX_OPTIONS:
            raise ValueError('Command options snapshot has too many defaults.')
        defaults: dict[str, _Value] = {}
        for name, value in raw_defaults.items():
            if type(name) is not str or type(value) not in (str, int):
                raise TypeError('Command options snapshot defaults require plain names and values.')
            if len(defaults) >= _MAX_OPTIONS or not _valid_name(name):
                raise ValueError('Command options snapshot has invalid default names.')
            defaults[name] = value

        schema = record['schema']
        fields: dict[str, _Rule] = {} if schema is None else dict(FormSchema.from_dict(schema)._fields)
        if version == 1:
            return cls(fields, required=required, defaults=defaults, flags=flags)
        raw_aliases = record['aliases']
        if type(raw_aliases) is not dict:
            raise TypeError('Command options snapshot aliases must be a plain dictionary.')
        if not 1 <= len(raw_aliases) <= _MAX_ALIASES:
            raise ValueError('Command options version-2 snapshot requires 1 to 32 aliases.')
        aliases: dict[str, str] = {}
        for alias, target in raw_aliases.items():
            if type(alias) is not str or type(target) is not str:
                raise TypeError('Command options snapshot aliases and targets must be plain strings.')
            if len(aliases) >= _MAX_ALIASES or not _valid_name(alias) or not _valid_name(target):
                raise ValueError('Command options snapshot has invalid aliases.')
            aliases[alias] = target
        return cls(fields, required=required, defaults=defaults, flags=flags, aliases=aliases)

    def __setstate__(self, state: object) -> None:
        raise TypeError('CommandOptions cannot restore serialized state.')

    def parse(self, tokens: CommandTokens) -> CommandOptionsResult:
        """Parse --name value or --name=value; -- ends option recognition.

        A configured flag takes only --name (not --name=value), including
        when the attached value would be empty. The next token remains
        available for other options or positional arguments.
        A token not starting with two hyphens is positional unless consumed
        as an option value. A following --token is not a separate value;
        use --name=--literal instead. Explicitly supplied values are validated
        before filling omitted optional defaults, and the result retains
        configured field order. Alternate long-option names are resolved to
        canonical names before duplicate, flag, required and value checks;
        successful values, flags and known option errors use canonical names.
        No partial values are returned.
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
        present_flags: set[str] = set()
        aliases = dict(self._aliases) if self._aliases else None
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
            if aliases is not None:
                name = aliases.get(name, name)
            if name not in self._names:
                return rejected('unknown_option')
            if name in raw or name in present_flags:
                return rejected('duplicate_option', option=name)
            if name in self._flags:
                if equals:
                    return rejected('unexpected_value', option=name)
                present_flags.add(name)
                continue
            if not equals:
                if index == len(parts) or parts[index].startswith('--'):
                    return rejected('missing_value', option=name)
                value = parts[index]
                index += 1
            raw[name] = value
        for name in self._required:
            if name not in raw:
                return rejected('missing_option', option=name)
        flags = tuple(name for name in self._flags if name in present_flags)
        if self._schema is None:
            return CommandOptionsResult._create((), tuple(positionals), None, flags=flags)
        validated = self._schema.validate_partial(raw)
        if not validated.ok:
            for issue in validated.issues:
                if issue.kind == 'invalid':
                    return rejected('invalid_value', option=issue.key, field_reason=issue.reason)
            return rejected('invalid_value')
        values = validated.values
        if not self._defaults:
            return CommandOptionsResult._create(tuple(values.items()), tuple(positionals), None, flags=flags)
        merged = dict(self._defaults)
        merged.update(values)
        ordered = tuple((name, merged[name]) for name, _ in self._schema._fields if name in merged)
        return CommandOptionsResult._create(ordered, tuple(positionals), None, flags=flags)
