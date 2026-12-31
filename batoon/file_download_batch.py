"""One explicit local attempt to save a caller-supplied collection of files."""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
import os
from pathlib import Path, PurePath, PureWindowsPath
from threading import Lock
from typing import Literal, NoReturn, Protocol, Self, TypeVar, cast, get_args, overload

from .client import Bot, ResponseError, _check_download_parameters, _checked_download_target
from .message_handle import MessageHandle
from .models import Chat, Message, _MediaKind, _is_telegram_bot


FileDownloadBatchPhase = Literal["idle", "checking", "saving", "complete", "rejected", "uncertain"]
_Row = tuple[str, Path | str, int]
_RowT = TypeVar("_RowT", bound=_Row)
_MessageRow = tuple[Message, _MediaKind, Path | str, int]
_MessageRowT = TypeVar("_MessageRowT", bound=_MessageRow)
_BatchT = TypeVar("_BatchT", bound="FileDownloadBatch", covariant=True)
_Plan = tuple[str, Path, int]
_MAX_FILES = 32
_MAX_PHOTO_VARIANTS = 128
_MEDIA_KINDS = get_args(_MediaKind)
_PLAIN_WIRE_TYPES = (type(None), bool, int, float, str, dict, list, tuple)
_MAX_IDENTIFIER_CHARS = 1024
_MAX_PATH_CHARS = 4096
_MAX_TEXT_BYTES = 256 * 1024
_MAX_SIZE = 2 ** 63 - 1
_NATIVE_PATH = type(Path())


class _PlannedBatchFactory(Protocol[_BatchT]):
    def __call__(self, bot: Bot, files: list[_Row], *, max_total_size: int) -> _BatchT: ...


def _size(value: object) -> int:
    if type(value) is not int:
        raise TypeError("Download batch sizes must be plain integers.")
    if not 0 <= value <= _MAX_SIZE:
        raise ValueError("Download batch sizes must be nonnegative signed 64-bit integers.")
    return value


def _text_bytes(value: str, *, limit: int) -> int:
    if type(value) is not str:
        raise TypeError("Download batch identifiers and paths must be plain strings.")
    if len(value) > limit:
        raise ValueError("Download batch text exceeds its size limit.")
    size: int | None = None
    try:
        size = len(value.encode("utf-8"))
    except UnicodeError:
        pass
    if size is None:
        raise ValueError("Download batch text must be valid UTF-8.")
    return size


def _lexical_parts(path: PurePath) -> tuple[str, ...]:
    if isinstance(path, PureWindowsPath):
        # pathlib's Windows comparisons use lowercase names; POSIX keeps
        # their case and distinguishes a double leading slash.
        return tuple(part.lower() for part in path.parts)
    return path.parts


def _lexically_overlap(left: tuple[str, ...], right: tuple[str, ...]) -> bool:
    if len(left) <= len(right):
        return left == right[:len(left)]
    return right == left[:len(right)]


