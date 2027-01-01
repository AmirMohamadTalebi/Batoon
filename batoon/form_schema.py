"""Pure, bounded completeness validation for ordinary text form fields."""
from dataclasses import dataclass, field
from datetime import date
import re
from typing import Literal, NoReturn, Self, TypeVar, overload

from .forms import (
    FormField, FormReason, FormResult, _format_clock_time, _format_fixed_decimal, _inspect_text,
    _MAX_CHOICES, _MAX_CLOCK_MINUTE, _MAX_DECIMAL_SCALE, _MAX_INTEGER,
)

from .state import _JSONValue

_Rule = FormField[int] | FormField[str]
_Result = FormResult[int] | FormResult[str]
_RuleT = TypeVar("_RuleT", bound=_Rule)
_RawT = TypeVar("_RawT")
_MAX_FIELDS = 32
_MAX_ROWS = 32
_MAX_SUPPLIED = 64
_MAX_KEY_BYTES = 128
_MAX_CONFIG_BYTES = 512 * 1024
_MAX_RAW_BYTES = 128 * 1024
_ASCII_CONTROL_KEY = re.compile(r"[\x00-\x1f\x7f]")


def _key(value: object) -> tuple[str, int]:
    if type(value) is not str:
        raise TypeError("Form schema keys must be plain strings.")
    if len(value) > _MAX_KEY_BYTES:
        raise ValueError("Form schema key exceeds its UTF-8 byte limit.")
    size: int | None = None
    try:
        size = len(value.encode("utf-8"))
    except UnicodeError:
        pass
    if size is None:
        raise ValueError("Form schema key must contain valid UTF-8 text.")
    if size > _MAX_KEY_BYTES:
        raise ValueError("Form schema key exceeds its UTF-8 byte limit.")
    if not value.strip() or _ASCII_CONTROL_KEY.search(value) is not None:
        raise ValueError("Form schema keys must be nonblank text without ASCII control characters.")
    return value, size


def _copy_rule(rule: _Rule, *, budget: int) -> tuple[_Rule, int]:
    if type(rule) is not FormField:
        raise TypeError("Form schema rules must be FormField instances from their factories.")

    # Rebuild through the factories, preserving exact semantics while
    # detaching rule configuration from the original field object.
    initialized = True
    try:
        kind, minimum, maximum, trim, choices, persian_letters, scale = (
            rule._kind, rule._minimum, rule._maximum, rule._trim, rule._choices, rule._persian_letters, rule._scale,
        )
    except AttributeError:
        initialized = False
    if not initialized:
        raise ValueError("Form schema rule is not initialized.")
    if (type(kind) is not str or type(choices) is not tuple or type(persian_letters) is not bool
            or (kind != "choice" and persian_letters) or type(scale) is not int
            or (kind != "fixed_decimal" and scale != 0)):
        raise ValueError("Form schema rule has invalid configuration.")
    if kind == "integer" and not choices:
        return FormField.integer(minimum=minimum, maximum=maximum, trim=trim), 0
    if kind == "duration_minutes" and not choices:
        return FormField.duration_minutes(minimum=minimum, maximum=maximum, trim=trim), 0
    if kind == "text" and not choices:
        return FormField.text(min_length=minimum, max_length=maximum, trim=trim), 0
    if kind == "phone_number" and not choices:
        if trim is not False:
            raise ValueError("Form schema phone rule has invalid trim configuration.")
        return FormField.phone_number(min_digits=minimum, max_digits=maximum), 0
    if kind == "email_address" and not choices:
        if type(minimum) is not int or type(maximum) is not int or minimum != 0 or maximum != 0:
            raise ValueError("Form schema email rule has invalid configuration.")
        return FormField.email_address(trim=trim), 0
    if kind == "fixed_decimal" and not choices:
        if (not 1 <= scale <= _MAX_DECIMAL_SCALE or type(minimum) is not int or type(maximum) is not int
                or not -_MAX_INTEGER <= minimum <= maximum <= _MAX_INTEGER):
            raise ValueError("Form schema fixed decimal rule has invalid bounds or scale.")
        return FormField.fixed_decimal(
            scale=scale, minimum=_format_fixed_decimal(minimum, scale),
            maximum=_format_fixed_decimal(maximum, scale), trim=trim,
        ), 0
    if kind == "iso_date" and not choices:
        if (type(minimum) is not int or type(maximum) is not int
                or not date.min.toordinal() <= minimum <= maximum <= date.max.toordinal()):
            raise ValueError("Form schema date rule has invalid bounds.")
        return FormField.iso_date(
            minimum=date.fromordinal(minimum).isoformat(),
            maximum=date.fromordinal(maximum).isoformat(),
            trim=trim,
        ), 0
    if kind == "clock_time" and not choices:
        if (type(minimum) is not int or type(maximum) is not int
                or not 0 <= minimum <= maximum <= _MAX_CLOCK_MINUTE):
            raise ValueError("Form schema clock time rule has invalid bounds.")
        return FormField.clock_time(
            minimum=_format_clock_time(minimum), maximum=_format_clock_time(maximum), trim=trim,
        ), 0
    if kind != "choice" or type(minimum) is not int or type(maximum) is not int or minimum != 0 or maximum != 0:
        raise ValueError("Form schema rule has invalid configuration.")

    if not 1 <= len(choices) <= _MAX_CHOICES:
        raise ValueError("Form schema choice rule has invalid entry count.")
    size = 0
    for choice in choices:
        reason, count = _inspect_text(choice)
        if reason is not None:
            raise ValueError("Form schema choice rule requires bounded, valid text.")
        size += count
        if size > budget:
            raise ValueError("Form schema exceeds its total configuration byte limit.")
    return FormField.choice(choices, trim=trim, persian_letters=persian_letters), size


