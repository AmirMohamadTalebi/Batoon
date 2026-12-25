"""One explicit local acknowledgement attempt, without automatic replies."""
from __future__ import annotations

from threading import Lock
from typing import Literal, NoReturn

from .client import Bot
from .models import CallbackQuery, _answer_callback, _callback_answer_params


CallbackAcknowledgementPhase = Literal["idle", "attempting", "returned_true", "returned_false", "uncertain"]


class CallbackAcknowledgement:
    """Track one explicit local attempt to answer a callback.

    Share this exact instance between helpers. This is not a global
    deduplicator: ordinary CallbackQuery.answer() and separate trackers
    remain independent. A true result is not proof of client rendering,
    and an exception/cancellation can leave the remote outcome uncertain.
    """

    __slots__ = ("_lock", "_bot", "_callback_id", "_phase")

    def __init__(self, callback: CallbackQuery) -> None:
        if hasattr(self, "_lock"):
            raise TypeError("CallbackAcknowledgement cannot be initialized more than once.")
        if not issubclass(type(callback), CallbackQuery) or not issubclass(type(callback._bot), Bot):
            raise TypeError("CallbackAcknowledgement requires a typed callback with a Bot.")
        callback_id = callback.id
        if type(callback_id) is not str:
            raise TypeError("Callback acknowledgement ID must be a plain string.")
        # Reuse the same neutral validation as an ordinary acknowledgement.
        _callback_answer_params(callback_id, None, False)
        raw = callback.raw
        if type(raw) is not dict:
            raise TypeError("CallbackAcknowledgement requires plain callback data.")
        if "id" in raw and (type(raw["id"]) is not str or raw["id"] != callback_id):
            raise ValueError("CallbackAcknowledgement has inconsistent callback identity.")
        self._lock = Lock()
        self._bot = callback._bot
        self._callback_id = callback_id
        self._phase: CallbackAcknowledgementPhase = "idle"

    @property
    def phase(self) -> CallbackAcknowledgementPhase:
        """Current process-local attempt state; no error or callback contents."""
        with self._lock:
            return self._phase

    def __repr__(self) -> str:
        return f"CallbackAcknowledgement(phase={self.phase!r})"

    async def answer(self, text: str | None = None, *, show_alert: bool = False) -> bool:
        """Validate, reserve one attempt, then perform the ordinary acknowledgement.

        Preflight errors do not consume an idle instance. Once reserved, all
        outcomes consume it, including False, exceptions and cancellation.
        Neither retry nor a fallback acknowledgement is attempted.
        """
        params = _callback_answer_params(self._callback_id, text, show_alert)
        with self._lock:
            if self._phase != "idle":
                raise RuntimeError("Callback acknowledgement has already been attempted.")
            self._phase = "attempting"
        try:
            result = await _answer_callback(self._bot, params)
        except BaseException:
            with self._lock:
                self._phase = "uncertain"
            raise
        with self._lock:
            self._phase = "returned_true" if result else "returned_false"
        return result

    def __copy__(self) -> NoReturn:
        raise TypeError("CallbackAcknowledgement cannot be copied.")

    def __deepcopy__(self, memo: object) -> NoReturn:
        raise TypeError("CallbackAcknowledgement cannot be copied.")

    def __getstate__(self) -> NoReturn:
        raise TypeError("CallbackAcknowledgement cannot be serialized.")

    def __setstate__(self, state: object) -> NoReturn:
        raise TypeError("CallbackAcknowledgement cannot restore serialized state.")

    def __reduce__(self) -> NoReturn:
        raise TypeError("CallbackAcknowledgement cannot be serialized.")

    def __reduce_ex__(self, protocol: object) -> NoReturn:
        raise TypeError("CallbackAcknowledgement cannot be serialized.")
