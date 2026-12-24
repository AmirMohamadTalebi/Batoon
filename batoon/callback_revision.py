"""Opt-in revisioned integer payloads for caller-owned menus."""
from dataclasses import dataclass, field
from typing import Literal

from .keyboard import _check_callback_data, _check_callback_namespace, callback_value

_MIN_I64 = -(2**63)
_MAX_I64 = 2**63 - 1
_Reason = Literal["malformed", "stale", "out_of_range"]


def _canonical_integer(text: str, *, minimum: int, maximum: int) -> int | None:
    # The complete callback is already byte-bounded. Further cap the numeric
    # spelling before conversion to the fixed signed 64-bit protocol domain.
    if not 1 <= len(text) <= 20:
        return None
    negative = text.startswith("-")
    digits = text[1:] if negative else text
    if not digits.isascii() or not digits.isdecimal():
        return None
    if digits.startswith("0") and (negative or len(digits) > 1):
        return None
    number = int(text)
    return number if minimum <= number <= maximum else None


@dataclass(frozen=True, slots=True, init=False)
class CallbackRevisionResult:
    """A decoded integer or neutral rejection reason; its repr hides the value.

    Only CallbackRevision.decode() applies a configured revision and bounds.
    This result is not an authorization or proof of the sender's intentions.
    """

    value: int | None = field(repr=False)
    reason: _Reason | None

    def __init__(self, value: int | None, reason: _Reason | None) -> None:
        if hasattr(self, "value"):
            raise TypeError("CallbackRevisionResult cannot be initialized more than once.")
        if reason is None:
            if type(value) is not int or not _MIN_I64 <= value <= _MAX_I64:
                raise ValueError("A successful revisioned callback requires a signed 64-bit integer.")
        elif (type(reason) is not str
              or reason not in ("malformed", "stale", "out_of_range")
              or value is not None):
            raise ValueError("A rejected revisioned callback requires a known reason and no value.")
        object.__setattr__(self, "value", value)
        object.__setattr__(self, "reason", reason)

    @property
    def ok(self) -> bool:
        return self.reason is None


@dataclass(frozen=True, slots=True, init=False)
class CallbackRevision:
    """Encode and decode an integer menu selection under an explicit revision.

    Wire format: namespace:revision:value, using existing grouped callback
    data and its 64-byte UTF-8 limit. Revision is a nonnegative signed 64-bit
    integer. Selection values use signed 64-bit integers and the caller's
    inclusive current minimum/maximum. All numeric wire fields are canonical
    ASCII decimals, not human-entered form numbers.

    The caller chooses and changes the revision; nothing generates or stores
    it. On decode, any syntactically valid different revision is stale, even
    when its selection is outside today's range. Knowledge of a revision
    cannot establish identity, ownership, authorization or current existence. Reusing
    a revision makes old same-revision data indistinguishable; a decode is
    a local snapshot, not an atomic guard on a later state change.
    No routing, replies, state changes, cryptography or network I/O occurs.
    """

    namespace: str = field(repr=False)
    revision: int = field(kw_only=True, repr=False)
    minimum: int = field(kw_only=True, repr=False)
    maximum: int = field(kw_only=True, repr=False)

    def __init__(self, namespace: str, *, revision: int, minimum: int, maximum: int) -> None:
        if hasattr(self, "namespace"):
            raise TypeError("CallbackRevision cannot be initialized more than once.")
        _check_callback_namespace(namespace)
        if any(type(number) is not int for number in (revision, minimum, maximum)):
            raise TypeError("Revisioned callback revision and bounds must be integers.")
        if not 0 <= revision <= _MAX_I64:
            raise ValueError("Revisioned callback revision must be a nonnegative signed 64-bit integer.")
        if not _MIN_I64 <= minimum <= maximum <= _MAX_I64:
            raise ValueError("Revisioned callback bounds must be ordered signed 64-bit integers.")
        # Every currently configured selection must fit, including the
        # longest signed spelling at either endpoint and the current revision.
        longest = max((str(minimum), str(maximum)), key=len)
        _check_callback_data(f"{namespace}:{revision}:{longest}")
        object.__setattr__(self, "namespace", namespace)
        object.__setattr__(self, "revision", revision)
        object.__setattr__(self, "minimum", minimum)
        object.__setattr__(self, "maximum", maximum)

    def encode(self, value: int) -> str:
        """Return full grouped data for InlineButton.callback(), without registering a route."""
        if type(value) is not int:
            raise TypeError("Revisioned callback value must be an integer.")
        if not self.minimum <= value <= self.maximum:
            raise ValueError("Revisioned callback value is outside the configured range.")
        data = f"{self.namespace}:{self.revision}:{value}"
        _check_callback_data(data)
        return data

    def decode(self, data: object) -> CallbackRevisionResult:
        """Check syntax, then revision, then current range; invalid input never echoes data."""
        suffix = callback_value(data, namespace=self.namespace)
        if suffix is None:
            return CallbackRevisionResult(value=None, reason="malformed")
        revision_text, separator, value_text = suffix.partition(":")
        if not separator:
            return CallbackRevisionResult(value=None, reason="malformed")
        received_revision = _canonical_integer(revision_text, minimum=0, maximum=_MAX_I64)
        value = _canonical_integer(value_text, minimum=_MIN_I64, maximum=_MAX_I64)
        if received_revision is None or value is None:
            return CallbackRevisionResult(value=None, reason="malformed")
        if received_revision != self.revision:
            return CallbackRevisionResult(value=None, reason="stale")
        if not self.minimum <= value <= self.maximum:
            return CallbackRevisionResult(value=None, reason="out_of_range")
        return CallbackRevisionResult(value=value, reason=None)