# Strict, public factory-style shape, deliberately independent of internal
# ordinal/scaled-int representation. Only the explicitly enumerated factories
# below are restored, never Python names, imports, or callbacks.
_SNAPSHOT_FIELDS = {
    "integer": {"minimum", "maximum", "trim"},
    "duration_minutes": {"minimum", "maximum", "trim"},
    "text": {"min_length", "max_length", "trim"},
    "choice": {"choices", "trim", "persian_letters"},
    "iso_date": {"minimum", "maximum", "trim"},
    "clock_time": {"minimum", "maximum", "trim"},
    "fixed_decimal": {"minimum", "maximum", "scale", "trim"},
    "phone_number": {"min_digits", "max_digits"},
    "email_address": {"trim"},
}


def _snapshot_rule(key: str, rule: _Rule) -> dict[str, _JSONValue]:
    kind = rule._kind
    result: dict[str, _JSONValue] = {"key": key, "kind": kind}
    if kind == "phone_number":
        result.update(min_digits=rule._minimum, max_digits=rule._maximum)
        return result
    result["trim"] = rule._trim
    if kind in ("integer", "duration_minutes"):
        result.update(minimum=rule._minimum, maximum=rule._maximum)
    elif kind == "text":
        result.update(min_length=rule._minimum, max_length=rule._maximum)
    elif kind == "choice":
        result["choices"] = list(rule._choices)
        result["persian_letters"] = rule._persian_letters
    elif kind == "iso_date":
        result.update(minimum=date.fromordinal(rule._minimum).isoformat(),
                      maximum=date.fromordinal(rule._maximum).isoformat())
    elif kind == "clock_time":
        result.update(minimum=_format_clock_time(rule._minimum), maximum=_format_clock_time(rule._maximum))
    elif kind == "fixed_decimal":
        result.update(scale=rule._scale, minimum=_format_fixed_decimal(rule._minimum, rule._scale),
                      maximum=_format_fixed_decimal(rule._maximum, rule._scale))
    elif kind != "email_address":
        raise ValueError("Unsupported form schema field kind.")
    return result


def _snapshot_record(raw: object, *, minimum: int, maximum: int) -> dict[str, object]:
    if type(raw) is not dict:
        raise TypeError("Form schema snapshot records must be plain dictionaries.")
    if not minimum <= len(raw) <= maximum:
        raise ValueError("Form schema snapshot record has invalid shape.")
    record: dict[str, object] = {}
    for key, value in raw.items():
        if type(key) is not str:
            raise TypeError("Form schema snapshot property names must be plain strings.")
        if not 1 <= len(key) <= 32 or len(record) >= maximum:
            raise ValueError("Form schema snapshot record has invalid shape.")
        record[key] = value
    return record


