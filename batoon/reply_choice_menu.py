"""Caller-owned reply keyboard label snapshots with stable semantic keys."""
from dataclasses import dataclass, field
from typing import Self, TypeVar, cast, overload

from .client import Bot
from .forms import FormField, FormResult, _inspect_text
from .keyboard import ReplyKeyboardMarkup
from .locale import LocaleCatalog
from .models import Message
from .prompt_binding import PromptBinding, PromptResult
from .state import _JSONValue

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
    _row_sizes: tuple[int, ...] = field(repr=False)

    @overload
    def __init__(
        self, options: dict[str, str], *, columns: int = 2,
        trim: bool = False, persian_letters: bool = False,
    ) -> None: ...

    @overload
    def __init__(
        self, options: dict[str, _LabelT], *, columns: int = 2,
        trim: bool = False, persian_letters: bool = False,
    ) -> None: ...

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
            label = cast(str, value)
            reason, size = _inspect_text(label)
            if reason is not None or not label.strip():
                raise ValueError("Reply choice labels must contain bounded, nonblank, valid UTF-8 text.")
            total += size
            if total > _MAX_TOTAL_BYTES:
                raise ValueError("Reply choice menu exceeds its total UTF-8 text limit.")
            copied.append((key, label))
        if not copied:
            raise ValueError("Reply choice menu requires between 1 and 64 options.")
        labels = tuple(label for _, label in copied)
        # Reuse the same normalization/collision/trim checks as parsing, so
        # every displayed label is itself a valid unambiguous selection.
        rule = FormField.choice(labels, trim=trim, persian_letters=persian_letters)
        object.__setattr__(self, "_options", tuple(copied))
        object.__setattr__(self, "_rule", rule)
        object.__setattr__(self, "_columns", columns)
        object.__setattr__(self, "_row_sizes", ())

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

    def with_rows(self, *rows: list[str] | tuple[str, ...]) -> Self:
        """Return a detached menu with explicit rows of existing stable keys.

        Each configured key must occur exactly once in the supplied nonempty
        rows. Row order and key order determine display order. Matching rules
        and captured labels remain unchanged. This layout replaces uniform
        columns and is persisted as a version-2 snapshot.
        """
        if not 1 <= len(rows) <= _MAX_OPTIONS:
            raise ValueError("Reply choice layout requires between 1 and 64 rows.")
        labels = self.labels
        ordered: dict[str, str] = {}
        sizes: list[int] = []
        for row in rows:
            if type(row) not in (list, tuple):
                raise TypeError("Reply choice layout rows must be plain lists or tuples.")
            if not 1 <= len(row) <= _MAX_OPTIONS:
                raise ValueError("Reply choice layout rows require between 1 and 64 keys.")
            keys = tuple(row[:_MAX_OPTIONS + 1])
            if not 1 <= len(keys) <= _MAX_OPTIONS:
                raise ValueError("Reply choice layout rows require between 1 and 64 keys.")
            for raw_key in keys:
                key, _ = _menu_key(raw_key)
                if key not in labels or key in ordered:
                    raise ValueError("Reply choice layout requires each configured key exactly once.")
                ordered[key] = labels[key]
            sizes.append(len(keys))
        if len(ordered) != len(labels):
            raise ValueError("Reply choice layout requires each configured key exactly once.")
        result = type(self)(ordered, trim=self._rule._trim, persian_letters=self._rule._persian_letters)
        object.__setattr__(result, "_row_sizes", tuple(sizes))
        return result

    def keep_keys(self, keys: list[str] | tuple[str, ...]) -> "ReplyChoiceMenu":
        """Capture a nonempty subset of existing developer-configured choices.

        Supply distinct known keys in a plain list or tuple. The original
        display order (not request order), captured labels and matching
        options are preserved. Uniform-column layouts reflow with the
        original column count. Explicit rows keep their surviving members
        in order and drop empty rows, without moving other choices between
        rows. Return a fresh native menu, leaving the original unchanged.

        The new snapshot contains and matches only the retained choices
        under the same local text matching rules. This is not permission,
        stale-click or freshness validation; no keyboard is sent or changed
        remotely. No locale lookup, state or persistence occurs.
        """
        if type(self) is not ReplyChoiceMenu:
            raise TypeError("Reply choice subset requires a native ReplyChoiceMenu.")
        if type(keys) not in (list, tuple):
            raise TypeError("Reply choice subset keys must be a plain list or tuple.")
        try:
            options, columns, sizes, rule = self._options, self._columns, self._row_sizes, self._rule
        except AttributeError:
            raise ValueError("Reply choice subset requires an initialized menu.") from None
        if not 1 <= len(keys) <= len(options):
            raise ValueError("Reply choice subset requires nonempty distinct configured keys.")
        snapshot = tuple(keys[:_MAX_OPTIONS + 1])
        if not 1 <= len(snapshot) <= len(options):
            raise ValueError("Reply choice subset requires nonempty distinct configured keys.")
        available = {key for key, _ in options}
        retained: set[str] = set()
        for raw_key in snapshot:
            key, _ = _menu_key(raw_key)
            if key not in available or key in retained:
                raise ValueError("Reply choice subset requires nonempty distinct configured keys.")
            retained.add(key)
        labels = {key: label for key, label in options if key in retained}
        result = ReplyChoiceMenu(
            labels, columns=columns, trim=rule._trim, persian_letters=rule._persian_letters,
        )
        if sizes:
            kept_sizes: list[int] = []
            start = 0
            for size in sizes:
                count = sum(key in retained for key, _ in options[start:start + size])
                if count:
                    kept_sizes.append(count)
                start += size
            object.__setattr__(result, "_row_sizes", tuple(kept_sizes))
        return result

    def relabel(self, labels: dict[str, str]) -> "ReplyChoiceMenu":
        """Capture replacement display labels without changing this layout.

        Supply exactly the existing key set in a plain dictionary. Incoming
        dictionary order does not change the captured key order; uniform
        columns or explicit row sizes and matching options are retained.
        Validate every new label and reject effective matching collisions
        with the existing native constructor. Return a fresh native menu.
        The original snapshot continues to match its old labels. The new
        snapshot has no old-label fallback; only current labels and their
        configured matching equivalents can match.
        Local text matching is not proof of a button tap or freshness.
        """
        if type(self) is not ReplyChoiceMenu:
            raise TypeError("Reply choice relabel requires a native ReplyChoiceMenu.")
        if type(labels) is not dict:
            raise TypeError("Reply choice replacement labels must be a plain dictionary.")
        try:
            options, columns, sizes, rule = self._options, self._columns, self._row_sizes, self._rule
        except AttributeError:
            raise ValueError("Reply choice relabel requires an initialized menu.") from None
        if len(labels) != len(options):
            raise ValueError("Reply choice replacement labels require exactly the configured keys.")
        captured: dict[str, str] = {}
        for raw_key, value in labels.items():
            if len(captured) >= _MAX_OPTIONS:
                raise ValueError("Reply choice replacement labels exceed the option count limit.")
            key, _ = _menu_key(raw_key)
            if type(value) is not str:
                raise TypeError("Reply choice labels must be plain strings.")
            captured[key] = value
        expected = {key for key, _ in options}
        if captured.keys() != expected:
            raise ValueError("Reply choice replacement labels require exactly the configured keys.")
        ordered = {key: captured[key] for key, _ in options}
        result = ReplyChoiceMenu(
            ordered, columns=columns, trim=rule._trim, persian_letters=rule._persian_letters,
        )
        object.__setattr__(result, "_row_sizes", sizes)
        return result

    def relabel_from_catalog(
        self, catalog: LocaleCatalog, *, language_code: object = None,
    ) -> "ReplyChoiceMenu":
        """Capture current catalog labels for the same keys and layout.

        Use the explicit exact/primary/default lookup for every existing key,
        never an inferred user locale. Missing keys or invalid/ambiguous
        displayed labels fail without changing either snapshot. Preserve
        matching options, key order and row layout as in relabel().
        """
        if type(self) is not ReplyChoiceMenu:
            raise TypeError("Reply choice relabel requires a native ReplyChoiceMenu.")
        if type(catalog) is not LocaleCatalog:
            raise TypeError("Reply choice menu requires a LocaleCatalog instance.")
        try:
            options = self._options
        except AttributeError:
            raise ValueError("Reply choice relabel requires an initialized menu.") from None
        labels = {key: catalog.text(key, language_code=language_code) for key, _ in options}
        return self.relabel(labels)

    def to_dict(self) -> dict[str, _JSONValue]:
        """Return a fresh versioned snapshot of displayed labels and matching settings.

        The explicit payload contains labels and keys; it is not redacted.
        No persistence, locale lookup or sending occurs.
        """
        options: list[_JSONValue] = []
        for key, label in self._options:
            pair: list[_JSONValue] = [key, label]
            options.append(pair)
        if self._row_sizes:
            rows: list[_JSONValue] = []
            start = 0
            for size in self._row_sizes:
                row: list[_JSONValue] = [key for key, _ in self._options[start:start + size]]
                rows.append(row)
                start += size
            return {
                "schema_version": 2, "options": options, "rows": rows,
                "trim": self._rule._trim, "persian_letters": self._rule._persian_letters,
            }
        return {
            "schema_version": 1, "options": options, "columns": self._columns,
            "trim": self._rule._trim, "persian_letters": self._rule._persian_letters,
        }

    @classmethod
    def from_dict(cls, payload: object) -> Self:
        """Restore exact version-1 (columns) or version-2 (explicit rows) snapshots."""
        if type(payload) is not dict:
            raise TypeError("Reply choice snapshot must be a plain dictionary.")
        # Validate keys before selecting the layout shape. Do not compare
        # unvalidated key or version objects to strings or integers.
        if len(payload) != 5:
            raise ValueError("Reply choice snapshot requires exactly its supported fields.")
        for key in payload:
            if type(key) is not str:
                raise TypeError("Reply choice snapshot keys must be plain strings.")
        allowed = {"schema_version", "options", "trim", "persian_letters"}
        custom_layout = "rows" in payload
        allowed.add("rows" if custom_layout else "columns")
        record: dict[str, object] = {}
        for key, value in payload.items():
            if type(key) is not str:
                raise TypeError("Reply choice snapshot keys must be plain strings.")
            if len(key) > 32 or key not in allowed or len(record) >= len(allowed):
                raise ValueError("Reply choice snapshot requires exactly its supported fields.")
            record[key] = value
        if record.keys() != allowed:
            raise ValueError("Reply choice snapshot requires exactly its supported fields.")
        version = record["schema_version"]
        columns = 2 if custom_layout else record["columns"]
        trim, persian = record["trim"], record["persian_letters"]
        if type(version) is not int or type(columns) is not int or type(trim) is not bool or type(persian) is not bool:
            raise TypeError("Reply choice snapshot version, columns and matching options have invalid types.")
        if version != (2 if custom_layout else 1):
            raise ValueError("Unsupported reply choice snapshot version.")
        raw = record["options"]
        if type(raw) is not list:
            raise TypeError("Reply choice snapshot options must be a plain list.")
        if not 1 <= len(raw) <= _MAX_OPTIONS:
            raise ValueError("Reply choice snapshot requires between 1 and 64 options.")
        rows = tuple(raw[:_MAX_OPTIONS + 1])
        if not 1 <= len(rows) <= _MAX_OPTIONS:
            raise ValueError("Reply choice snapshot requires between 1 and 64 options.")
        labels: dict[str, str] = {}
        for row in rows:
            if type(row) is not list:
                raise TypeError("Reply choice snapshot option pairs must be plain lists.")
            if len(row) != 2:
                raise ValueError("Reply choice snapshot option pairs need exactly two entries.")
            pair = tuple(row[:3])
            if len(pair) != 2:
                raise ValueError("Reply choice snapshot option pairs need exactly two entries.")
            key, _ = _menu_key(pair[0])
            label = pair[1]
            if type(label) is not str:
                raise TypeError("Reply choice labels must be plain strings.")
            if key in labels:
                raise ValueError("Reply choice snapshot option keys must be unique.")
            labels[key] = label
        menu = cls(labels, columns=columns, trim=trim, persian_letters=persian)
        if not custom_layout:
            return menu
        raw_layout = record["rows"]
        if type(raw_layout) is not list:
            raise TypeError("Reply choice snapshot rows must be a plain list.")
        if not 1 <= len(raw_layout) <= _MAX_OPTIONS:
            raise ValueError("Reply choice layout requires between 1 and 64 rows.")
        layout: list[list[str]] = []
        for raw_row in raw_layout[:_MAX_OPTIONS + 1]:
            if type(raw_row) is not list:
                raise TypeError("Reply choice snapshot layout rows must be plain lists.")
            if not 1 <= len(raw_row) <= _MAX_OPTIONS:
                raise ValueError("Reply choice layout rows require between 1 and 64 keys.")
            keys: list[str] = []
            for raw_key in raw_row[:_MAX_OPTIONS + 1]:
                key, _ = _menu_key(raw_key)
                keys.append(key)
            layout.append(keys)
        return menu.with_rows(*layout)

    def keyboard(self) -> ReplyKeyboardMarkup:
        """Fresh reply keyboard containing only the displayed text labels."""
        labels = tuple(label for _, label in self._options)
        if self._row_sizes:
            rows: list[tuple[str, ...]] = []
            start = 0
            for size in self._row_sizes:
                rows.append(labels[start:start + size])
                start += size
            return ReplyKeyboardMarkup(*rows)
        return ReplyKeyboardMarkup.from_buttons(labels, columns=self._columns)

    def parse(self, value: object) -> FormResult[str]:
        """Match one text input and return the stable configured key, not its label."""
        result = self._rule.parse(value)
        if not result.ok:
            return result
        return FormResult(value=ReplyChoiceMenu._stable_key(self, result.value), reason=None)

    def _stable_key(self, label: str | None) -> str:
        for key, configured in self._options:
            if configured == label:
                return key
        # The detached rule only returns canonical labels from this snapshot.
        raise RuntimeError("Reply choice menu returned an inconsistent label.")

    def parse_reply(
        self, message: Message, *, bot: Bot, chat_id: int, prompt_id: int,
        user_id: int, thread_id: int | None = None,
    ) -> PromptResult[str]:
        """Match a reported quoted reply to the configured prompt and displayed label."""
        result = PromptBinding(
            bot, chat_id=chat_id, prompt_id=prompt_id, user_id=user_id,
            thread_id=thread_id, field=self._rule,
        ).decode(message)
        if not result.ok:
            return result
        key = ReplyChoiceMenu._stable_key(self, result.value)
        return PromptResult[str]._create(key, None)
