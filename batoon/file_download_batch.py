"""One explicit local attempt to save a caller-supplied collection of files."""
from __future__ import annotations

from dataclasses import dataclass, field
import os
from pathlib import Path, PurePath, PureWindowsPath
from threading import Lock
from typing import Literal, NoReturn, TypeVar

from .client import Bot, ResponseError, _check_download_parameters, _checked_download_target


FileDownloadBatchPhase = Literal["idle", "checking", "saving", "complete", "rejected", "uncertain"]
_Row = tuple[str, Path | str, int]
_RowT = TypeVar("_RowT", bound=_Row)
_Plan = tuple[str, Path, int]
_MAX_FILES = 32
_MAX_IDENTIFIER_CHARS = 1024
_MAX_PATH_CHARS = 4096
_MAX_TEXT_BYTES = 256 * 1024
_MAX_SIZE = 2 ** 63 - 1
_NATIVE_PATH = type(Path())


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