def _snapshot_int(record: dict[str, object], name: str) -> int:
    value = record[name]
    if type(value) is not int:
        raise TypeError("Form schema snapshot bounds must be plain integers.")
    return value


def _snapshot_text(record: dict[str, object], name: str) -> str:
    value = record[name]
    if type(value) is not str:
        raise TypeError("Form schema snapshot text bounds must be plain strings.")
    return value


def _snapshot_bool(record: dict[str, object], name: str) -> bool:
    value = record[name]
    if type(value) is not bool:
        raise TypeError("Form schema snapshot matching settings must be plain booleans.")
    return value


def _restore_rule(record: dict[str, object], *, key: str, kind: str, budget: int) -> tuple[_Rule, int]:
    expected = _SNAPSHOT_FIELDS.get(kind)
    if expected is None:
        raise ValueError("Unsupported form schema snapshot field kind.")
    if record.keys() != expected | {"key", "kind"}:
        raise ValueError("Form schema snapshot field has invalid shape.")
    size = 0
    rule: _Rule
    if kind == "phone_number":
        rule = FormField.phone_number(min_digits=_snapshot_int(record, "min_digits"),
                                      max_digits=_snapshot_int(record, "max_digits"))
    else:
        trim = _snapshot_bool(record, "trim")
        if kind == "integer":
            rule = FormField.integer(minimum=_snapshot_int(record, "minimum"),
                                     maximum=_snapshot_int(record, "maximum"), trim=trim)
        elif kind == "duration_minutes":
            rule = FormField.duration_minutes(minimum=_snapshot_int(record, "minimum"),
                                              maximum=_snapshot_int(record, "maximum"), trim=trim)
        elif kind == "text":
            rule = FormField.text(min_length=_snapshot_int(record, "min_length"),
                                  max_length=_snapshot_int(record, "max_length"), trim=trim)
        elif kind == "choice":
            raw = record["choices"]
            if type(raw) is not list:
                raise TypeError("Form schema snapshot choices must be a plain list.")
            if not 1 <= len(raw) <= _MAX_CHOICES:
                raise ValueError("Form schema snapshot choice rule has invalid entry count.")
            choices: list[str] = []
            for choice in raw[:_MAX_CHOICES + 1]:
                if type(choice) is not str:
                    raise TypeError("Form schema snapshot choices must be plain strings.")
                reason, count = _inspect_text(choice)
                if reason is not None:
                    raise ValueError("Form schema snapshot choices must contain bounded, valid text.")
                size += count
                if size > budget:
                    raise ValueError("Form schema exceeds its total configuration byte limit.")
                choices.append(choice)
            rule = FormField.choice(choices, trim=trim,
                                    persian_letters=_snapshot_bool(record, "persian_letters"))
        elif kind == "iso_date":
            rule = FormField.iso_date(minimum=_snapshot_text(record, "minimum"),
                                      maximum=_snapshot_text(record, "maximum"), trim=trim)
        elif kind == "clock_time":
            rule = FormField.clock_time(minimum=_snapshot_text(record, "minimum"),
                                        maximum=_snapshot_text(record, "maximum"), trim=trim)
        elif kind == "fixed_decimal":
            rule = FormField.fixed_decimal(scale=_snapshot_int(record, "scale"),
                                           minimum=_snapshot_text(record, "minimum"),
                                           maximum=_snapshot_text(record, "maximum"), trim=trim)
        elif kind == "email_address":
            rule = FormField.email_address(trim=trim)
        else:
            raise ValueError("Unsupported form schema snapshot field kind.")
    if _snapshot_rule(key, rule) != record:
        raise ValueError("Form schema snapshot field configuration must be canonical.")
    return rule, size


_IssueKind = Literal["missing", "invalid", "unknown"]


