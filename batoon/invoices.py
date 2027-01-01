"""Input types and local validation for explicit Bale wallet requests."""
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, NoReturn, Self


def _text(value: object, field: str, *, max_chars: int | None = None) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{field} must be a string.")
    if not value.strip() or (max_chars is not None and len(value) > max_chars):
        raise ValueError(f"Invalid {field} length.")
    # Python strings can contain isolated surrogate code points that are not valid UTF-8.
    if any(0xD800 <= ord(ch) <= 0xDFFF for ch in value):
        raise ValueError(f"{field} must contain valid Unicode text.")
    return value


@dataclass(frozen=True, slots=True, repr=False)
class LabeledPrice:
    """One line of an invoice; amount is an exact integer number of rials."""
    label: str
    amount: int

    def __post_init__(self) -> None:
        _text(self.label, "label")
        if type(self.amount) is not int:
            raise TypeError("amount must be an integer number of rials.")


_MAX_PLAN_ITEMS = 64
_MAX_PLAN_QUANTITY = 1_000_000
_MAX_PLAN_RIALS = 2**63 - 1


@dataclass(frozen=True, slots=True, init=False, repr=False)
class InvoicePricePlan:
    """Pure integer-rial preparation of a local developer-owned estimate.

    Each explicit ordered entry is (label, quantity, unit_rials). Line
    amounts are quantity times unit_rials; the total is their exact sum.
    Accept 1–64 plain tuples, labels of at most 128 characters, positive
    quantities up to 1,000,000, and nonnegative integer rial values. Each
    unit price, line amount and total must fit signed 64 bits. Zero prices
    and a zero total are allowed as local estimates. Labels,
    unit amounts and quantities are not fetched or inferred. There is no
    tax, discount, currency conversion, payment, authorization, invoice
    submission, wallet access, provider guarantee or I/O.
    """

    _lines: tuple[tuple[str, int, int, int], ...] = field(repr=False)
    total_rials: int = field(repr=False)

    def __init__(self, items: list[tuple[str, int, int]] | tuple[tuple[str, int, int], ...]) -> None:
        if hasattr(self, "_lines"):
            raise TypeError("InvoicePricePlan cannot be initialized more than once.")
        if type(items) not in (list, tuple):
            raise TypeError("Invoice price plan requires a plain list or tuple.")
        if not 1 <= len(items) <= _MAX_PLAN_ITEMS:
            raise ValueError("Invoice price plan requires between 1 and 64 items.")
        snapshot = tuple(items[:_MAX_PLAN_ITEMS + 1])
        if not 1 <= len(snapshot) <= _MAX_PLAN_ITEMS:
            raise ValueError("Invoice price plan requires between 1 and 64 items.")
        total = 0
        lines: list[tuple[str, int, int, int]] = []
        for item in snapshot:
            if type(item) is not tuple or len(item) != 3:
                raise TypeError("Invoice price plan requires plain (label, quantity, unit_rials) tuples.")
            label, quantity, unit_rials = item
            if type(label) is not str or type(quantity) is not int or type(unit_rials) is not int:
                raise TypeError("Invoice price plan requires plain labels and integer quantities and rials.")
            _text(label, "price plan label", max_chars=128)
            if not 1 <= quantity <= _MAX_PLAN_QUANTITY:
                raise ValueError("Invoice price plan quantity must be between 1 and 1000000.")
            if not 0 <= unit_rials <= _MAX_PLAN_RIALS:
                raise ValueError("Invoice price plan unit rials must be nonnegative and fit signed 64 bits.")
            amount = quantity * unit_rials
            total += amount
            if amount > _MAX_PLAN_RIALS or total > _MAX_PLAN_RIALS:
                raise ValueError("Invoice price plan line or total exceeds the signed 64-bit rial limit.")
            lines.append((label, quantity, unit_rials, amount))
        object.__setattr__(self, "_lines", tuple(lines))
        object.__setattr__(self, "total_rials", total)

    @property
    def line_count(self) -> int:
        return len(self._lines)

    @property
    def items(self) -> tuple[tuple[str, int, int], ...]:
        """Exact detached developer configuration in original order."""
        return tuple((label, quantity, unit) for label, quantity, unit, _ in self._lines)

    def prices(self) -> tuple[LabeledPrice, ...]:
        """Return fresh native line records, without creating any invoice."""
        return tuple(LabeledPrice(label, amount) for label, _, _, amount in self._lines)

    def __repr__(self) -> str:
        return f"InvoicePricePlan(lines={self.line_count})"

    def __copy__(self) -> Self:
        return self

    def __deepcopy__(self, memo: object) -> Self:
        return self

    def __setstate__(self, state: object) -> NoReturn:
        raise TypeError("Invoice price plans cannot be restored.")

    def __reduce_ex__(self, protocol: object) -> NoReturn:
        raise TypeError("Invoice price plans cannot be serialized.")


def _invoice_fields(
    title: str, description: str, payload: str, provider_token: str, prices: Sequence[LabeledPrice],
) -> dict[str, Any]:
    _text(title, "title", max_chars=32)
    _text(description, "description", max_chars=255)
    _text(payload, "payload")
    if len(payload.encode("utf-8")) > 128:
        raise ValueError("payload must be between 1 and 128 UTF-8 bytes.")
    _text(provider_token, "provider_token")
    if not isinstance(prices, Sequence) or isinstance(prices, (str, bytes, bytearray, memoryview)):
        raise TypeError("prices must be a sequence of LabeledPrice items.")
    lines = tuple(prices)
    if not lines:
        raise ValueError("At least one LabeledPrice is required.")
    price_data = []
    for line in lines:
        if not isinstance(line, LabeledPrice):
            raise TypeError("prices must contain only LabeledPrice items.")
        label = _text(line.label, "label")
        amount = line.amount
        if type(amount) is not int:
            raise TypeError("amount must be an integer number of rials.")
        price_data.append({"label": label, "amount": amount})
    return {"title": title, "description": description, "payload": payload, "provider_token": provider_token,
            "prices": price_data}
