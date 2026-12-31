"""Application-owned, opt-in conversation state."""
from abc import ABC, abstractmethod
import json
import math
import secrets
from dataclasses import dataclass, field
from threading import Lock
from typing import Protocol, TypeAlias, TypeVar, cast, overload

_JSONValue: TypeAlias = (
    str | int | float | bool | None | list["_JSONValue"] | dict[str, "_JSONValue"]
)
_StateData: TypeAlias = dict[str, _JSONValue]
# BoundState serializes and detaches input before forwarding to its store.
# Keep the original contextual JSON-dict overload for mixed literals, and
# accept predeclared dictionaries of narrower JSON value types as well.
_StateValueT = TypeVar("_StateValueT", bound=_JSONValue)
_GuardValue: TypeAlias = str | int | bool | None
_GuardData: TypeAlias = dict[str, _GuardValue]
_GuardValueT = TypeVar("_GuardValueT", bound=_GuardValue)
_DefaultT = TypeVar("_DefaultT")


@dataclass(frozen=True, slots=True)
class ConversationState:
    """A detached state name and JSON data snapshot for one chat and one user."""
    state: str = field(repr=False)
    data: _StateData = field(repr=False)


@dataclass(frozen=True, slots=True)
class RevisionedDraft:
    """Detached revisioned draft snapshot and whether a record was newly initialized."""

    snapshot: ConversationState = field(repr=False)
    revision: int = field(repr=False)
    created: bool


class RevisionedDraftStateStore(ABC):
    """Opt in to atomic creation or resume of one revisioned conversation."""

    @abstractmethod
    async def open_revisioned(
        self, chat_id: int, user_id: int, stage: str, *, revision_key: str = "revision",
        data: _StateData | None = None,
    ) -> RevisionedDraft | None:
        """Create only if absent; otherwise resume the same valid stage.

        Generate the routing revision only on creation, within the atomic
        operation. Never reset an existing record. Return None for a different
        stage or unusable revision. Return an exact detached native snapshot.
        """


class RevisingDraftStateStore(ABC):
    """Opt in to editing an exact revisioned draft and changing its routing revision."""

    @abstractmethod
    async def revise_draft(
        self, chat_id: int, user_id: int, stage: str, *, revision: int,
        data: _StateData, revision_key: str = "revision",
    ) -> RevisionedDraft | None:
        """Atomically match stage/revision, merge, rotate revision and return receipt.

        Generate a new revision only if the existing draft matches. Return
        None on mismatch and never create or replace a missing draft.
        """


class StateStore(Protocol):
    """An async store scoped to one App or an explicitly managed namespace."""

    async def get(self, chat_id: int, user_id: int) -> ConversationState | None: ...

    async def set(
        self, chat_id: int, user_id: int, state: str, *, data: _StateData | None = None,
    ) -> None: ...

    async def clear(self, chat_id: int, user_id: int) -> bool: ...


class InspectingStateStore(ABC):
    """Opt in to reading a conversation without initializing persistent storage."""

    @abstractmethod
    async def peek(self, chat_id: int, user_id: int) -> ConversationState | None:
        """Read an existing state snapshot; never create a database, table or record."""


class TransitionStateStore(ABC):
    """Opt in to an atomic state-name change without extending the legacy store protocol."""

    @abstractmethod
    async def transition(
        self, chat_id: int, user_id: int, expected: str | None, new_state: str, *,
        data: _StateData | None = None,
    ) -> bool:
        """Replace name and data iff the current name matches; None expects no record."""


class MergingTransitionStateStore(ABC):
    """Opt in to changing stage while retaining the existing top-level data."""

    @abstractmethod
    async def transition_merge(
        self, chat_id: int, user_id: int, expected: str | None, new_state: str, *,
        data: _StateData | None = None,
    ) -> bool:
        """Atomically match the stage, shallow-merge data and move to the new stage.

        None expects no record. The destination must differ from the expected
        stage. Implementations called directly must enforce the JSON data and
        conversation-key contract and preserve atomicity.
        """


class MatchingTransitionStateStore(ABC):
    """Opt in to one atomic stage and exact scalar-data guarded transition."""

    @abstractmethod
    async def transition_match(
        self, chat_id: int, user_id: int, expected: str, new_state: str, *,
        expected_data: _GuardData, data: _StateData | None = None,
    ) -> ConversationState | None:
        """Atomically match stage and present exact scalar values, merge, advance.

        Return a detached native new-stage receipt or None on mismatch.
        Neither the StateStore protocol nor legacy stage-only semantics change.
        Implementations called directly must validate the full contract and
        never fall back to separate read/write operations.
        """


class PruningTransitionStateStore(ABC):
    """Opt in to one atomic change of stage with selected top-level key removal and merge."""

    @abstractmethod
    async def transition_prune(
        self, chat_id: int, user_id: int, expected: str, new_state: str, *,
        remove: tuple[str, ...], data: _StateData | None = None,
    ) -> bool:
        """Match an existing stage, remove keys, merge data and change stage atomically.

        The removed keys and patch keys cannot overlap. Absent removed keys
        are harmless; an absent record or mismatched stage returns False.
        Implementations called directly must validate the public contract and
        preserve atomicity. This is not revision/ABA or historical erasure.
        """


@dataclass(frozen=True, slots=True, init=False)
class TakenStateData:
    """Detached values removed by a successful taking transition."""

    _encoded: str = field(repr=False)

    def __init__(self, values: dict[str, _StateValueT]) -> None:
        if hasattr(self, "_encoded"):
            raise TypeError("TakenStateData cannot be initialized more than once.")
        object.__setattr__(self, "_encoded", _encode_data(values))

    @property
    def values(self) -> _StateData:
        """Return a fresh JSON data snapshot of the removed, present keys."""
        values: _StateData = json.loads(self._encoded)
        return values

    def __setstate__(self, state: object) -> None:
        raise TypeError("TakenStateData does not support state restoration.")