@dataclass(frozen=True, slots=True, init=False)
class FormIssue:
    """One bounded schema problem, without submitted values.

    The key is available explicitly, but hidden from repr. An unknown
    key is caller-provided text, not a trusted display label. An invalid
    supplied value has its FormReason; absent and unknown fields have no
    per-field validation reason. A supplied None is invalid with reason
    "missing", distinct from an absent field.
    """

    key: str = field(repr=False)
    kind: _IssueKind
    reason: FormReason | None

    def __init__(self) -> None:
        raise TypeError("Use FormSchema.validate() to obtain form issues.")

    @classmethod
    def _create(cls, key: str, kind: _IssueKind, reason: FormReason | None = None) -> Self:
        value = object.__new__(cls)
        object.__setattr__(value, "key", key)
        object.__setattr__(value, "kind", kind)
        object.__setattr__(value, "reason", reason)
        return value


@dataclass(frozen=True, slots=True, init=False, repr=False)
class FormSchemaResult:
    """Immutable aggregate result; default repr contains counts, never keys or values.

    Missing_keys are absent required fields. Invalid_keys are supplied known
    fields whose FormResult rejected the value (including supplied None).
    Unknown keys also prevent success. Issues interleave absent and invalid
    known fields in configured order, then unknown keys in submitted order.
    All successful values are available as a fresh detached dictionary only
    if the chosen validation passes. Full validation checks completeness;
    partial validation ignores all absent fields, while explicit optional
    mode ignores only named optional absences. Partial mode does not by
    itself prove all schema fields are present, even when ok is True.
    """

    _results: tuple[tuple[str, _Result], ...] = field(repr=False)
    _missing: tuple[str, ...] = field(repr=False)
    _unknown: tuple[str, ...] = field(repr=False)
    _issues: tuple[FormIssue, ...] = field(repr=False, compare=False)
    _is_partial: bool = field(repr=False, compare=False)

    def __init__(self) -> None:
        raise TypeError("Use FormSchema.validate() to obtain a form schema result.")

    @classmethod
    def _create(
        cls, results: tuple[tuple[str, _Result], ...],
        missing: tuple[str, ...], unknown: tuple[str, ...], issues: tuple[FormIssue, ...],
        *, is_partial: bool = False,
    ) -> Self:
        value = object.__new__(cls)
        object.__setattr__(value, "_results", results)
        object.__setattr__(value, "_missing", missing)
        object.__setattr__(value, "_unknown", unknown)
        object.__setattr__(value, "_issues", issues)
        object.__setattr__(value, "_is_partial", is_partial)
        return value

    @property
    def is_partial(self) -> bool:
        """Whether the chosen mode permits any configured fields to be absent.

        True for validate_partial() and nonempty explicit optional mode,
        even if all fields were supplied. This describes the mode, not
        the actual number of fields present.
        """
        return self._is_partial

    @property
    def results(self) -> dict[str, _Result]:
        """Fresh mapping of supplied known fields, in their configured order."""
        return dict(self._results)

    @property
    def missing_keys(self) -> tuple[str, ...]:
        """Absent required keys under the chosen mode, in configured order.

        Full mode requires all fields; explicit optional mode requires
        all except named optional fields. validate_partial() requires none.
        """
        return self._missing

    @property
    def invalid_keys(self) -> tuple[str, ...]:
        """Supplied known keys that failed their field rule, in configured order."""
        return tuple(key for key, result in self._results if not result.ok)

    @property
    def unknown_keys(self) -> tuple[str, ...]:
        """Bounded unknown names, in supplied dictionary order; no unknown values retained."""
        return self._unknown

    @property
    def issues(self) -> tuple[FormIssue, ...]:
        """Immutable ordered problems; known fields first, then unknown keys.

        Empty for a valid result. The SDK does not choose a reply or expose
        submitted values through an issue.
        """
        return self._issues

    @property
    def ok(self) -> bool:
        """True if every required field is present, every supplied known field
        is valid and no unknown keys were supplied, under the chosen mode.
        """
        return not self._missing and not self._unknown and all(result.ok for _, result in self._results)

    @property
    def values(self) -> dict[str, int | str]:
        """Fresh configured-order values only after the selected validation passes."""
        if not self.ok:
            if self._is_partial:
                if self._missing:
                    raise ValueError("The required and supplied form fields must validate before accessing their values.")
                raise ValueError("The supplied form fields must validate before accessing their values.")
            raise ValueError("The complete form must validate before accessing its values.")
        values: dict[str, int | str] = {}
        for key, result in self._results:
            value = result.value
            assert value is not None
            values[key] = value
        return values

    def __repr__(self) -> str:
        invalid = len(self.invalid_keys)
        return (
            f"FormSchemaResult(ok={self.ok}, valid={len(self._results) - invalid}, "
            f"invalid={invalid}, missing={len(self._missing)}, unknown={len(self._unknown)})"
        )


