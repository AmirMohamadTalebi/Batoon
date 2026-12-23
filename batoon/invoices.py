"""Input types and local validation for explicit Bale wallet requests."""
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any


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