class TakingTransitionStateStore(ABC):
    """Opt in to returning the values removed during an atomic stage change."""

    @abstractmethod
    async def transition_take(
        self, chat_id: int, user_id: int, expected: str, new_state: str, *,
        remove: tuple[str, ...], data: _StateData | None = None,
    ) -> TakenStateData | None:
        """Return exact present removed values, or None on a stage mismatch.

        An empty successful receipt is distinct from None. Implementations
        called directly must validate the public contract and preserve atomicity.
        """


class UpdatingStateStore(ABC):
    """Opt in to atomic data updates without changing the existing store protocols."""

    @abstractmethod
    async def update_data(
        self, chat_id: int, user_id: int, data: _StateData, *, expected: str | None = None,
    ) -> ConversationState | None:
        """Shallow-merge into an existing record, optionally matching its state name."""


class MatchingUpdateStateStore(ABC):
    """Opt in to exact stage and scalar-data matching for a same-stage update."""

    @abstractmethod
    async def update_match(
        self, chat_id: int, user_id: int, expected: str, *,
        expected_data: _GuardData, data: _StateData,
    ) -> ConversationState | None:
        """Atomically match the existing stage and guard, then shallow-merge.

        Return a detached updated state or None on mismatch. The current stage
        remains unchanged. Implementations must not emulate with separate
        reads and writes.
        """


class RemovingStateStore(ABC):
    """Opt in to atomic removal of selected data keys on an existing state."""

    @abstractmethod
    async def remove_data(
        self, chat_id: int, user_id: int, *keys: str, expected: str | None = None,
    ) -> ConversationState | None:
        """Remove named top-level keys, optionally matching the current state name."""


class ConditionalClearStateStore(ABC):
    """Opt in to deleting a conversation only when its current state name matches."""

    @abstractmethod
    async def clear_if(self, chat_id: int, user_id: int, expected: str) -> bool:
        """Return True only when the matching state was removed atomically."""


class MatchingClearStateStore(ABC):
    """Opt in to deleting a state only with an exact stage and scalar-data guard."""

    @abstractmethod
    async def clear_match(
        self, chat_id: int, user_id: int, expected: str, *, expected_data: _GuardData,
    ) -> bool:
        """Atomically delete one existing matching conversation; no read/write fallback."""


def _bool_state_result(result: object, operation: str) -> bool:
    if type(result) is not bool:
        raise TypeError(f"State store {operation}() must return a boolean.")
    return result


def _optional_state_result(
    result: object, operation: str, *, expected: str | None = None,
) -> ConversationState | None:
    if result is None:
        return None
    if not isinstance(result, ConversationState):
        raise TypeError(f"State store {operation}() must return a ConversationState or None.")
    # An adapter can return the annotated model with invalid runtime fields.
    # Validate its contents before a read helper mistakes corruption for absence.
    try:
        state_name = result.state
        _validate_state_name(state_name)
        if type(result.data) is not dict:
            raise TypeError
        _validate_json(result.data, set())
    except (TypeError, ValueError, RecursionError):
        pass
    else:
        # Data-only mutations do not rename a stage. A valid snapshot that
        # contradicts the supplied expected stage is not a matching receipt.
        if expected is not None and state_name != expected:
            raise ValueError(f"State store {operation}() returned a ConversationState outside the expected stage.")
        return result
    raise ValueError(f"State store {operation}() returned an invalid ConversationState.")


def _revisioned_snapshot_receipt(
    result: object, operation: str, stage: str, revision_key: str,
) -> RevisionedDraft | None:
    if result is None:
        return None
    if type(result) is not RevisionedDraft:
        raise TypeError(f"State store {operation}() must return a native RevisionedDraft or None.")
    try:
        # Exact native receipt types, one field capture, then detached data
        # validation. No adapter-controlled repeated state/data access.
        snapshot, revision, created = result.snapshot, result.revision, result.created
        if type(snapshot) is not ConversationState or type(created) is not bool:
            raise TypeError
        state_name, raw = snapshot.state, snapshot.data
        _validate_state_name(state_name)
        if state_name != stage or not _valid_draft_revision(revision):
            raise ValueError
        detached: _StateData = json.loads(_encode_data(raw))
        stored = detached.get(revision_key)
        if type(stored) is not int or stored != revision:
            raise ValueError
        return RevisionedDraft(ConversationState(stage, detached), revision, created)
    except (AttributeError, TypeError, ValueError, RuntimeError):
        pass
    raise ValueError(f"State store {operation}() returned a receipt contradicting the requested draft.")


def _revisioned_open_receipt(
    result: object, stage: str, revision_key: str, expected_initial: str,
) -> RevisionedDraft | None:
    receipt = _revisioned_snapshot_receipt(result, "open_revisioned", stage, revision_key)
    if receipt is not None and receipt.created:
        initial = {key: value for key, value in receipt.snapshot.data.items() if key != revision_key}
        if json.dumps(initial, sort_keys=True, allow_nan=False) != expected_initial:
            raise ValueError("State store open_revisioned() returned a receipt contradicting the requested draft.")
    return receipt


def _revisioned_edit_receipt(
    result: object, stage: str, revision_key: str, old_revision: int, expected_patch: str,
) -> RevisionedDraft | None:
    receipt = _revisioned_snapshot_receipt(result, "revise_draft", stage, revision_key)
    if receipt is None:
        return None
    try:
        if receipt.created or receipt.revision == old_revision:
            raise ValueError
        selected = {key: receipt.snapshot.data[key] for key in json.loads(expected_patch)}
        if json.dumps(selected, sort_keys=True, allow_nan=False) == expected_patch:
            return receipt
    except (KeyError, ValueError, TypeError, RuntimeError):
        pass
    raise ValueError("State store revise_draft() returned a receipt contradicting the requested edit.")


def _matching_merge_expectation(guard: _GuardData, patch: _StateData | None) -> str:
    # Preserve the original guards not overwritten by the patch, and judge
    # overwritten keys by their requested new values. Freeze BEFORE the await.
    return json.dumps({**guard, **({} if patch is None else patch)},
                      sort_keys=True, allow_nan=False)


