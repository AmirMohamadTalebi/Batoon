"""Typed items accepted by Bale's sendMediaGroup (photos and videos only)."""
from collections.abc import Iterator, Sequence
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, BinaryIO


@dataclass(frozen=True, slots=True)
class AlbumPhoto:
    media: str | Path
    caption: str | None = None


@dataclass(frozen=True, slots=True)
class AlbumVideo:
    media: str | Path
    caption: str | None = None
    width: int | None = None
    height: int | None = None
    duration: int | None = None
    thumbnail: Path | None = None


@contextmanager
def _prepare_album(
    media: Sequence[AlbumPhoto | AlbumVideo],
) -> Iterator[tuple[list[dict[str, Any]], dict[str, tuple[str, BinaryIO]]]]:
    if isinstance(media, (str, bytes)) or not isinstance(media, Sequence):
        raise TypeError("media must be a sequence of AlbumPhoto or AlbumVideo items.")
    if not media:
        raise ValueError("Add at least one photo or video to the album.")
    entries: list[dict[str, Any]] = []
    paths: dict[str, Path] = {}

    def source(value: str | Path, field: str) -> str:
        if isinstance(value, Path):
            paths[field] = value
            return "attach://" + field
        if not isinstance(value, str):
            raise TypeError("Use a file_id, URL or pathlib.Path for album media.")
        if not value.strip() or value.startswith("attach://"):
            raise ValueError("Use a non-empty file_id or URL; for uploads pass a pathlib.Path.")
        return value

    for index, item in enumerate(media):
        if not isinstance(item, (AlbumPhoto, AlbumVideo)):
            raise TypeError("Bale albums accept only AlbumPhoto and AlbumVideo.")
        entry: dict[str, Any] = {
            "type": "photo" if isinstance(item, AlbumPhoto) else "video",
            "media": source(item.media, f"media_{index}"),
        }
        if item.caption is not None:
            if not isinstance(item.caption, str):
                raise TypeError("caption must be a string.")
            if len(item.caption) > 1024:
                raise ValueError("Album captions cannot exceed 1024 characters.")
            entry["caption"] = item.caption
        if isinstance(item, AlbumVideo):
            for key in ("width", "height", "duration"):
                value = getattr(item, key)
                if value is not None:
                    if type(value) is not int:
                        raise TypeError(f"{key} must be an integer.")
                    entry[key] = value
            if item.thumbnail is not None:
                if not isinstance(item.thumbnail, Path) or not isinstance(item.media, Path):
                    raise ValueError("A video thumbnail requires a local video and a local JPEG Path.")
                entry["thumbnail"] = source(item.thumbnail, f"thumb_{index}")
        entries.append(entry)

    with ExitStack() as stack:
        files: dict[str, tuple[str, BinaryIO]] = {
            name: (path.name, stack.enter_context(path.open("rb")))
            for name, path in paths.items()
        }
        yield entries, files
