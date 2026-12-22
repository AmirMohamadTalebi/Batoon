"""Application-owned, opt-in conversation state."""
import json
import math
from dataclasses import dataclass, field
from typing import Protocol, TypeAlias

_JSONValue: TypeAlias = (
    str | int | float | bool | None | list["_JSONValue"] | dict[str, "_JSONValue"]
)
_StateData: TypeAlias = dict[str, _JSONValue]


@dataclass(frozen=True, slots=True)
class ConversationState:
    """A detached state name and JSON data snapshot for one chat and one user."""
    state: str = field(repr=False)
    data: _StateData = field(repr=False)


class StateStore(Protocol):
    """An async store scoped to one App or an explicitly managed namespace."""

    async def get(self, chat_id: int, user_id: int) -> ConversationState | None: ...

    async def set(
        self, chat_id: int, user_id: int, state: str, *, data: _StateData | None = None,
    ) -> None: ...

    async def clear(self, chat_id: int, user_id: int) -> bool: ...


@dataclass(frozen=True, slots=True)
class BoundState:
    """Explicit state operations for one captured conversation key."""
    _store: StateStore = field(repr=False)
    _key: tuple[int, int] = field(repr=False)

    async def get(self) -> ConversationState | None:
        return await self._store.get(*self._key)

    async def set(self, state: str, *, data: _StateData | None = None) -> None:
        await self._store.set(*self._key, state, data=data)

    async def clear(self) -> bool:
        return await self._store.clear(*self._key)


def _state_key(chat_id: int, user_id: int) -> tuple[int, int]:
    if type(chat_id) is not int or type(user_id) is not int:
        raise TypeError("chat_id and user_id must be integers.")
    return chat_id, user_id


def _validate_utf8(value: str) -> None:
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError("State strings must be valid UTF-8.") from None


def _validate_json(value: object, ancestors: set[int]) -> None:
    if type(value) is str:
        _validate_utf8(value)
        return
    if value is None or type(value) in (int, bool):
        return
    if type(value) is float:
        if not math.isfinite(value):
            raise ValueError("State data numbers must be finite.")
        return
    if type(value) is not dict and type(value) is not list:
        raise TypeError("State data must contain only JSON types.")
    identity = id(value)
    if identity in ancestors:
        raise ValueError("State data must not contain cycles.")
    ancestors.add(identity)
    try:
        if type(value) is dict:
            for key, item in value.items():
                if type(key) is not str:
                    raise TypeError("State data object keys must be strings.")
                _validate_utf8(key)
                _validate_json(item, ancestors)
        else:
            for item in value:
                _validate_json(item, ancestors)
    finally:
        ancestors.remove(identity)


def _encode_state(state: str, data: _StateData | None) -> tuple[str, str]:
    if type(state) is not str:
        raise TypeError("state must be a string.")
    if not state.strip():
        raise ValueError("state must not be blank.")
    _validate_utf8(state)
    if data is None:
        data = {}
    if type(data) is not dict:
        raise TypeError("State data must be a JSON object.")
    try:
        _validate_json(data, set())
        return state, json.dumps(data, allow_nan=False)
    except RecursionError:
        raise ValueError("State data is nested too deeply.") from None


class MemoryStateStore:
    """In-process state. Operations do not suspend; the last completed set wins."""

    def __init__(self) -> None:
        self._states: dict[tuple[int, int], tuple[str, str]] = {}

    async def get(self, chat_id: int, user_id: int) -> ConversationState | None:
        record = self._states.get(_state_key(chat_id, user_id))
        if record is None:
            return None
        state, encoded = record
        return ConversationState(state, json.loads(encoded))

    async def set(
        self, chat_id: int, user_id: int, state: str, *, data: _StateData | None = None,
    ) -> None:
        key = _state_key(chat_id, user_id)
        self._states[key] = _encode_state(state, data)

    async def clear(self, chat_id: int, user_id: int) -> bool:
        return self._states.pop(_state_key(chat_id, user_id), None) is not None