_CanonicalRow = tuple[tuple[str, int | str], ...]


@dataclass(frozen=True, slots=True)
class FormRowIssue:
    """One ordinary schema issue and its 1-based input row position."""

    row_index: int
    issue: FormIssue

    def __setstate__(self, state: object) -> None:
        raise TypeError("Form row issues cannot be restored.")


@dataclass(frozen=True, slots=True, init=False)
class FormRowsResult:
    """Immutable validation report with no partial batch values.

    Ordinary row failures report indices and the existing FormIssue records
    only, in input row order and then the native schema issue order. A
    successful batch holds canonical supplied values in input row order;
    values returns fresh dictionaries only when every row passed under the
    caller's chosen required/optional mode. Success does not imply every
    schema field is present if the caller explicitly permitted omissions.
    """

    row_count: int
    invalid_rows: tuple[int, ...]
    issues: tuple[FormRowIssue, ...] = field(repr=False)
    _values: tuple[_CanonicalRow, ...] | None = field(repr=False)

    def __init__(self) -> None:
        raise TypeError("Use FormSchema.validate_rows to obtain a row report.")

    @classmethod
    def _create(
        cls, row_count: int, invalid_rows: tuple[int, ...],
        issues: tuple[FormRowIssue, ...], values: tuple[_CanonicalRow, ...] | None,
    ) -> Self:
        result = object.__new__(cls)
        object.__setattr__(result, "row_count", row_count)
        object.__setattr__(result, "invalid_rows", invalid_rows)
        object.__setattr__(result, "issues", issues)
        object.__setattr__(result, "_values", values)
        return result

    @property
    def ok(self) -> bool:
        """True only if every row passed under the chosen validation mode."""
        return not self.invalid_rows

    @property
    def values(self) -> tuple[dict[str, int | str], ...]:
        """Fresh canonical supplied dictionaries, only on whole-batch success."""
        if self._values is None:
            raise ValueError("Every complete form row must validate before accessing row values.")
        return tuple(dict(row) for row in self._values)

    def __copy__(self) -> Self:
        return self

    def __deepcopy__(self, memo: object) -> Self:
        return self

    def __reduce_ex__(self, protocol: object) -> NoReturn:
        raise TypeError("Form row reports cannot be serialized.")

    def __setstate__(self, state: object) -> None:
        raise TypeError("Form row reports cannot be restored.")