def _plan(files: object, max_total: int) -> tuple[_Plan, ...]:
    if type(files) is not list and type(files) is not tuple:
        raise TypeError("Download batch requires a plain list or tuple of file plans.")
    if not 1 <= len(files) <= _MAX_FILES:
        raise ValueError("Download batch requires 1 to 32 files.")
    raw = tuple(files[:_MAX_FILES + 1])
    if not 1 <= len(raw) <= _MAX_FILES:
        raise ValueError("Download batch requires 1 to 32 files.")
    reserved = raw_bytes = retained_bytes = 0
    keys: set[tuple[str, ...]] = set()
    result: list[_Plan] = []
    for row in raw:
        if type(row) is not tuple or len(row) != 3:
            raise TypeError("Each download batch plan must be a plain (file_id, destination, max_size) tuple.")
        file_id, destination, limit = row
        if type(file_id) is not str:
            raise TypeError("Download batch file IDs must be plain strings.")
        if type(destination) is not str and type(destination) is not _NATIVE_PATH:
            raise TypeError("Download batch destinations must be plain strings or native Paths.")
        limit = _size(limit)
        reserved += limit
        if reserved > max_total:
            raise ValueError("Download batch reserved size exceeds its total limit.")
        id_bytes = _text_bytes(file_id, limit=_MAX_IDENTIFIER_CHARS)
        raw_bytes += id_bytes + _text_bytes(str(destination), limit=_MAX_PATH_CHARS)
        if raw_bytes > _MAX_TEXT_BYTES:
            raise ValueError("Download batch exceeds its total identifier/path byte limit.")
        _check_download_parameters(file_id, destination, limit)
        # Match native anchoring, without resolving symlinks or changing the
        # actual target's lexical .. semantics. Freeze the current directory.
        target = Path(destination).absolute()
        if not target.is_absolute():
            raise ValueError("Download batch destination could not be anchored to an absolute path.")
        retained_bytes += id_bytes + _text_bytes(str(target), limit=_MAX_PATH_CHARS)
        if retained_bytes > _MAX_TEXT_BYTES:
            raise ValueError("Download batch exceeds its total identifier/path byte limit.")
        # Conservative purely lexical conflict check, not filesystem identity.
        # This can reject ambiguous paths, and cannot detect every alias.
        key = _lexical_parts(Path(os.path.normcase(os.path.normpath(str(target)))))
        if any(_lexically_overlap(key, old) for old in keys):
            raise ValueError("Download batch destinations must not repeat or lexically contain one another.")
        keys.add(key)
        result.append((file_id, target, limit))
    return tuple(result)


def _plain_wire_value(value: object) -> bool:
    return any(type(value) is native for native in _PLAIN_WIRE_TYPES)


def _guard_media_mapping(value: object) -> None:
    # The native inventory ignores absent/invalid ordinary JSON variants,
    # but this factory must not invoke a custom mapping, string or object
    # while retrieving a file ID from caller-provided native Message data.
    if not _plain_wire_value(value):
        raise TypeError("Message attachment metadata must use plain wire values.")
    if type(value) is dict and (
        any(type(key) is not str for key in value)
        or any(not _plain_wire_value(item) for item in value.values())
    ):
        raise TypeError("Message attachment metadata must use plain wire values.")


def _message_inventory(bot: Bot, message: Message) -> dict[_MediaKind, str]:
    if type(message) is not Message:
        raise TypeError("Download selections require native Messages.")
    try:
        raw, chat, source_bot = message.raw, message.chat, message._bot
        message_id, text = message.message_id, message.text
    except AttributeError:
        raise ValueError("Download selections require initialized Messages.") from None
    if source_bot is not bot:
        raise ValueError("Download selections must belong to the same Bot.")
    if (type(raw) is not dict or any(type(key) is not str for key in raw)
            or type(chat) is not Chat or (text is not None and type(text) is not str)):
        raise ValueError("Download selections require ordinary reported message metadata.")
    reported = raw.get("chat")
    if (type(reported) is not dict or any(type(key) is not str for key in reported)
            or type(raw.get("message_id")) is not int or type(message_id) is not int
            or raw["message_id"] != message_id or type(reported.get("id")) is not int):
        raise ValueError("Download selections require consistent reported message coordinates.")
    try:
        if type(chat.id) is not int or chat.id != reported["id"]:
            raise ValueError("Download selections require consistent reported chat coordinates.")
        telegram = _is_telegram_bot(bot)
        if "type" not in reported:
            if telegram or chat.type is not None:
                raise ValueError("Download selections require consistent reported chat type.")
        else:
            kind = reported["type"]
            allowed = ("private", "group", "supergroup", "channel") if telegram else ("private", "group", "channel")
            if type(kind) is not str or kind not in allowed or type(chat.type) is not str or chat.type != kind:
                raise ValueError("Download selections require consistent reported chat type.")
        # Use the native ordinary address validation, without sending or
        # retaining a handle. This also rejects special Telegram contexts.
        MessageHandle.from_message(message)
    except AttributeError:
        raise ValueError("Download selections require initialized Messages.") from None
    for kind in _MEDIA_KINDS:
        value = raw.get(kind)
        _guard_media_mapping(value)
        if kind == "photo" and (type(value) is list or type(value) is tuple):
            if len(value) > _MAX_PHOTO_VARIANTS:
                raise ValueError("Message selections cannot exceed 128 reported photo variants.")
            for variant in value:
                _guard_media_mapping(variant)
        elif kind == "animation" and type(value) is dict:
            _guard_media_mapping(value.get("thumbnail"))
    return {item.kind: item.file_id for item in Message.inspect_media(message)}


