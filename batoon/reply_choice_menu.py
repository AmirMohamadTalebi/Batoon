"""Caller-owned reply keyboard label snapshots with stable semantic keys."""
from dataclasses import dataclass, field
from typing import TypeVar

from .forms import FormField, FormResult, _inspect_text
from .keyboard import ReplyKeyboardMarkup
from .locale import LocaleCatalog

_MAX_OPTIONS = 64
_MAX_KEY_BYTES = 128
_MAX_TOTAL_BYTES = 512 * 1024
_LabelT = TypeVar("_LabelT")


def _menu_key(value: object) -> tuple[str, int]:
    if type(value) is not str:
        raise TypeError("Reply choice keys must be plain strings.")
    if not 1 <= len(value) <= _MAX_KEY_BYTES or not value.strip() or any(ord(char) < 32 or ord(char) == 127 for char in value):
        raise ValueError("Reply choice keys must be bounded, nonblank text without ASCII controls.")
    size: int | None = None
    try:
        size = len(value.encode("utf-8"))
    except UnicodeError:
        pass
    if size is None or size > _MAX_KEY_BYTES:
        raise ValueError("Reply choice keys must contain bounded, valid UTF-8.")
    return value, size


@dataclass(frozen=True, slots=True, init=False, repr=False)
class ReplyChoiceMenu:
    """Immutable snapshot of displayed reply labels mapped to stable keys.

    Capture the labels exactly as displayed, optionally via LocaleCatalog.
    Save/restore the explicit labels and matching options in caller-owned
    state rather than reselecting a locale when a reply arrives. Labels use
    existing FormField.choice matching: exact by default, optional explicit
    trim and Arabic yeh/kaf equivalence. With trim=True the configured label
    must already be stripped. Ambiguous effective labels are rejected.

    This is local text matching. A manually typed string can match just like
    a tapped reply button; nothing proves a button click, identity, permission,
    freshness or current state. No routing, sending, automatic removal,
    translation, persistence or network I/O occurs.
    """

    _options: tuple[tuple[str, str], ...] = field(repr=False)
    _rule: FormField[str] = field(repr=False)
    _columns: int = field(repr=False)

    def __init__(
        self, options: dict[str, _LabelT], *, columns: int = 2,
        trim: bool = False, persian_letters: bool = False,
    ) -> None:
        if hasattr(self, "_options"):
            raise TypeError("ReplyChoiceMenu cannot be initialized more than once.")
        if type(options) is not dict:
            raise TypeError("Reply choice options must be a plain dictionary.")
        if not 1 <= len(options) <= _MAX_OPTIONS:
            raise ValueError("Reply choice menu requires between 1 and 64 options.")
        if type(columns) is not int:
            raise TypeError("Reply choice columns must be an integer.")
        if not 1 <= columns <= _MAX_OPTIONS:
            raise ValueError("Reply choice columns must be between 1 and 64.")
        if type(trim) is not bool or type(persian_letters) is not bool:
            raise TypeError("Reply choice matching options must be booleans.")
        copied: list[tuple[str, str]] = []
        total = 0
        for raw_key, value in options.items():
            if len(copied) >= _MAX_OPTIONS:
                raise ValueError("Reply choice menu exceeds its option count limit.")
            key, size = _menu_key(raw_key)
            total += size
            if type(value) is not str:
                raise TypeError("Reply choice labels must be plain strings.")
            reason, size = _inspect_text(value)
            if reason is not None or not value.strip():
                raise ValueError("Reply choice labels must contain bounded, nonblank, valid UTF-8 text.")
            total += size
            if total > _MAX_TOTAL_BYTES:
                raise ValueError("Reply choice menu exceeds its total UTF-8 text limit.")
            copied.append((key, value))
        if not copied:
            raise ValueError("Reply choice menu requires between 1 and 64 options.")
        labels = tuple(label for _, label in copied)
        # Reuse the same normalization/collision/trim checks as parsing, so
        # every displayed label is itself a valid unambiguous selection.
        rule = FormField.choice(labels, trim=trim, persian_letters=persian_letters)
        object.__setattr__(self, "_options", tuple(copied))
        object.__setattr__(self, "_rule", rule)
        object.__setattr__(self, "_columns", columns)

    def __setstate__(self, state: object) -> None:
        raise TypeError("ReplyChoiceMenu cannot be restored by mutating its fields.")

    def __repr__(self) -> str:
        return f"ReplyChoiceMenu(option_count={len(self._options)})"

    @classmethod
    def from_catalog(
        cls, catalog: LocaleCatalog, keys: list[str] | tuple[str, ...], *, language_code: object = None,
        columns: int = 2, trim: bool = False, persian_letters: bool = False,
    ) -> "ReplyChoiceMenu":
        """Capture the catalog's exact/primary/default labels for one display."""
        if type(catalog) is not LocaleCatalog:
            raise TypeError("Reply choice menu requires a LocaleCatalog instance.")
        if type(keys) not in (list, tuple):
            raise TypeError("Reply choice keys must be a plain list or tuple.")
        if not 1 <= len(keys) <= _MAX_OPTIONS:
            raise ValueError("Reply choice menu requires between 1 and 64 keys.")
        snapshot = tuple(keys[:_MAX_OPTIONS + 1])
        if not 1 <= len(snapshot) <= _MAX_OPTIONS:
            raise ValueError("Reply choice menu requires between 1 and 64 keys.")
        labels: dict[str, str] = {}
        for raw_key in snapshot:
            key, _ = _menu_key(raw_key)
            if key in labels:
                raise ValueError("Reply choice keys must be unique.")
            labels[key] = catalog.text(key, language_code=language_code)
        return cls(labels, columns=columns, trim=trim, persian_letters=persian_letters)

    @property
    def labels(self) -> dict[str, str]:
        """Fresh key-to-label snapshot in configured display order."""
        return dict(self._options)

    def keyboard(self) -> ReplyKeyboardMarkup:
        """Fresh reply keyboard containing only the displayed text labels."""
        return ReplyKeyboardMarkup.from_buttons(tuple(label for _, label in self._options), columns=self._columns)

    def parse(self, value: object) -> FormResult[str]:
        """Match one text input and return the stable configured key, not its label."""
        result = self._rule.parse(value)
        if not result.ok:
            return result
        for key, label in self._options:
            if label == result.value:
                return FormResult(value=key, reason=None)
        # The detached rule only returns canonical labels from this snapshot.
        raise RuntimeError("Reply choice menu returned an inconsistent label.")
