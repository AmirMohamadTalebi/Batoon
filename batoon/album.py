"""Typed album items; document/audio albums are Telegram-only."""
from collections.abc import Callable, Iterator, Sequence
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field
import os
from pathlib import Path
import stat
import re
from typing import Any, BinaryIO, Literal, TypeVar

from ._upload import _open_upload_stream


@dataclass(frozen=True, slots=True)
class AlbumPhoto:
    media: str | Path = field(repr=False)
    caption: str | None = field(default=None, repr=False)


@dataclass(frozen=True, slots=True)
class AlbumVideo:
    media: str | Path = field(repr=False)
    caption: str | None = field(default=None, repr=False)
    width: int | None = None
    height: int | None = None
    duration: int | None = None
    thumbnail: Path | None = field(default=None, repr=False)


@dataclass(frozen=True, slots=True)
class AlbumDocument:
    """One Telegram document album item; group only with other documents."""

    media: str | Path = field(repr=False)
    caption: str | None = field(default=None, repr=False)


@dataclass(frozen=True, slots=True)
class AlbumAudio:
    """One Telegram audio album item; group only with other audio."""

    media: str | Path = field(repr=False)
    caption: str | None = field(default=None, repr=False)


def _extended_album_kind(item: object) -> Literal["document", "audio"] | None:
    # Determine actual type identity/inheritance without an application
    # object's overridable __class__ getter during platform preflight.
    cls = type(item)
    if issubclass(cls, AlbumDocument):
        return "document"
    if issubclass(cls, AlbumAudio):
        return "audio"
    return None


_T = TypeVar("_T")
_SURROGATES = re.compile("[\ud800-\udfff]")


def _wire_text(value: str, label: str) -> None:
    # Keep accepted str subclasses on the original iterable path.
    if type(value) is str:
        invalid = not value.isascii() and _SURROGATES.search(value) is not None
    else:
        invalid = any(0xD800 <= ord(char) <= 0xDFFF for char in value)
    if invalid:
        raise ValueError(f"{label} must contain valid Unicode text.")


def _local_io(operation: Callable[[], _T], label: str) -> _T:
    # Preserve the error type and errno for recovery decisions, but not the
    # filename or native message, which can include a private directory.
    error: Exception
    try:
        return operation()
    except (FileNotFoundError, NotADirectoryError) as native:
        # Keep the existing FileNotFoundError contract for a missing leaf or
        # a non-directory ancestor; callers can now distinguish them by errno.
        error = FileNotFoundError(native.errno, f"{label} file was not found.")
    except IsADirectoryError as native:
        error = IsADirectoryError(native.errno, f"{label} must be a regular file, not a directory.")
    except PermissionError as native:
        error = PermissionError(native.errno, f"{label} file cannot be accessed.")
    except OSError as native:
        error = OSError(native.errno, f"{label} file could not be inspected or opened.")
    except ValueError:
        error = ValueError(f"{label} requires a valid local path.")
    raise error


def _require_regular_file(mode: int, label: str) -> None:
    if stat.S_ISDIR(mode):
        raise IsADirectoryError(f"{label} must be a regular file, not a directory.")
    if not stat.S_ISREG(mode):
        raise ValueError(f"{label} must be a regular file.")


@contextmanager
def _prepare_album(
    media: Sequence[AlbumPhoto | AlbumVideo | AlbumDocument | AlbumAudio],
) -> Iterator[tuple[list[dict[str, Any]], dict[str, tuple[str, BinaryIO]]]]:
    if isinstance(media, (str, bytes)) or not isinstance(media, Sequence):
        raise TypeError("media must be a sequence of AlbumPhoto or AlbumVideo items.")
    if not media:
        raise ValueError("Add at least one photo or video to the album.")
    entries: list[dict[str, Any]] = []
    paths: dict[str, tuple[Path, str]] = {}

    def source(value: str | Path, field: str, label: str) -> str:
        if isinstance(value, Path):
            _wire_text(value.name, f"{label} filename")
            paths[field] = (value, label)
            return "attach://" + field
        if not isinstance(value, str):
            raise TypeError(f"{label} must be a file ID, URL or pathlib.Path.")
        if not value.strip() or value.lstrip().casefold().startswith("attach://"):
            raise ValueError(f"{label} must be a nonblank file ID or URL; use a pathlib.Path for uploads.")
        _wire_text(value, label)
        return value

    for index, item in enumerate(media):
        label = f"Album item {index + 1}"
        extended = _extended_album_kind(item)
        if extended is None and not isinstance(item, (AlbumPhoto, AlbumVideo)):
            raise TypeError(f"{label} must be AlbumPhoto or AlbumVideo.")
        entry: dict[str, Any] = {
            "type": extended if extended is not None else ("photo" if isinstance(item, AlbumPhoto) else "video"),
            "media": source(item.media, f"media_{index}", f"{label} media"),
        }
        if item.caption is not None:
            if not isinstance(item.caption, str):
                raise TypeError(f"{label} caption must be a string.")
            if len(item.caption) > 1024:
                raise ValueError(f"{label} caption cannot exceed 1024 characters.")
            _wire_text(item.caption, f"{label} caption")
            entry["caption"] = item.caption
        if extended is None and isinstance(item, AlbumVideo):
            for key in ("width", "height", "duration"):
                value = getattr(item, key)
                if value is not None:
                    if type(value) is not int:
                        raise TypeError(f"{label} {key} must be an integer.")
                    if value < 0:
                        raise ValueError(f"{label} {key} must be non-negative.")
                    entry[key] = value
            if item.thumbnail is not None:
                if not isinstance(item.thumbnail, Path) or not isinstance(item.media, Path):
                    raise ValueError(f"{label} thumbnail requires a local video and a local JPEG Path.")
                entry["thumbnail"] = source(item.thumbnail, f"thumb_{index}", f"{label} thumbnail")
        entries.append(entry)

    checked: dict[str, tuple[Path, str]] = {}
    for name, (path, label) in paths.items():
        anchored = _local_io(path.absolute, label)
        _require_regular_file(_local_io(anchored.stat, label).st_mode, label)
        checked[name] = (anchored, label)

    with ExitStack() as stack:
        files: dict[str, tuple[str, BinaryIO]] = {}
        for name, (path, label) in checked.items():
            stream = stack.enter_context(_local_io(lambda: _open_upload_stream(path), label))
            # Recheck what was actually opened, not just what the path named.
            _require_regular_file(_local_io(lambda: os.fstat(stream.fileno()), label).st_mode, label)
            files[name] = (path.name, stream)
        yield entries, files