@dataclass(frozen=True, slots=True, init=False)
class FileDownloadReceipt:
    """One native successful return, with the reserved maximum (not actual size)."""

    file_index: int
    path: Path = field(repr=False)
    reserved_max_size: int

    def __init__(self) -> None:
        raise TypeError("Use FileDownloadBatch to obtain a download receipt.")

    @classmethod
    def _create(cls, index: int, path: Path, limit: int) -> FileDownloadReceipt:
        item = object.__new__(cls)
        object.__setattr__(item, "file_index", index)
        object.__setattr__(item, "path", path)
        object.__setattr__(item, "reserved_max_size", limit)
        return item

    def __copy__(self) -> NoReturn:
        raise TypeError("Download receipts cannot be copied.")

    def __deepcopy__(self, memo: object) -> NoReturn:
        raise TypeError("Download receipts cannot be copied.")

    def __getstate__(self) -> NoReturn:
        raise TypeError("Download receipts cannot be serialized.")

    def __setstate__(self, state: object) -> NoReturn:
        raise TypeError("Download receipts cannot restore serialized state.")

    def __reduce__(self) -> NoReturn:
        raise TypeError("Download receipts cannot be serialized.")

    def __reduce_ex__(self, protocol: object) -> NoReturn:
        raise TypeError("Download receipts cannot be serialized.")


@dataclass(frozen=True, slots=True)
class FileDownloadProgress:
    """One immutable count-only view of a local batch, not remote confirmation."""

    phase: FileDownloadBatchPhase
    planned_count: int
    attempted_count: int
    completed_count: int


@dataclass(frozen=True, slots=True, init=False)
class FileDownloadPreview:
    """An immutable idle snapshot of anchored destinations and reserved caps.

    Each target is (Path, reserved_max_size), in the local planned order.
    Accessing targets explicitly reveals local paths; repr omits them.
    There are no file IDs, actual sizes, availability or identity checks.
    A caller may retain this snapshot after the batch attempt, but it is
    not a receipt, permission, retry or filesystem-state guarantee.
    """

    targets: tuple[tuple[Path, int], ...] = field(repr=False)

    def __init__(self) -> None:
        raise TypeError("Use FileDownloadBatch.preview() to obtain a preview.")

    @property
    def file_count(self) -> int:
        return len(self.targets)

    @property
    def reserved_total_max_size(self) -> int:
        """Sum of planned per-file maximums, not observed download sizes."""
        return sum(limit for _, limit in self.targets)

    def __repr__(self) -> str:
        return (f"FileDownloadPreview(file_count={self.file_count}, "
                f"reserved_total_max_size={self.reserved_total_max_size})")

    @classmethod
    def _create(cls, targets: tuple[tuple[Path, int], ...]) -> FileDownloadPreview:
        result = object.__new__(cls)
        object.__setattr__(result, "targets", targets)
        return result

    def __copy__(self) -> FileDownloadPreview:
        return self

    def __deepcopy__(self, memo: object) -> FileDownloadPreview:
        return self

    def __reduce_ex__(self, protocol: object) -> NoReturn:
        raise TypeError("File download previews cannot be serialized.")

    def __setstate__(self, state: object) -> NoReturn:
        raise TypeError("File download previews cannot be restored.")