def _matching_state_receipt(
    result: object, operation: str, expected_stage: str, expected_values: str,
) -> ConversationState | None:
    if result is None:
        return None
    # A custom subclass may return contradictory state/data on consecutive
    # reads. Require the exact native value object before touching its fields.
    if type(result) is not ConversationState:
        raise TypeError(f"State store {operation}() must return a native ConversationState or None.")
    try:
        # Capture both fields once, detach the entire data value, then inspect
        # and return only that snapshot. Never read the custom receipt again.
        state_name, raw_data = result.state, result.data
        _validate_state_name(state_name)
        if state_name != expected_stage:
            raise ValueError
        detached: _StateData = json.loads(_encode_data(raw_data))
        expected_keys = json.loads(expected_values)
        selected = {key: detached[key] for key in expected_keys}
        if json.dumps(selected, sort_keys=True, allow_nan=False) == expected_values:
            return ConversationState(expected_stage, detached)
    except (AttributeError, KeyError, TypeError, ValueError, RecursionError, RuntimeError):
        pass
    raise ValueError(f"State store {operation}() returned a receipt contradicting the requested stage or data.")


@dataclass(frozen=True, slots=True)
class BoundState:
    """Explicit state operations for one captured conversation key."""
    _store: StateStore = field(repr=False)
    _key: tuple[int, int] = field(repr=False)

    async def get(self) -> ConversationState | None:
        key = _state_key(*self._key)
        return _optional_state_result(await self._store.get(*key), "get")

    async def peek(self) -> ConversationState | None:
        """Inspect the existing conversation without initializing persistent storage."""
        if not isinstance(self._store, InspectingStateStore):
            raise NotImplementedError("This state store does not support inspection without initialization.")
        key = _state_key(*self._key)
        return _optional_state_result(await self._store.peek(*key), "peek")

    async def current_stage(self) -> str | None:
        """Read the exact saved stage name, or None when no conversation exists."""
        current = await self.get()
        return current.state if current is not None else None

    async def is_stage(self, name: str) -> bool:
        """Check a stage in one snapshot; this does not reserve or change it."""
        _validate_state_name(name)
        current = await self.get()
        return current is not None and current.state == name

    async def get_if_stage(self, name: str) -> ConversationState | None:
        """Return one validated snapshot only if its saved stage matches.

        This read does not reserve the stage or make a later change atomic.
        Use a conditional mutation when the stage must still match at write time.
        """
        _validate_state_name(name)
        current = await self.get()
        return current if current is not None and current.state == name else None

    async def is_any_stage(self, *names: str) -> bool:
        """Check multiple permitted stage names against one saved snapshot."""
        if not names:
            raise ValueError("Provide at least one state name to check.")
        for name in names:
            _validate_state_name(name)
        current = await self.get()
        return current is not None and current.state in names

    async def has_data_key(self, key: str) -> bool:
        """Check exact top-level key presence, even for a stored null value."""
        if type(key) is not str:
            raise TypeError("State data keys must be strings.")
        _validate_utf8(key)
        current = await self.get()
        return current is not None and key in current.data

    @overload
    async def data_value(self, key: str) -> _JSONValue: ...

    @overload
    async def data_value(self, key: str, *, default: _DefaultT) -> _JSONValue | _DefaultT: ...

    async def data_value(self, key: str, *, default: _DefaultT | None = None) -> _JSONValue | _DefaultT:
        """Read one top-level value; use default only if the key or record is absent."""
        if type(key) is not str:
            raise TypeError("State data keys must be strings.")
        _validate_utf8(key)
        current = await self.get()
        return default if current is None else current.data.get(key, default)

    async def data_values(self, *keys: str) -> _StateData:
        """Read selected top-level values from one snapshot; omit missing keys."""
        if not keys:
            raise ValueError("Provide at least one state data key to read.")
        for key in keys:
            if type(key) is not str:
                raise TypeError("State data keys must be strings.")
            _validate_utf8(key)
        current = await self.get()
        if current is None:
            return {}
        return {key: current.data[key] for key in keys if key in current.data}

    @overload
    async def set(self, state: str, *, data: _StateData | None = None) -> None: ...

    @overload
    async def set(self, state: str, *, data: dict[str, _StateValueT] | None) -> None: ...

    async def set(self, state: str, *, data: dict[str, _StateValueT] | None = None) -> None:
        # Detach valid JSON before an async custom store can suspend. Keep None
        # distinct from an explicitly empty dictionary for existing backends.
        key = _state_key(*self._key)
        name, encoded = _encode_state(state, data)
        snapshot: _StateData | None = None if data is None else json.loads(encoded)
        await self._store.set(*key, name, data=snapshot)

    async def clear(self) -> bool:
        key = _state_key(*self._key)
        return _bool_state_result(await self._store.clear(*key), "clear")

    async def clear_if(self, expected: str) -> bool:
        """Clear only if this conversation is still at the specified stage."""
        if not isinstance(self._store, ConditionalClearStateStore):
            raise NotImplementedError("This state store does not support atomic conditional clearing.")
        key = _state_key(*self._key)
        _validate_state_name(expected)
        return _bool_state_result(await self._store.clear_if(*key, expected), "clear_if")

    @overload
    async def clear_match(self, expected: str, *, expected_data: _GuardData) -> bool: ...

    @overload
    async def clear_match(self, expected: str, *, expected_data: dict[str, _GuardValueT]) -> bool: ...

    async def clear_match(self, expected: str, *, expected_data: dict[str, _GuardValueT]) -> bool:
        """Remove only a matching stage and present exact scalar values.

        A stale Cancel action cannot delete a draft with a different caller-
        managed revision. Reused revision values are not replay protection;
        this does not prove actor permission or erase other retained copies.
        A cancelled SQLite worker may still commit. No automatic retry.
        """
        if not isinstance(self._store, MatchingClearStateStore):
            raise NotImplementedError("This state store does not support atomic matching clearing.")
        key = _state_key(*self._key)
        _validate_state_name(expected)
        guard = _prepare_expected_data(expected_data)
        return _bool_state_result(
            await self._store.clear_match(*key, expected, expected_data=guard),
            "clear_match",
        )

    @overload
    async def transition(
        self, expected: str | None, new_state: str, *, data: _StateData | None = None,
    ) -> bool: ...

    @overload
    async def transition(
        self, expected: str | None, new_state: str, *, data: dict[str, _StateValueT] | None,
    ) -> bool: ...

    async def transition(
        self, expected: str | None, new_state: str, *, data: dict[str, _StateValueT] | None = None,
    ) -> bool:
        if not isinstance(self._store, TransitionStateStore):
            raise NotImplementedError("This state store does not support atomic transitions.")
        key = _state_key(*self._key)
        name, encoded = _transition_data(expected, new_state, data)
        snapshot: _StateData | None = None if data is None else json.loads(encoded)
        return _bool_state_result(
            await self._store.transition(*key, expected, name, data=snapshot), "transition",
        )

    @overload
    async def start_if_missing(self, stage: str, *, data: _StateData | None = None) -> bool: ...

    @overload
    async def start_if_missing(self, stage: str, *, data: dict[str, _StateValueT] | None) -> bool: ...

    async def start_if_missing(self, stage: str, *, data: dict[str, _StateValueT] | None = None) -> bool:
        """Atomically start a new conversation only when no state exists."""
        return await self.transition(None, stage, data=data)

    @overload
    async def open_revisioned(
        self, stage: str, *, revision_key: str = "revision", data: _StateData | None = None,
    ) -> RevisionedDraft | None: ...

    @overload
    async def open_revisioned(
        self, stage: str, *, revision_key: str = "revision", data: dict[str, _StateValueT] | None = None,
    ) -> RevisionedDraft | None: ...

    async def open_revisioned(
        self, stage: str, *, revision_key: str = "revision", data: dict[str, _StateValueT] | None = None,
    ) -> RevisionedDraft | None:
        """Atomically initialize or resume one caller-managed revisioned draft.

        Initial data is used only when there is no record. Generate a random
        nonnegative 63-bit revision only on creation; never reset existing
        values on repeated commands. A different stage or missing/malformed
        revision returns None. Revisions are public routing values, not secret,
        mathematically unique, authentic or sufficient for authorization.
        A cancelled SQLite worker may still commit. No legacy fallback.
        """
        if not isinstance(self._store, RevisionedDraftStateStore):
            raise NotImplementedError("This state store does not support atomic revisioned draft opening.")
        key = _state_key(*self._key)
        initial = _prepare_revisioned_open(stage, revision_key, data)
        expectation = json.dumps(initial, sort_keys=True, allow_nan=False)
        return _revisioned_open_receipt(
            await self._store.open_revisioned(*key, stage, revision_key=revision_key,
                                                 data=None if data is None else initial),
            stage, revision_key, expectation,
        )

    @overload
    async def revise_draft(
        self, stage: str, *, revision: int, data: _StateData, revision_key: str = "revision",
    ) -> RevisionedDraft | None: ...

    @overload
    async def revise_draft(
        self, stage: str, *, revision: int, data: dict[str, _StateValueT], revision_key: str = "revision",
    ) -> RevisionedDraft | None: ...

    async def revise_draft(
        self, stage: str, *, revision: int, data: dict[str, _StateValueT], revision_key: str = "revision",
    ) -> RevisionedDraft | None:
        """Atomically edit a matching draft and draw a different revision.

        Only a successful stage/revision guard generates a revision. The new
        revision differs from the immediately previous value but is not
        guaranteed never to match any earlier revision. Existing values outside
        the patch are preserved; the stage stays the same and created is False.
        No authorization, secret, external-delivery or cancellation guarantee.
        """
        if not isinstance(self._store, RevisingDraftStateStore):
            raise NotImplementedError("This state store does not support atomic revisioned draft editing.")
        key = _state_key(*self._key)
        edit = _prepare_revisioned_edit(stage, revision, revision_key, data)
        expectation = json.dumps(edit, sort_keys=True, allow_nan=False)
        return _revisioned_edit_receipt(
            await self._store.revise_draft(*key, stage, revision=revision,
                                            revision_key=revision_key, data=edit),
            stage, revision_key, revision, expectation,
        )

    @overload
    async def transition_merge(
        self, expected: str | None, new_state: str, *, data: _StateData | None = None,
    ) -> bool: ...

    @overload
    async def transition_merge(
        self, expected: str | None, new_state: str, *, data: dict[str, _StateValueT] | None,
    ) -> bool: ...

    async def transition_merge(
        self, expected: str | None, new_state: str, *, data: dict[str, _StateValueT] | None = None,
    ) -> bool:
        """Advance a matching stage and preserve data keys not supplied in the patch."""
        if not isinstance(self._store, MergingTransitionStateStore):
            raise NotImplementedError("This state store does not support atomic merging transitions.")
        # Enforce the public contract before calling an opted-in custom store.
        # A custom implementation may suspend before writing; detach the patch first.
        key = _state_key(*self._key)
        name, encoded = _transition_data(expected, new_state, data)
        snapshot: _StateData | None = None if data is None else json.loads(encoded)
        return _bool_state_result(
            await self._store.transition_merge(*key, expected, name, data=snapshot),
            "transition_merge",
        )

    @overload
    async def transition_match(
        self, expected: str, new_state: str, *, expected_data: _GuardData,
        data: _StateData | None = None,
    ) -> bool: ...

    @overload
    async def transition_match(
        self, expected: str, new_state: str, *, expected_data: dict[str, _GuardValueT],
        data: dict[str, _StateValueT] | None = None,
    ) -> bool: ...

    async def transition_match(
        self, expected: str, new_state: str, *, expected_data: dict[str, _GuardValueT],
        data: dict[str, _StateValueT] | None = None,
    ) -> bool:
        """Advance only when stage and specified present scalar values match.

        Values compare by exact JSON type and value (False, 0 and None are
        distinct; absence never equals None). Data shallow-merges atomically.
        Rotate caller-owned revision values for stale-button protection; this
        does not prove a revision was never reused, authorize an actor, or
        guarantee an external send. A cancelled SQLite worker may still commit.
        """
        if not isinstance(self._store, MatchingTransitionStateStore):
            raise NotImplementedError("This state store does not support atomic matching transitions.")
        key = _state_key(*self._key)
        name, guard, encoded = _prepare_matching_transition(expected, new_state, expected_data, data)
        snapshot: _StateData | None = None if data is None else json.loads(encoded)
        expectation = _matching_merge_expectation(guard, snapshot)
        receipt = _matching_state_receipt(
            await self._store.transition_match(*key, expected, name,
                                               expected_data=guard, data=snapshot),
            "transition_match", name, expectation,
        )
        return receipt is not None

    @overload
    async def transition_prune(
        self, expected: str, new_state: str, *, remove: tuple[str, ...], data: _StateData | None = None,
    ) -> bool: ...

    @overload
    async def transition_prune(
        self, expected: str, new_state: str, *, remove: tuple[str, ...], data: dict[str, _StateValueT] | None,
    ) -> bool: ...

    async def transition_prune(
        self, expected: str, new_state: str, *, remove: tuple[str, ...], data: dict[str, _StateValueT] | None = None,
    ) -> bool:
        """Atomically advance an existing stage, remove keys and shallow-merge data.

        Other top-level values are preserved. No missing record is created;
        removal of a nonexistent key is harmless. There is no automatic
        fallback for older stores or guarantee of erasure from other copies,
        and matching a stage name does not prove a specific revision.
        """
        if not isinstance(self._store, PruningTransitionStateStore):
            raise NotImplementedError("This state store does not support atomic pruning transitions.")
        key = _state_key(*self._key)
        name, patch, _ = _prepare_prune_transition(expected, new_state, remove, data)
        snapshot = None if data is None else patch
        return _bool_state_result(
            await self._store.transition_prune(*key, expected, name, remove=remove, data=snapshot),
            "transition_prune",
        )

    @overload
    async def transition_take(
        self, expected: str, new_state: str, *, remove: tuple[str, ...], data: _StateData | None = None,
    ) -> TakenStateData | None: ...

    @overload
    async def transition_take(
        self, expected: str, new_state: str, *, remove: tuple[str, ...], data: dict[str, _StateValueT] | None,
    ) -> TakenStateData | None: ...

    async def transition_take(
        self, expected: str, new_state: str, *, remove: tuple[str, ...], data: dict[str, _StateValueT] | None = None,
    ) -> TakenStateData | None:
        """Advance a matching stage and capture the values removed atomically.

        Absent keys are omitted from the receipt, even when other removed
        keys have None, False or zero values. No fallback or automatic retry.
        A SQLite worker may commit after cancellation; the outcome/receipt
        can therefore be uncertain. This is not an external-delivery or
        revision guarantee, nor erasure of any other copies.
        """
        if not isinstance(self._store, TakingTransitionStateStore):
            raise NotImplementedError("This state store does not support atomic taking transitions.")
        key = _state_key(*self._key)
        name, patch, removal = _prepare_prune_transition(expected, new_state, remove, data)
        result = await self._store.transition_take(
            *key, expected, name, remove=remove, data=None if data is None else patch,
        )
        return _optional_taken_result(result, removal)

    @overload
    async def update_data(
        self, data: _StateData, *, expected: str | None = None,
    ) -> ConversationState | None: ...

    @overload
    async def update_data(
        self, data: dict[str, _StateValueT], *, expected: str | None = None,
    ) -> ConversationState | None: ...

    async def update_data(
        self, data: dict[str, _StateValueT], *, expected: str | None = None,
    ) -> ConversationState | None:
        """Shallow-merge data without replacing the state name or creating a record."""
        if not isinstance(self._store, UpdatingStateStore):
            raise NotImplementedError("This state store does not support atomic data updates.")
        # Match the built-in stores even if an opted-in implementation suspends
        # before consuming a caller-owned form patch.
        key = _state_key(*self._key)
        snapshot = _prepare_update(data, expected)
        return _optional_state_result(
            await self._store.update_data(*key, snapshot, expected=expected), "update_data", expected=expected,
        )

    @overload
    async def update_match(
        self, expected: str, *, expected_data: _GuardData, data: _StateData,
    ) -> ConversationState | None: ...

    @overload
    async def update_match(
        self, expected: str, *, expected_data: dict[str, _GuardValueT],
        data: dict[str, _StateValueT],
    ) -> ConversationState | None: ...

    async def update_match(
        self, expected: str, *, expected_data: dict[str, _GuardValueT],
        data: dict[str, _StateValueT],
    ) -> ConversationState | None:
        """Update a matching stage and present exact scalar values atomically.

        The nonempty data patch shallow-merges without changing the stage.
        To make competing edits mutually exclusive, include a fresh value
        for a guarded revision field in each successful patch. No retry,
        external delivery or reusable revision/authorization guarantee.
        """
        if not isinstance(self._store, MatchingUpdateStateStore):
            raise NotImplementedError("This state store does not support atomic matching updates.")
        key = _state_key(*self._key)
        guard, patch = _prepare_matching_update(expected, expected_data, data)
        # Keep the original patch receipt expectation independent of a custom
        # adapter that may mutate its detached input before returning.
        expectation = _matching_merge_expectation(guard, patch)
        return _matching_state_receipt(
            await self._store.update_match(*key, expected, expected_data=guard, data=patch),
            "update_match", expected, expectation,
        )

    async def remove_data(self, *keys: str, expected: str | None = None) -> ConversationState | None:
        """Remove selected data keys without replacing the state name or creating a record."""
        if not isinstance(self._store, RemovingStateStore):
            raise NotImplementedError("This state store does not support atomic data removal.")
        # Check the public removal contract before invoking the opted-in backend.
        key = _state_key(*self._key)
        _prepare_removal(keys, expected)
        return _optional_state_result(
            await self._store.remove_data(*key, *keys, expected=expected), "remove_data", expected=expected,
        )