@dataclass(frozen=True, slots=True, init=False)
class FormSchema:
    """A detached ordered set of 1–32 FormField rules, required in full mode.

    Keys are exact, case-sensitive nonblank UTF-8 text (up to 128 bytes,
    excluding ASCII control characters). The configuration budget is 512 KiB
    across key and choice text bytes. Use the supported FormField factories;
    no configured optional fields, stored defaults, nested rules or user
    callbacks.

    Full validation checks completeness; validate_partial explicitly checks
    supplied fields only. validate_with_optional permits explicitly named
    absent fields. validate_with_defaults accepts explicit one-shot defaults.
    Neither changes the schema. This is local validation, not a workflow,
    permission check, persistence operation, or guarantee that a message
    can be sent.
    """

    _fields: tuple[tuple[str, _Rule], ...] = field(repr=False)

    @overload
    def __init__(self, fields: dict[str, _Rule]) -> None: ...

    @overload
    def __init__(self, fields: dict[str, _RuleT]) -> None: ...

    def __init__(self, fields: dict[str, _RuleT]) -> None:
        if hasattr(self, "_fields"):
            raise TypeError("FormSchema cannot be initialized more than once.")
        if type(fields) is not dict:
            raise TypeError("Form schema fields must be a plain dictionary.")
        if not 1 <= len(fields) <= _MAX_FIELDS:
            raise ValueError("Form schema requires between 1 and 32 fields.")

        total = 0
        copied: list[tuple[str, _Rule]] = []
        for raw_key, rule in fields.items():
            key, size = _key(raw_key)
            total += size
            if total > _MAX_CONFIG_BYTES:
                raise ValueError("Form schema exceeds its total configuration byte limit.")
            detached, size = _copy_rule(rule, budget=_MAX_CONFIG_BYTES - total)
            total += size
            copied.append((key, detached))
        object.__setattr__(self, "_fields", tuple(copied))

    def to_dict(self) -> dict[str, _JSONValue]:
        """Return fresh version-1 JSON-compatible configured validation rules.

        Field order is retained in an explicit list. Bounds are canonical
        factory arguments, not internal ordinal or scaled integer storage.
        Configured keys and choices are explicit; no submitted answers, I/O,
        persistence or arbitrary callable behavior is included.
        """
        fields: list[_JSONValue] = [_snapshot_rule(key, rule) for key, rule in self._fields]
        return {"schema_version": 1, "fields": fields}

    @classmethod
    def from_dict(cls, payload: object) -> Self:
        """Rebuild exact version-1 rules through their supported factories.

        Reject unknown properties/kinds, noncanonical bounds, duplicate keys
        and unsupported versions. Existing count and configuration-byte limits
        apply. No code evaluation or automatic storage occurs.
        """
        record = _snapshot_record(payload, minimum=2, maximum=2)
        if record.keys() != {"schema_version", "fields"}:
            raise ValueError("Form schema snapshot requires exactly its supported fields.")
        version = record["schema_version"]
        if type(version) is not int:
            raise TypeError("Form schema snapshot version must be a plain integer.")
        if version != 1:
            raise ValueError("Unsupported form schema snapshot version.")
        raw_fields = record["fields"]
        if type(raw_fields) is not list:
            raise TypeError("Form schema snapshot fields must be a plain list.")
        if not 1 <= len(raw_fields) <= _MAX_FIELDS:
            raise ValueError("Form schema requires between 1 and 32 fields.")
        total = 0
        fields: dict[str, _Rule] = {}
        for raw in raw_fields[:_MAX_FIELDS + 1]:
            config = _snapshot_record(raw, minimum=3, maximum=6)
            if "key" not in config or "kind" not in config:
                raise ValueError("Form schema snapshot field has invalid shape.")
            key, size = _key(config["key"])
            if key in fields:
                raise ValueError("Form schema snapshot keys must be unique.")
            total += size
            if total > _MAX_CONFIG_BYTES:
                raise ValueError("Form schema exceeds its total configuration byte limit.")
            kind = config["kind"]
            if type(kind) is not str:
                raise TypeError("Form schema snapshot field kind must be a plain string.")
            if len(kind) > 32:
                raise ValueError("Unsupported form schema snapshot field kind.")
            rule, size = _restore_rule(config, key=key, kind=kind, budget=_MAX_CONFIG_BYTES - total)
            total += size
            fields[key] = rule
        return cls(fields)

    def validate(self, values: dict[str, _RawT]) -> FormSchemaResult:
        """Independently validate supplied known fields in configured order.

        Supply at most 64 entries in a plain dictionary. A 128 KiB processing
        budget bounds key bytes plus all valid, individually bounded known raw
        UTF-8 texts before applying field rules. Oversized or invalid text is
        rejected by its own rule without copying/encoding oversized input;
        unknown values are never inspected. This is not a bound on total size
        of arbitrary Python objects already owned by the caller.
        """
        return FormSchema._validate(self, values, require_all=True)

    def validate_partial(self, values: dict[str, _RawT]) -> FormSchemaResult:
        """Validate only supplied fields using the same rules and input budgets.

        Absent configured keys are intentionally ignored. Unknown keys and
        invalid supplied values still prevent success. An empty dictionary
        is a valid no-op with empty values. This is not a completeness,
        cross-field consistency, authorization or persistence check; callers
        choose if and how to merge a successful patch.
        """
        return FormSchema._validate(self, values, require_all=False)

    def validate_with_optional(
        self, values: dict[str, _RawT], *, optional: tuple[str, ...],
    ) -> FormSchemaResult:
        """Validate required and supplied fields with explicit optional names.

        Supply a plain tuple of distinct configured keys (at most the
        number of fields). Invalid optional configuration raises before
        input validation. An empty tuple is equivalent to validate();
        naming every field is equivalent to validate_partial().

        Only absent optional keys are ignored. All supplied known fields
        undergo their usual rule, including explicit None or invalid text;
        unknown keys and existing input budgets behave exactly as in
        validate(). Missing required fields and invalid known fields
        preserve configured issue order, followed by unknown keys.
        Successful values contain only the supplied, canonical fields.
        is_partial is true whenever optional is nonempty, even if all
        fields were supplied. ok refers to chosen required completeness,
        not presence of every configured field.

        For quantity, date and note, optional=("note",) permits an absent
        note but still requires quantity and date. Nothing is added to
        the schema, submitted values, defaults or bot state.
        """
        require_all, names = FormSchema._optional_validation_mode(self, optional)
        if names:
            return FormSchema._validate(self, values, require_all=True, optional=names)
        return FormSchema._validate(self, values, require_all=require_all)

    def _optional_validation_mode(
        self, optional: tuple[str, ...],
    ) -> tuple[bool, frozenset[str]]:
        """Validate the explicit optional names once before processing input."""
        if type(optional) is not tuple:
            raise TypeError("Optional form schema keys must be a plain tuple.")
        if len(optional) > len(self._fields):
            raise ValueError("Optional form schema keys must be distinct configured names.")
        if not optional:
            return True, frozenset()
        configured = {key for key, _ in self._fields}
        names: set[str] = set()
        for raw_key in optional:
            key, _ = _key(raw_key)
            if key not in configured or key in names:
                raise ValueError("Optional form schema keys must be distinct configured names.")
            names.add(key)
        if len(names) == len(configured):
            return False, frozenset()
        return True, frozenset(names)

    def validate_with_defaults(
        self, values: dict[str, _RawT], *, defaults: dict[str, str],
    ) -> FormSchemaResult:
        """Validate a complete form after applying explicit absent-field defaults.

        Supply a plain dictionary of known field names mapped to valid
        raw text defaults. Every default must independently pass its existing
        field rule, including defaults overridden by supplied values.
        Unknown or invalid defaults raise an error before validating the
        supplied values. Default text uses the same rules and processing
        bounds as validate_partial(), and is not stored on the schema.

        Only a truly absent key receives its configured default.
        Explicit None, empty or invalid input still goes through the
        existing rule; no default replaces it. Unknown submitted keys
        remain unknown. The effective input, including applied defaults,
        is subject to the existing full validation entry and byte limits.
        Return a full FormSchemaResult with native canonical values and
        issue order. Neither caller dictionary nor the schema is changed.

        For a form with size and quantity fields, values={"size": "medium"}
        and defaults={"quantity": "1"} validate the complete form using its
        ordinary rules. No automatic reply, inference, persistence or
        authorization is performed.
        """
        if type(defaults) is not dict:
            raise TypeError("Form schema defaults must be a plain dictionary.")
        if len(defaults) > len(self._fields):
            raise ValueError("Form schema defaults must identify configured fields.")
        configured = dict(self._fields)
        copied_defaults: dict[str, str] = {}
        for raw_key, raw in defaults.items():
            key, _ = _key(raw_key)
            if key not in configured:
                raise ValueError("Form schema defaults must identify configured fields.")
            if type(raw) is not str:
                raise TypeError("Form schema defaults must be plain strings.")
            copied_defaults[key] = raw
        if not FormSchema._validate(self, copied_defaults, require_all=False).ok:
            raise ValueError("Form schema defaults must validate under their field rules.")

        if type(values) is not dict:
            raise TypeError("Form schema values must be a plain dictionary.")
        if len(values) > _MAX_SUPPLIED:
            raise ValueError("Form schema input exceeds its entry count limit.")
        merged: dict[str, object] = {}
        for raw_key, raw_value in values.items():
            key, _ = _key(raw_key)
            merged[key] = raw_value
        for key, raw in copied_defaults.items():
            if key not in merged:
                merged[key] = raw
        return FormSchema._validate(self, merged, require_all=True)

    def validate_rows(
        self, rows: list[dict[str, _RawT]] | tuple[dict[str, _RawT], ...],
        *, optional: tuple[str, ...] = (),
    ) -> FormRowsResult:
        """Validate 1–32 explicit developer-provided rows.

        Accept a plain list or tuple of plain dictionaries, retaining input
        row order. By default every field is required, as in validate().
        The same explicit optional tuple applies to every row, as in
        validate_with_optional(); validate this configuration once before
        processing rows. Only absent named optional fields are ignored;
        all known supplied values and unknown fields still undergo the
        ordinary checks. Naming every field as optional permits empty rows.
        Every row retains the same field order and per-row bounds (at most
        64 entries and a 128 KiB UTF-8 processing budget). A malformed input
        container or structural/budget error raises as in validate().
        Ordinary missing, invalid and unknown issues are gathered for all
        rows, indexed from 1.

        On success, values gives fresh canonical supplied dictionaries in
        row order; every row passed the chosen mode, not necessarily every
        schema field was supplied. On ordinary failure, the report contains
        only indices, counts and ordinary FormIssue records, with no retained
        valid row values. For quantity, date and note, optional=("note",)
        permits absent notes but requires quantity and date on every row.
        No defaults, schema mutation, state, storage, cross-row constraints,
        authorization, actual import or I/O occurs.
        """
        require_all, names = FormSchema._optional_validation_mode(self, optional)
        if type(rows) is not list and type(rows) is not tuple:
            raise TypeError("Form schema rows must be a plain list or tuple.")
        if not 1 <= len(rows) <= _MAX_ROWS:
            raise ValueError("Form schema row validation requires 1 to 32 rows.")
        snapshot = tuple(rows[:_MAX_ROWS + 1])
        if not 1 <= len(snapshot) <= _MAX_ROWS:
            raise ValueError("Form schema row validation requires 1 to 32 rows.")
        if any(type(row) is not dict for row in snapshot):
            raise TypeError("Form schema rows must contain plain dictionaries.")

        complete: list[_CanonicalRow] = []
        invalid: list[int] = []
        issues: list[FormRowIssue] = []
        for index, row in enumerate(snapshot, 1):
            if names:
                result = FormSchema._validate(self, row, require_all=True, optional=names)
            else:
                result = FormSchema._validate(self, row, require_all=require_all)
            if not result.ok:
                invalid.append(index)
                issues.extend(FormRowIssue(index, issue) for issue in result.issues)
                complete.clear()
            elif not invalid:
                complete.append(tuple(result.values.items()))
        return FormRowsResult._create(
            len(snapshot), tuple(invalid), tuple(issues),
            None if invalid else tuple(complete),
        )

    def _validate(
        self, values: dict[str, _RawT], *, require_all: bool,
        optional: frozenset[str] = frozenset(),
    ) -> FormSchemaResult:
        if type(values) is not dict:
            raise TypeError("Form schema values must be a plain dictionary.")
        if len(values) > _MAX_SUPPLIED:
            raise ValueError("Form schema input exceeds its entry count limit.")

        configured = dict(self._fields)
        known: dict[str, object] = {}
        unknown: list[str] = []
        total = 0
        # Exact dict.items() yields the stored key/value pair without looking
        # the key up again (which could compare against a hostile colliding key
        # before its own type has been validated).
        for raw_key, raw in values.items():
            key, size = _key(raw_key)
            total += size
            if key in configured:
                reason, size = _inspect_text(raw)
                if reason is None:
                    total += size
                known[key] = raw
            else:
                unknown.append(key)
            if total > _MAX_RAW_BYTES:
                raise ValueError("Form schema input exceeds its total UTF-8 processing limit.")

        results: list[tuple[str, _Result]] = []
        missing: list[str] = []
        issues: list[FormIssue] = []
        for key, rule in self._fields:
            if key in known:
                result = rule.parse(known[key])
                results.append((key, result))
                if result.reason is not None:
                    issues.append(FormIssue._create(key, "invalid", result.reason))
            elif require_all and key not in optional:
                missing.append(key)
                issues.append(FormIssue._create(key, "missing"))
        issues.extend(FormIssue._create(key, "unknown") for key in unknown)
        return FormSchemaResult._create(tuple(results), tuple(missing), tuple(unknown), tuple(issues),
                                        is_partial=not require_all or bool(optional))