class FileDownloadBatch:
    """Explicit local sequential save of 1–32 caller-selected file IDs/paths.

    IDs/paths are bounded to 1024/4096 code points; raw and anchored text
    each have a 256 KiB combined UTF-8 limit. The sum of per-file reserved
    max_size limits may not exceed max_total_size.
    Limits are decoded stream write caps enforced by the native downloader,
    not measured total network/disk usage or filesystem identity guarantees.
    Read-only preflight of every path precedes the first native call; paths can
    still change later. Native no-overwrite publication is unchanged.
    Use a native Bot on its owning async loop. No filename inference, retry,
    rollback/delete of earlier files, content safety, or authorization proof.
    A failed path may already exist after a native publication/cleanup failure.
    """

    __slots__ = ("_lock", "_bot", "_plan", "_planned", "_phase", "_attempted", "_receipts")

    def __init__(
        self, bot: Bot, files: list[_RowT] | tuple[_RowT, ...], *, max_total_size: int,
    ) -> None:
        if hasattr(self, "_lock"):
            raise TypeError("FileDownloadBatch cannot be initialized more than once.")
        if type(bot) is not Bot:
            raise TypeError("FileDownloadBatch requires a native Bot.")
        plan = _plan(files, _size(max_total_size))
        self._lock = Lock()
        self._bot = bot
        self._plan = plan
        self._planned = len(plan)
        self._phase: FileDownloadBatchPhase = "idle"
        self._attempted = 0
        self._receipts: list[FileDownloadReceipt] = []

    @overload
    @classmethod
    def from_messages(
        cls, bot: Bot, rows: list[_MessageRow] | tuple[_MessageRow, ...], *,
        max_total_size: int,
    ) -> Self: ...

    @overload
    @classmethod
    def from_messages(
        cls, bot: Bot, rows: list[_MessageRowT] | tuple[_MessageRowT, ...], *,
        max_total_size: int,
    ) -> Self: ...

    @classmethod
    def from_messages(
        cls, bot: Bot, rows: Sequence[_MessageRow], *, max_total_size: int,
    ) -> Self:
        """Prepare one ordered batch of explicitly selected native attachments.

        Each of 1–32 plain rows is (message, kind, destination, max_size).
        Messages must have consistent ordinary reported addresses and the
        exact supplied Bot; kinds are photo, video, document, audio, voice,
        animation or sticker. The existing native inventory selects the best
        photo, and malformed/missing selected media is rejected. Up to 128
        reported photo variants per source message are inspected. No filename,
        file unique ID, alternative kind or access permission is inferred.

        Read each source inventory once, then use the existing native batch
        validation, path anchoring, size budgets and lexical conflict checks.
        The resulting batch retains only its usual file IDs, paths and caps;
        source messages are not kept. No download, target stat, directory or
        file creation occurs here. Only a later explicit save() attempts I/O.
        As with native media inspection, callers must not concurrently mutate
        source metadata. Reported IDs are not proof of authorization, file
        availability or safety.
        """
        if type(bot) is not Bot:
            raise TypeError("Download selections require a native Bot.")
        if type(rows) is not list and type(rows) is not tuple:
            raise TypeError("Download selections must be a plain list or tuple.")
        if not 1 <= len(rows) <= _MAX_FILES:
            raise ValueError("Download selections require 1 to 32 rows.")
        snapshot = tuple(rows[:_MAX_FILES + 1])
        if not 1 <= len(snapshot) <= _MAX_FILES:
            raise ValueError("Download selections require 1 to 32 rows.")
        total = _size(max_total_size)
        inventories: dict[int, dict[_MediaKind, str]] = {}
        plan: list[_Row] = []
        for row in snapshot:
            if type(row) is not tuple or len(row) != 4:
                raise TypeError("Each download selection must be a plain (message, kind, destination, max_size) tuple.")
            message, kind, destination, limit = row
            if type(message) is not Message:
                raise TypeError("Download selections require native Messages.")
            if type(kind) is not str or kind not in _MEDIA_KINDS:
                raise ValueError("Download selections require a supported explicit media kind.")
            identity = id(message)
            inventory = inventories.get(identity)
            if inventory is None:
                inventory = _message_inventory(bot, message)
                inventories[identity] = inventory
            file_id = inventory.get(cast(_MediaKind, kind))
            if file_id is None:
                raise ValueError("A download selection has no usable media of the requested type.")
            plan.append((file_id, destination, limit))
        # The generic constructor accepts this exact normalized row type.
        # Keep normal classmethod dispatch and its keyword-only limit.
        return cast(_PlannedBatchFactory[Self], cls)(bot, plan, max_total_size=total)

    @property
    def phase(self) -> FileDownloadBatchPhase:
        with self._lock:
            return self._phase

    @property
    def attempted_count(self) -> int:
        """Local native download invocations begun, not service confirmations."""
        with self._lock:
            return self._attempted

    @property
    def progress(self) -> FileDownloadProgress:
        """Read phase and all local counts together, with no paths or I/O."""
        with self._lock:
            return FileDownloadProgress(self._phase, self._planned, self._attempted, len(self._receipts))

    def preview(self) -> FileDownloadPreview:
        """Inspect the already anchored native plan before the first attempt.

        Only destinations and reserved byte limits are returned, without
        file IDs, path resolution, stat, file access, preflight or download.
        Once an attempt starts (even if preflight rejects it), preview is
        unavailable. Previously obtained previews remain caller-owned; the
        batch releases its original plan as before.
        """
        if type(self) is not FileDownloadBatch:
            raise TypeError("File download preview requires a native FileDownloadBatch.")
        with self._lock:
            if self._phase != "idle":
                raise RuntimeError("File download batch preview is only available before an attempt.")
            return FileDownloadPreview._create(tuple((path, limit) for _, path, limit in self._plan))

    @property
    def receipts(self) -> tuple[FileDownloadReceipt, ...]:
        """Immutable progress; only native successful returns are included."""
        with self._lock:
            return tuple(self._receipts)

    def __repr__(self) -> str:
        with self._lock:
            return f"FileDownloadBatch(phase={self._phase!r}, attempted={self._attempted}, completed={len(self._receipts)})"

    async def save(self) -> tuple[FileDownloadReceipt, ...]:
        """Attempt the plan once; first failure/cancellation stops further work."""
        with self._lock:
            if self._phase != "idle":
                raise RuntimeError("File download batch has already been attempted.")
            self._phase = "checking"
            plan = self._plan
        try:
            for _, target, _ in plan:
                _checked_download_target(target)
        except BaseException:
            with self._lock:
                self._phase = "rejected"
                self._plan = ()
            raise
        with self._lock:
            self._phase = "saving"
        try:
            for index, (file_id, target, limit) in enumerate(plan):
                with self._lock:
                    self._attempted += 1
                saved = await self._bot.download_file(file_id, target, max_size=limit)
                if type(saved) is not _NATIVE_PATH or saved != target:
                    raise ResponseError("File download batch returned an unexpected destination.")
                receipt = FileDownloadReceipt._create(index, saved, limit)
                with self._lock:
                    self._receipts.append(receipt)
        except BaseException:
            with self._lock:
                self._phase = "uncertain"
                self._plan = ()
            raise
        with self._lock:
            self._phase = "complete"
            self._plan = ()
            return tuple(self._receipts)

    def __copy__(self) -> NoReturn:
        raise TypeError("File download batches cannot be copied.")

    def __deepcopy__(self, memo: object) -> NoReturn:
        raise TypeError("File download batches cannot be copied.")

    def __getstate__(self) -> NoReturn:
        raise TypeError("File download batches cannot be serialized.")

    def __setstate__(self, state: object) -> NoReturn:
        raise TypeError("File download batches cannot restore serialized state.")

    def __reduce__(self) -> NoReturn:
        raise TypeError("File download batches cannot be serialized.")

    def __reduce_ex__(self, protocol: object) -> NoReturn:
        raise TypeError("File download batches cannot be serialized.")