def _state_key(chat_id: int, user_id: int) -> tuple[int, int]:
    if type(chat_id) is not int or type(user_id) is not int:
        raise TypeError("chat_id and user_id must be integers.")
    return chat_id, user_id


def _validate_utf8(value: str) -> None:
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        pass
    else:
        return
    # Do not keep an encoding exception containing the original private value.
    raise ValueError("State strings must be valid UTF-8.")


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


def _validate_state_name(state: str) -> None:
    if type(state) is not str:
        raise TypeError("state must be a string.")
    if not state.strip():
        raise ValueError("state must not be blank.")
    _validate_utf8(state)


def _encode_state(state: str, data: dict[str, _StateValueT] | None) -> tuple[str, str]:
    _validate_state_name(state)
    return state, _encode_data({} if data is None else data)


def _encode_data(data: dict[str, _StateValueT]) -> str:
    if type(data) is not dict:
        raise TypeError("State data must be a JSON object.")
    try:
        _validate_json(data, set())
        return json.dumps(data, allow_nan=False)
    except RecursionError:
        pass
    # A chained traceback can keep the caller's deeply nested state alive.
    raise ValueError("State data is nested too deeply.")


def _transition_data(expected: str | None, new_state: str, data: dict[str, _StateValueT] | None) -> tuple[str, str]:
    if expected is not None:
        _validate_state_name(expected)
    record = _encode_state(new_state, data)
    if expected == new_state:
        raise ValueError("A transition must change the state name.")
    return record


