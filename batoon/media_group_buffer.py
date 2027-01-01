"""Opt-in local intake buffer for reported photo/video album identifiers."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, TypeVar, NoReturn

from .album import AlbumPhoto, AlbumVideo, _wire_text
from .client import Bot
from .file_download_batch import FileDownloadBatch
from .models import Chat, Message, PhotoSize, Video, _is_http_file_url


_TargetT = TypeVar("_TargetT", bound=tuple[Path | str, int])

def _identifier(value: object, *, limit: int) -> tuple[str, int]:
    if type(value) is not str:
        raise TypeError("An exact string identifier is required.")
    if not value or len(value) > limit or not value.strip():
        raise ValueError("Invalid or oversized album identifier.")
    size: int | None = None
    try:
        size = len(value.encode("utf-8"))
    except UnicodeError:
        pass
    if size is None or size > limit * 4:
        raise ValueError("Invalid or oversized album identifier.")
    return value, size


def _id(value: object) -> int:
    if type(value) is not int:
        raise TypeError("An exact integer identifier is required.")
    if not -(2**63) <= value < 2**63:
        raise ValueError("Album identifier exceeds the local integer range.")
    return value


def _time_ms(value: object) -> int:
    if type(value) is not int:
        raise TypeError("Album timing requires plain integer milliseconds.")
    if not 0 <= value < 2**63:
        raise ValueError("Album timing requires nonnegative signed 64-bit milliseconds.")
    return value


def _limit(value: object, maximum: int) -> int:
    if type(value) is not int:
        raise TypeError("Buffer limits must be exact integers.")
    if not 1 <= value <= maximum:
        raise ValueError("Buffer limit exceeds the local range.")
    return value


@dataclass(frozen=True, slots=True, init=False)
class MediaGroupItem:
    """Detached reported identifiers; no message, file bytes or bot retained.

    Ordinary copying returns the same immutable object. Pickling and direct
    restoration are unsupported; explicit identifier field reads are allowed.
    """

    chat_id: int = field(repr=False)
    media_group_id: str = field(repr=False)
    message_id: int = field(repr=False)
    kind: Literal["photo", "video"]
    file_id: str = field(repr=False)

    def __init__(self) -> None:
        raise TypeError("Album items are created by MediaGroupBuffer.")

    def __copy__(self) -> MediaGroupItem:
        return self

    def __deepcopy__(self, memo: object) -> MediaGroupItem:
        return self

    def __reduce_ex__(self, protocol: object) -> NoReturn:
        raise TypeError("Album items cannot be serialized.")

    def __setstate__(self, state: object) -> None:
        raise TypeError("Album items cannot be restored.")

    @classmethod
    def _create(
        cls, chat_id: int, group_id: str, message_id: int,
        kind: Literal["photo", "video"], file_id: str,
    ) -> MediaGroupItem:
        item = object.__new__(cls)
        object.__setattr__(item, "chat_id", chat_id)
        object.__setattr__(item, "media_group_id", group_id)
        object.__setattr__(item, "message_id", message_id)
        object.__setattr__(item, "kind", kind)
        object.__setattr__(item, "file_id", file_id)
        return item


@dataclass(frozen=True, slots=True, init=False)
class MediaGroupSummary:
    """A detached count snapshot of one currently retained local group.

    The reported chat/group coordinates are available explicitly, not shown
    in repr. Counts include only accepted and presently retained selections;
    they do not describe the complete provider album or its readiness.
    """

    chat_id: int = field(repr=False)
    media_group_id: str = field(repr=False)
    photo_count: int
    video_count: int

    def __init__(self) -> None:
        raise TypeError("Album group summaries are created by MediaGroupBuffer.")

    @property
    def item_count(self) -> int:
        """Number of retained selections, not reported album size."""
        return self.photo_count + self.video_count

    def __copy__(self) -> MediaGroupSummary:
        return self

    def __deepcopy__(self, memo: object) -> MediaGroupSummary:
        return self

    def __reduce_ex__(self, protocol: object) -> NoReturn:
        raise TypeError("Album group summaries cannot be serialized.")

    def __setstate__(self, state: object) -> None:
        raise TypeError("Album group summaries cannot be restored.")

    @classmethod
    def _create(
        cls, chat_id: int, group_id: str, photo_count: int, video_count: int,
    ) -> MediaGroupSummary:
        summary = object.__new__(cls)
        object.__setattr__(summary, "chat_id", chat_id)
        object.__setattr__(summary, "media_group_id", group_id)
        object.__setattr__(summary, "photo_count", photo_count)
        object.__setattr__(summary, "video_count", video_count)
        return summary


class MediaGroupBuffer:
    """Collect explicitly selected reported photo/video IDs in local arrival order.

    Use one buffer per trusted bot/account scope, from one synchronous caller
    context. Optional caller-supplied timestamps enable a local quiet-group
    preview; no internal clock, timer or album completion policy is provided.
    IDs are untrusted metadata, not proof of identity, permission,
    file availability or album completeness. No network or file I/O occurs.

    Group/file strings are capped at 128/1024 code points respectively (512/4096
    UTF-8 bytes), photo inventory at 128 reported variants. The aggregate UTF-8
    budget charges both identifiers per retained item; it is not a process
    memory or inbound payload/work limit. No raw messages or bot references
    are retained. The caller chooses when to take or discard a group.
    """

    __slots__ = ("_groups", "_max_groups", "_max_items_per_group", "_max_utf8_bytes",
                 "_bytes", "_timed_groups", "_last_timed")

    def __init__(
        self, *, max_groups: int = 128, max_items_per_group: int = 16,
        max_utf8_bytes: int = 8 * 1024 * 1024,
    ) -> None:
        if hasattr(self, "_groups"):
            raise TypeError("The buffer is already initialized.")
        groups = _limit(max_groups, 1024)
        items = _limit(max_items_per_group, 128)
        byte_limit = _limit(max_utf8_bytes, 64 * 1024 * 1024)
        if groups * items > 16384:
            raise ValueError("Combined buffer item limit is too large.")
        self._max_groups = groups
        self._max_items_per_group = items
        self._max_utf8_bytes = byte_limit
        self._groups: dict[tuple[int, str], dict[int, tuple[MediaGroupItem, int]]] = {}
        self._bytes = 0
        self._timed_groups: dict[tuple[int, str], int] = {}
        self._last_timed: int | None = None

    def __copy__(self) -> MediaGroupBuffer:
        raise TypeError("Album buffers cannot be copied.")

    def __deepcopy__(self, memo: object) -> MediaGroupBuffer:
        raise TypeError("Album buffers cannot be copied.")

    def __getstate__(self) -> object:
        raise TypeError("Album buffers cannot be serialized.")

    def __reduce__(self) -> NoReturn:
        raise TypeError("Album buffers cannot be serialized.")

    def __setstate__(self, state: object) -> None:
        raise TypeError("Album buffers cannot be restored.")

    def __reduce_ex__(self, protocol: object) -> NoReturn:
        raise TypeError("Album buffers cannot be serialized.")

    def collect(
        self, message: Message, *, attachment: PhotoSize | Video,
        received_at_ms: int | None = None,
    ) -> Literal["added", "duplicate"]:
        """Retain a selected file ID also reported by this message's typed inventory.

        Select a photo using message.choose_photo() or a video using
        message.video. A valid duplicate within the current group keeps the
        first selection; malformed inputs are rejected even on duplicates.
        BufferError indicates capacity, without eviction or partial insertion.

        Optionally provide nonnegative integer milliseconds from your own
        consistent monotonic clock. Timed input cannot precede the last
        accepted timed addition to this buffer. Only a successful addition
        changes the group's last-arrival timestamp; duplicates and rejections
        leave timing untouched. An untimed addition makes that group's
        last-arrival time unknown until another timed addition.
        """
        timestamp = None if received_at_ms is None else _time_ms(received_at_ms)
        if timestamp is not None and self._last_timed is not None and timestamp < self._last_timed:
            raise ValueError("Album timing cannot precede the last accepted timed addition.")
        if type(message) is not Message or type(message.raw) is not dict:
            raise TypeError("A native message with ordinary raw metadata is required.")
        if type(message.chat) is not Chat:
            raise TypeError("A native destination chat is required.")
        Message._require_ordinary_context(message)
        chat_id = _id(message.chat_id)
        message_id = _id(message.message_id)
        # Native messages can be constructed manually or their raw dict changed.
        # Do not silently attach a contradictory reported identity to a receipt.
        if "message_id" in message.raw and _id(message.raw["message_id"]) != message_id:
            raise ValueError("Contradictory reported message identifier.")
        if "chat" in message.raw:
            reported_chat = message.raw["chat"]
            if type(reported_chat) is not dict:
                raise TypeError("Invalid reported destination chat.")
            if "id" in reported_chat and _id(reported_chat["id"]) != chat_id:
                raise ValueError("Contradictory reported destination identifier.")
        group_id, group_bytes = _identifier(message.raw.get("media_group_id"), limit=128)
        if type(attachment) not in (PhotoSize, Video):
            raise TypeError("Select a native photo or video attachment.")
        file_id, file_bytes = _identifier(attachment.file_id, limit=1024)
        if file_id.lstrip().casefold().startswith("attach://") or _is_http_file_url(file_id):
            raise ValueError("An opaque reported file ID is required.")
        kind: Literal["photo", "video"]
        if type(attachment) is PhotoSize:
            kind = "photo"
            photos = message.raw.get("photo")
            if type(photos) not in (list, tuple) or not isinstance(photos, (list, tuple)) or len(photos) > 128:
                raise ValueError("Invalid or oversized photo inventory.")
            belongs = any(type(item.file_id) is str and item.file_id == file_id for item in message.photo)
        else:
            kind = "video"
            video = message.video
            belongs = video is not None and type(video.file_id) is str and video.file_id == file_id
        if not belongs:
            raise ValueError("The selected file ID is not in the reported attachment inventory.")
        key = (chat_id, group_id)
        existing = self._groups.get(key)
        if existing is not None and message_id in existing:
            return "duplicate"
        charge = group_bytes + file_bytes
        if ((existing is None and len(self._groups) >= self._max_groups)
                or (existing is not None and len(existing) >= self._max_items_per_group)
                or self._bytes + charge > self._max_utf8_bytes):
            raise BufferError("Album buffer capacity reached.")
        item = MediaGroupItem._create(chat_id, group_id, message_id, kind, file_id)
        if existing is None:
            self._groups[key] = {message_id: (item, charge)}
        else:
            existing[message_id] = (item, charge)
        self._bytes += charge
        if timestamp is None:
            self._timed_groups.pop(key, None)
        else:
            self._timed_groups[key] = timestamp
            self._last_timed = timestamp
        return "added"

    def pending_groups(self) -> tuple[MediaGroupSummary, ...]:
        """Summarize currently retained groups in first-accepted group order.

        Taking some items leaves group order unchanged. Once a group is
        emptied, a later collection of its coordinates starts a new local
        group at the end. This snapshot retains no individual message/file
        identifiers and performs no mutation, I/O or timing/completion check.
        Use the same single synchronous caller context as collection.
        """
        result: list[MediaGroupSummary] = []
        for (chat_id, group_id), entries in self._groups.items():
            photos = sum(item.kind == "photo" for item, _ in entries.values())
            result.append(MediaGroupSummary._create(chat_id, group_id, photos, len(entries) - photos))
        return tuple(result)

    def quiet_groups(
        self, *, now_ms: int, quiet_ms: int, minimum_items: int = 2,
    ) -> tuple[MediaGroupSummary, ...]:
        """Preview timestamped groups with no accepted addition within a local interval.

        Supply now_ms from the same caller-owned monotonic clock as collection,
        not the reported message date. Both times are nonnegative integer
        milliseconds; now_ms cannot precede the last accepted timed addition.
        A group qualifies when now_ms minus its last accepted timed arrival is
        at least quiet_ms and its retained item count is at least minimum_items
        (1–128). Zero quiet_ms is an immediate local preview. Untimed/unknown
        groups are excluded. Preserve first-accepted group order.

        Partial takes do not change last arrival; removing the entire group
        removes its timing. This method reads only local retained metadata:
        no clock, timer, network, mutation or proof that a provider album is
        complete. Later arrivals remain possible and caller chooses all actions.
        """
        now = _time_ms(now_ms)
        quiet = _time_ms(quiet_ms)
        minimum = _limit(minimum_items, 128)
        if self._last_timed is not None and now < self._last_timed:
            raise ValueError("Album timing cannot precede the last accepted timed addition.")
        result: list[MediaGroupSummary] = []
        for (chat_id, group_id), entries in self._groups.items():
            arrival = self._timed_groups.get((chat_id, group_id))
            if arrival is None or now - arrival < quiet or len(entries) < minimum:
                continue
            photos = sum(item.kind == "photo" for item, _ in entries.values())
            result.append(MediaGroupSummary._create(chat_id, group_id, photos, len(entries) - photos))
        return tuple(result)

    def peek(self, *, chat_id: int, media_group_id: str) -> tuple[MediaGroupItem, ...]:
        """Return this group's retained items in acceptance order, without removal."""
        key = (_id(chat_id), _identifier(media_group_id, limit=128)[0])
        entries = self._groups.get(key)
        return () if entries is None else tuple(item for item, _ in entries.values())

    def prepare_album(
        self, *message_ids: int, chat_id: int, media_group_id: str,
        captions: dict[int, str] | None = None,
    ) -> tuple[AlbumPhoto | AlbumVideo, ...]:
        """Prepare explicitly selected album items in the caller's order.

        Select 2–10 distinct retained messages from one exact group. Only
        explicitly supplied captions are included. Nothing is sent, fetched,
        removed or read from disk, and no provider availability is inferred.
        """
        if not 2 <= len(message_ids) <= 10:
            raise ValueError("An album requires between 2 and 10 selected messages.")
        claimed = tuple(_id(mid) for mid in message_ids)
        selected = set(claimed)
        if len(selected) != len(claimed):
            raise ValueError("Album message selections must be distinct.")
        key = (_id(chat_id), _identifier(media_group_id, limit=128)[0])
        entries = self._groups.get(key)
        if entries is None or not selected <= entries.keys():
            raise ValueError("The album needs selected messages from the retained group.")
        supplied: dict[int, str] = {}
        if captions is not None:
            if type(captions) is not dict:
                raise TypeError("Album captions must be a plain dictionary.")
            if len(captions) > len(selected):
                raise ValueError("Album captions can only refer to selected messages.")
            for raw_mid, text in captions.items():
                mid = _id(raw_mid)
                if mid not in selected:
                    raise ValueError("Album captions can only refer to selected messages.")
                if type(text) is not str:
                    raise TypeError("Album captions must be plain strings.")
                if len(text) > 1024:
                    raise ValueError("Album captions cannot exceed 1024 characters.")
                _wire_text(text, "Album caption")
                supplied[mid] = text
        album: list[AlbumPhoto | AlbumVideo] = []
        for mid in claimed:
            item, _ = entries[mid]
            kind = AlbumPhoto if item.kind == "photo" else AlbumVideo
            album.append(kind(item.file_id, caption=supplied.get(mid)))
        return tuple(album)

    def prepare_download_batch(
        self, bot: Bot, *, chat_id: int, media_group_id: str,
        targets: dict[int, _TargetT], max_total_size: int,
    ) -> FileDownloadBatch:
        """Prepare one explicit download plan for every item presently retained.

        Targets map exactly the reported message IDs to caller-selected paths
        and reserved maximum sizes. The plan follows local acceptance order;
        it does not take/clear the group, check album completion, stat targets
        or start downloads. The native batch anchors paths now and checks
        destinations when explicitly saved. No authorization or availability
        is inferred; use the caller's trusted bot/account scope.
        """
        key = (_id(chat_id), _identifier(media_group_id, limit=128)[0])
        entries = self._groups.get(key)
        if entries is None or not 1 <= len(entries) <= 32:
            raise ValueError("Download batch requires 1 to 32 retained album items.")
        if type(targets) is not dict:
            raise TypeError("Album download targets must be a plain dictionary.")
        if len(targets) != len(entries):
            raise ValueError("Album download targets must match every retained message ID.")
        checked: dict[int, tuple[Path | str, int]] = {}
        for raw_id, target in targets.items():
            message_id = _id(raw_id)
            if message_id not in entries or len(checked) >= 32:
                raise ValueError("Album download targets must match every retained message ID.")
            if type(target) is not tuple or len(target) != 2:
                raise TypeError("Album download targets must be plain (destination, max_size) tuples.")
            checked[message_id] = target
        if len(checked) != len(entries):
            raise ValueError("Album download targets must match every retained message ID.")
        plan: list[tuple[str, Path | str, int]] = []
        for item, _ in entries.values():
            destination, limit = checked[item.message_id]
            plan.append((item.file_id, destination, limit))
        return FileDownloadBatch(bot, plan, max_total_size=max_total_size)

    def prepare_selected_download_batch(
        self, bot: Bot, *, chat_id: int, media_group_id: str,
        targets: dict[int, _TargetT], max_total_size: int,
    ) -> FileDownloadBatch:
        """Plan downloads for 1–32 retained items, in local acceptance order.

        The buffer stays unchanged; only an explicit batch save performs I/O.
        The caller supplies the trusted Bot, paths and byte limits.
        """
        key = (_id(chat_id), _identifier(media_group_id, limit=128)[0])
        if type(targets) is not dict:
            raise TypeError("Album download targets must be a plain dictionary.")
        count = len(targets)
        if not 1 <= count <= 32:
            raise ValueError("Select between 1 and 32 retained album items to download.")
        entries = self._groups.get(key)
        if entries is None:
            raise ValueError("Selected download targets must be currently retained in the group.")
        checked: dict[int, tuple[Path | str, int]] = {}
        for raw_id, target in targets.items():
            message_id = _id(raw_id)
            if message_id not in entries or len(checked) >= count:
                raise ValueError("Selected download targets must be currently retained in the group.")
            if type(target) is not tuple or len(target) != 2:
                raise TypeError("Album download targets must be plain (destination, max_size) tuples.")
            checked[message_id] = target
        if len(checked) != count:
            raise ValueError("Selected download targets must be currently retained in the group.")
        plan: list[tuple[str, Path | str, int]] = []
        for item, _ in entries.values():
            if item.message_id in checked:
                destination, limit = checked[item.message_id]
                plan.append((item.file_id, destination, limit))
        return FileDownloadBatch(bot, plan, max_total_size=max_total_size)

    def take_items(self, *message_ids: int, chat_id: int, media_group_id: str) -> tuple[MediaGroupItem, ...]:
        """Remove an explicitly selected subset, in local acceptance order."""
        key = (_id(chat_id), _identifier(media_group_id, limit=128)[0])
        if not 1 <= len(message_ids) <= 128:
            raise ValueError("Select between 1 and 128 album message IDs.")
        selected: set[int] = set()
        for raw_id in message_ids:
            message_id = _id(raw_id)
            if message_id in selected:
                raise ValueError("Selected album message IDs must be distinct.")
            selected.add(message_id)
        entries = self._groups.get(key)
        if entries is None or not selected.issubset(entries):
            raise ValueError("Selected album message IDs must all be currently retained.")
        removed: list[MediaGroupItem] = []
        remaining: dict[int, tuple[MediaGroupItem, int]] = {}
        charge = 0
        for message_id, (item, size) in entries.items():
            if message_id in selected:
                removed.append(item)
                charge += size
            else:
                remaining[message_id] = (item, size)
        result = tuple(removed)
        if remaining:
            self._groups[key] = remaining
        else:
            del self._groups[key]
            self._timed_groups.pop(key, None)
        self._bytes -= charge
        return result

    def take(self, *, chat_id: int, media_group_id: str) -> tuple[MediaGroupItem, ...]:
        """Remove and return this group in local acceptance order, or ()."""
        key = (_id(chat_id), _identifier(media_group_id, limit=128)[0])
        entries = self._groups.get(key)
        if entries is None:
            return ()
        result = tuple(item for item, _ in entries.values())
        charge = sum(size for _, size in entries.values())
        del self._groups[key]
        self._timed_groups.pop(key, None)
        self._bytes -= charge
        return result

    def clear(self, *, chat_id: int, media_group_id: str) -> int:
        """Discard this group, returning the removed count (zero if absent)."""
        key = (_id(chat_id), _identifier(media_group_id, limit=128)[0])
        entries = self._groups.get(key)
        if entries is None:
            return 0
        charge = sum(size for _, size in entries.values())
        del self._groups[key]
        self._timed_groups.pop(key, None)
        self._bytes -= charge
        return len(entries)
