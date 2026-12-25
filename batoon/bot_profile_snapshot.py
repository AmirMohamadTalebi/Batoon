"""Local comparison of explicitly supplied public bot profile values."""
from dataclasses import dataclass, field
from typing import Literal, NoReturn, Self

from .client import _check_admin_text

_ProfileField = Literal["name", "description", "short_description"]


def _validate(value: object, name: _ProfileField) -> None:
    if type(value) is not str:
        raise TypeError("Bot profile values must be plain strings.")
    if name == "name":
        _check_admin_text(value, name, 64, empty=False, nonblank=True)
    elif name == "description":
        _check_admin_text(value, name, 512, empty=True, nonblank=False)
    else:
        _check_admin_text(value, name, 255, empty=True, nonblank=False)


@dataclass(frozen=True, slots=True, init=False)
class BotProfileSnapshot:
    """Caller-supplied values, not an atomic or fresh remote profile."""

    name: str = field(repr=False)
    description: str = field(repr=False)
    short_description: str = field(repr=False)

    def __init__(self, *, name: str, description: str, short_description: str) -> None:
        if hasattr(self, "name"):
            raise TypeError("BotProfileSnapshot cannot be initialized more than once.")
        _validate(name, "name")
        _validate(description, "description")
        _validate(short_description, "short_description")
        object.__setattr__(self, "name", name)
        object.__setattr__(self, "description", description)
        object.__setattr__(self, "short_description", short_description)

    def __copy__(self) -> Self:
        return self

    def __deepcopy__(self, memo: object) -> Self:
        return self

    def __getstate__(self) -> NoReturn:
        raise TypeError("Bot profile snapshots cannot be serialized.")

    def __reduce__(self) -> NoReturn:
        raise TypeError("Bot profile snapshots cannot be serialized.")

    def __reduce_ex__(self, protocol: object) -> NoReturn:
        raise TypeError("Bot profile snapshots cannot be serialized.")

    def __setstate__(self, state: object) -> NoReturn:
        raise TypeError("Bot profile snapshots cannot be restored.")

    def diff(
        self, *, name: str | None = None, description: str | None = None,
        short_description: str | None = None,
    ) -> tuple[_ProfileField, ...]:
        """Return changed field names only, with no request or automatic apply."""
        fields: tuple[tuple[_ProfileField, str | None, str], ...] = (
            ("name", name, self.name),
            ("description", description, self.description),
            ("short_description", short_description, self.short_description),
        )
        if all(value is None for _, value, _ in fields):
            raise ValueError("Provide at least one bot profile field to compare.")
        for key, value, _ in fields:
            if value is not None:
                _validate(value, key)
        return tuple(key for key, value, current in fields if value is not None and value != current)