def _valid_draft_revision(value: object) -> bool:
    return type(value) is int and 0 <= value < 2**63


def _prepare_revisioned_open(
    stage: str, revision_key: str, data: dict[str, _StateValueT] | None,
) -> _StateData:
    _validate_state_name(stage)
    if type(revision_key) is not str:
        raise TypeError("The revision key must be a string.")
    if not 1 <= len(revision_key) <= 128 or not revision_key.strip():
        raise ValueError("The revision key must contain 1 to 128 nonblank characters.")
    _validate_utf8(revision_key)
    initial: _StateData = json.loads(_encode_data({} if data is None else data))
    if revision_key in initial:
        raise ValueError("Initial data must not supply the managed revision key.")
    return initial


def _resume_revisioned_draft(
    current: ConversationState, stage: str, revision_key: str,
) -> RevisionedDraft | None:
    revision = current.data.get(revision_key)
    if current.state != stage or type(revision) is not int or not _valid_draft_revision(revision):
        return None
    return RevisionedDraft(current, revision, False)


def _create_revisioned_draft(
    stage: str, revision_key: str, initial: _StateData,
) -> tuple[str, RevisionedDraft]:
    # Only called in a native atomic operation that has established absence.
    revision = secrets.randbits(63)
    if not _valid_draft_revision(revision):
        raise ValueError("Could not generate a valid draft revision.")
    encoded = _encode_data({**initial, revision_key: revision})
    return encoded, RevisionedDraft(ConversationState(stage, json.loads(encoded)), revision, True)


