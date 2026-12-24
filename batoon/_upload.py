"""Shared local-file opening for media uploads."""

import os
from pathlib import Path
from typing import BinaryIO


def _open_nonblocking(path: str, flags: int) -> int:
    return os.open(path, flags | getattr(os, "O_NONBLOCK", 0))


def _open_upload_stream(path: Path) -> BinaryIO:
    # On POSIX, a regular file can be replaced by a FIFO after path preflight.
    # Open without waiting for a writer; callers immediately fstat the handle.
    if hasattr(os, "O_NONBLOCK"):
        return open(path, "rb", opener=_open_nonblocking)
    return path.open("rb")