def _prepare_revisioned_edit(
    stage: str, revision: int, revision_key: str, data: dict[str, _StateValueT],
) -> _StateData:
    if not _valid_draft_revision(revision):
        raise ValueError("The expected draft revision must be a nonnegative signed 64-bit integer.")
    edit = _prepare_revisioned_open(stage, revision_key, data)
    if not edit:
        raise ValueError("A revisioned edit requires a nonempty data patch.")
    return edit


def _edit_revisioned_draft(
    current: ConversationState, stage: str, old_revision: int, revision_key: str, edit: _StateData,
) -> tuple[str, RevisionedDraft] | None:
    # Called under the native writer lock. Exclude the current 63-bit value
    # from one uniformly random draw; do not generate for stale attempts.
    if current.state != stage:
        return None
    stored = current.data.get(revision_key)
    if type(stored) is not int or stored != old_revision:
        return None
    draw = secrets.randbelow(2**63 - 1)
    if type(draw) is not int or not 0 <= draw < 2**63 - 1:
        raise ValueError("Could not generate a valid draft revision.")
    revision = draw + (1 if draw >= old_revision else 0)
    encoded = _encode_data({**current.data, **edit, revision_key: revision})
    return encoded, RevisionedDraft(ConversationState(stage, json.loads(encoded)), revision, False)


def _prepare_expected_data(expected_data: dict[str, _GuardValueT]) -> _GuardData:
    if type(expected_data) is not dict:
        raise TypeError("Expected data must be a plain dictionary.")
    if not 1 <= len(expected_data) <= 16:
        raise ValueError("Provide 1 to 16 expected scalar data values.")
    guard: _GuardData = {}
    for key, value in expected_data.items():
        if type(key) is not str:
            raise TypeError("Expected data keys must be strings.")
        if not 1 <= len(key) <= 128:
            raise ValueError("Expected data keys must contain 1 to 128 characters.")
        _validate_utf8(key)
        if value is not None and type(value) not in (str, int, bool):
            raise TypeError("Expected data values must be strings, integers, booleans or None.")
        if type(value) is str:
            # The exact runtime type guard is intentional (bool and subclasses
            # must not alias integers); inform static consumers after it.
            text = cast(str, value)
            if len(text) > 512:
                raise ValueError("Expected string values must not exceed 512 characters.")
            _validate_utf8(text)
        if type(value) is int:
            number = cast(int, value)
            if not -(2**63) <= number < 2**63:
                raise ValueError("Expected integers must fit signed 64-bit range.")
        guard[key] = value
    return guard


def _prepare_matching_transition(
    expected: str, new_state: str, expected_data: dict[str, _GuardValueT],
    data: dict[str, _StateValueT] | None,
) -> tuple[str, _GuardData, str]:
    _validate_state_name(expected)
    guard = _prepare_expected_data(expected_data)
    name, encoded = _transition_data(expected, new_state, data)
    return name, guard, encoded


def _prepare_matching_update(
    expected: str, expected_data: dict[str, _GuardValueT], data: dict[str, _StateValueT],
) -> tuple[_GuardData, _StateData]:
    _validate_state_name(expected)
    guard = _prepare_expected_data(expected_data)
    patch = _prepare_update(data, expected)
    if not patch:
        raise ValueError("A matching update requires a nonempty data patch.")
    return guard, patch


def _matches_expected_data(current: _StateData, guard: _GuardData) -> bool:
    # Input guard and decoded stored data have already been validated. Avoid
    # Python's bool/int/float equality aliases and distinguish absent keys.
    return all(key in current and type(current[key]) is type(value)
               and current[key] == value for key, value in guard.items())


def _merge_transition_data(previous: _StateData, encoded_patch: str) -> str:
    patch: _StateData = json.loads(encoded_patch)
    return _encode_data({**previous, **patch})


def _prepare_update(data: dict[str, _StateValueT], expected: str | None) -> _StateData:
    if expected is not None:
        _validate_state_name(expected)
    # Detach nested caller-owned values before acquiring a lock or starting a worker.
    snapshot: _StateData = json.loads(_encode_data(data))
    return snapshot


def _prepare_removal(keys: tuple[str, ...], expected: str | None) -> frozenset[str]:
    if expected is not None:
        _validate_state_name(expected)
    if not keys:
        raise ValueError("Provide at least one state data key to remove.")
    for key in keys:
        if type(key) is not str:
            raise TypeError("State data keys must be strings.")
        _validate_utf8(key)
    return frozenset(keys)


def _remove_keys(data: _StateData, keys: frozenset[str]) -> bool:
    """Remove keys from a detached snapshot; report whether any key was present."""
    before = len(data)
    for key in keys:
        data.pop(key, None)
    return len(data) != before


def _prepare_prune_transition(
    expected: str, new_state: str, removal: tuple[str, ...], data: dict[str, _StateValueT] | None,
) -> tuple[str, _StateData, frozenset[str]]:
    _validate_state_name(expected)
    if type(removal) is not tuple:
        raise TypeError("Transition removal keys must be a plain tuple.")
    keys = _prepare_removal(removal, expected)
    name, encoded = _transition_data(expected, new_state, data)
    patch: _StateData = json.loads(encoded)
    if not keys.isdisjoint(patch):
        raise ValueError("Transition patch and removal keys must not overlap.")
    return name, patch, keys


def _optional_taken_result(result: object, removal: frozenset[str]) -> TakenStateData | None:
    if result is None:
        return None
    if type(result) is not TakenStateData:
        raise TypeError("State store transition_take() must return TakenStateData or None.")
    try:
        # Validate even a malformed adapter-produced receipt before returning
        # any values; recreate a detached, validated model.
        values = result.values
        snapshot = TakenStateData(values)
        if removal.issuperset(values):
            return snapshot
    except (AttributeError, TypeError, ValueError, RecursionError):
        pass
    raise ValueError("State store transition_take() returned invalid removed data.")


def _take_transition_record(
    previous: _StateData, patch: _StateData, removal: frozenset[str],
) -> tuple[str, TakenStateData]:
    # Both the captured values and the replacement record are validated
    # before publication under the same writer lock/transaction.
    taken = TakenStateData({key: value for key, value in previous.items() if key in removal})
    return _prune_transition_record(previous, patch, removal), taken


def _prune_transition_record(previous: _StateData, patch: _StateData, removal: frozenset[str]) -> str:
    # The previous data is a detached, decoded snapshot under the writer lock.
    _remove_keys(previous, removal)
    previous.update(patch)
    return _encode_data(previous)


class MemoryStateStore(
    InspectingStateStore, TransitionStateStore, MergingTransitionStateStore, UpdatingStateStore,
    RemovingStateStore, ConditionalClearStateStore, PruningTransitionStateStore, TakingTransitionStateStore,
    MatchingTransitionStateStore, MatchingUpdateStateStore, MatchingClearStateStore,
    RevisionedDraftStateStore, RevisingDraftStateStore,
):
    """In-process state. Operations do not suspend; the last completed set wins."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._states: dict[tuple[int, int], tuple[str, str]] = {}

    async def get(self, chat_id: int, user_id: int) -> ConversationState | None:
        key = _state_key(chat_id, user_id)
        with self._lock:
            record = self._states.get(key)
        if record is None:
            return None
        state, encoded = record
        return ConversationState(state, json.loads(encoded))

    async def peek(self, chat_id: int, user_id: int) -> ConversationState | None:
        return await self.get(chat_id, user_id)

    async def count_records(self, *, state: str | None = None) -> int:
        """Count retained records, optionally matching an exact stage name.

        One count is read under the existing store lock. No answer data is
        decoded and no records are mutated. This counts stored chat/user
        pairs, not distinct users, active sessions or completed operations.
        """
        if state is not None:
            _validate_state_name(state)
        with self._lock:
            if state is None:
                return len(self._states)
            return sum(name == state for name, _ in self._states.values())

    async def set(
        self, chat_id: int, user_id: int, state: str, *, data: _StateData | None = None,
    ) -> None:
        key = _state_key(chat_id, user_id)
        record = _encode_state(state, data)
        with self._lock:
            self._states[key] = record

    async def clear(self, chat_id: int, user_id: int) -> bool:
        key = _state_key(chat_id, user_id)
        with self._lock:
            return self._states.pop(key, None) is not None

    async def clear_if(self, chat_id: int, user_id: int, expected: str) -> bool:
        key = _state_key(chat_id, user_id)
        _validate_state_name(expected)
        with self._lock:
            current = self._states.get(key)
            if current is None or current[0] != expected:
                return False
            del self._states[key]
            return True

    async def clear_match(
        self, chat_id: int, user_id: int, expected: str, *, expected_data: _GuardData,
    ) -> bool:
        key = _state_key(chat_id, user_id)
        _validate_state_name(expected)
        guard = _prepare_expected_data(expected_data)
        with self._lock:
            current = self._states.get(key)
            if current is None or current[0] != expected:
                return False
            if not _matches_expected_data(json.loads(current[1]), guard):
                return False
            del self._states[key]
            return True

    async def transition(
        self, chat_id: int, user_id: int, expected: str | None, new_state: str, *,
        data: _StateData | None = None,
    ) -> bool:
        key = _state_key(chat_id, user_id)
        name, encoded = _transition_data(expected, new_state, data)
        return self._transition(key, expected, name, encoded, merge=False)

    async def open_revisioned(
        self, chat_id: int, user_id: int, stage: str, *, revision_key: str = "revision",
        data: _StateData | None = None,
    ) -> RevisionedDraft | None:
        key = _state_key(chat_id, user_id)
        initial = _prepare_revisioned_open(stage, revision_key, data)
        with self._lock:
            current = self._states.get(key)
            if current is not None:
                return _resume_revisioned_draft(
                    ConversationState(current[0], json.loads(current[1])), stage, revision_key)
            encoded, receipt = _create_revisioned_draft(stage, revision_key, initial)
            self._states[key] = (stage, encoded)
            return receipt

    async def revise_draft(
        self, chat_id: int, user_id: int, stage: str, *, revision: int,
        data: _StateData, revision_key: str = "revision",
    ) -> RevisionedDraft | None:
        key = _state_key(chat_id, user_id)
        edit = _prepare_revisioned_edit(stage, revision, revision_key, data)
        with self._lock:
            current = self._states.get(key)
            if current is None:
                return None
            revised = _edit_revisioned_draft(ConversationState(current[0], json.loads(current[1])),
                                             stage, revision, revision_key, edit)
            if revised is None:
                return None
            encoded, receipt = revised
            self._states[key] = (stage, encoded)
            return receipt

    async def transition_merge(
        self, chat_id: int, user_id: int, expected: str | None, new_state: str, *,
        data: _StateData | None = None,
    ) -> bool:
        key = _state_key(chat_id, user_id)
        name, encoded = _transition_data(expected, new_state, data)
        return self._transition(key, expected, name, encoded, merge=True)

    async def transition_match(
        self, chat_id: int, user_id: int, expected: str, new_state: str, *,
        expected_data: _GuardData, data: _StateData | None = None,
    ) -> ConversationState | None:
        key = _state_key(chat_id, user_id)
        name, guard, encoded = _prepare_matching_transition(expected, new_state, expected_data, data)
        with self._lock:
            current = self._states.get(key)
            if current is None or current[0] != expected:
                return None
            previous: _StateData = json.loads(current[1])
            if not _matches_expected_data(previous, guard):
                return None
            merged = _merge_transition_data(previous, encoded)
            self._states[key] = (name, merged)
            return ConversationState(name, json.loads(merged))

    async def transition_prune(
        self, chat_id: int, user_id: int, expected: str, new_state: str, *,
        remove: tuple[str, ...], data: _StateData | None = None,
    ) -> bool:
        key = _state_key(chat_id, user_id)
        name, patch, removal = _prepare_prune_transition(expected, new_state, remove, data)
        with self._lock:
            current = self._states.get(key)
            if current is None or current[0] != expected:
                return False
            encoded = _prune_transition_record(json.loads(current[1]), patch, removal)
            self._states[key] = (name, encoded)
            return True

    async def transition_take(
        self, chat_id: int, user_id: int, expected: str, new_state: str, *,
        remove: tuple[str, ...], data: _StateData | None = None,
    ) -> TakenStateData | None:
        key = _state_key(chat_id, user_id)
        name, patch, removal = _prepare_prune_transition(expected, new_state, remove, data)
        with self._lock:
            current = self._states.get(key)
            if current is None or current[0] != expected:
                return None
            encoded, taken = _take_transition_record(json.loads(current[1]), patch, removal)
            self._states[key] = (name, encoded)
            return taken

    def _transition(
        self, key: tuple[int, int], expected: str | None, name: str, encoded: str, *, merge: bool,
    ) -> bool:
        with self._lock:
            current = self._states.get(key)
            if (current[0] if current is not None else None) != expected:
                return False
            if merge and current is not None:
                encoded = _merge_transition_data(json.loads(current[1]), encoded)
            self._states[key] = (name, encoded)
            return True

    async def update_data(
        self, chat_id: int, user_id: int, data: _StateData, *, expected: str | None = None,
    ) -> ConversationState | None:
        key = _state_key(chat_id, user_id)
        patch = _prepare_update(data, expected)
        with self._lock:
            current = self._states.get(key)
            if current is None or (expected is not None and current[0] != expected):
                return None
            name, encoded = current
            merged: _StateData = json.loads(encoded)
            merged.update(patch)
            self._states[key] = (name, _encode_data(merged))
            return ConversationState(name, merged)

    async def update_match(
        self, chat_id: int, user_id: int, expected: str, *,
        expected_data: _GuardData, data: _StateData,
    ) -> ConversationState | None:
        key = _state_key(chat_id, user_id)
        guard, patch = _prepare_matching_update(expected, expected_data, data)
        with self._lock:
            current = self._states.get(key)
            if current is None or current[0] != expected:
                return None
            previous: _StateData = json.loads(current[1])
            if not _matches_expected_data(previous, guard):
                return None
            previous.update(patch)
            self._states[key] = (expected, _encode_data(previous))
            return ConversationState(expected, previous)

    async def remove_data(
        self, chat_id: int, user_id: int, *keys: str, expected: str | None = None,
    ) -> ConversationState | None:
        key = _state_key(chat_id, user_id)
        removal = _prepare_removal(keys, expected)
        with self._lock:
            current = self._states.get(key)
            if current is None or (expected is not None and current[0] != expected):
                return None
            name, encoded = current
            data: _StateData = json.loads(encoded)
            if _remove_keys(data, removal):
                self._states[key] = (name, _encode_data(data))
            return ConversationState(name, data)
