"""Detached read-only metadata for Telegram's reported default chat permissions."""
from __future__ import annotations

from dataclasses import dataclass, fields
from typing import Self


@dataclass(frozen=True, slots=True, kw_only=True)
class TelegramChatDefaultPermissions:
    """Explicitly reported group defaults, not an individual authorization check.

    A missing or malformed flag is unknown (None), even where Telegram may
    apply a default from another flag. The snapshot never infers such values
    and does not retain a raw chat or perform a request.
    """

    can_send_messages: bool | None = None
    can_send_audios: bool | None = None
    can_send_documents: bool | None = None
    can_send_photos: bool | None = None
    can_send_videos: bool | None = None
    can_send_video_notes: bool | None = None
    can_send_voice_notes: bool | None = None
    can_send_polls: bool | None = None
    can_send_other_messages: bool | None = None
    can_add_web_page_previews: bool | None = None
    can_react_to_messages: bool | None = None
    can_edit_tag: bool | None = None
    can_change_info: bool | None = None
    can_invite_users: bool | None = None
    can_pin_messages: bool | None = None
    can_manage_topics: bool | None = None

    @classmethod
    def _from_optional_dict(cls, value: object) -> Self | None:
        if type(value) is not dict:
            return None
        names = {item.name for item in fields(cls)}
        try:
            # Preserve only explicit, known wire booleans. Ignore unknown
            # fields and do not infer omitted rights or retain raw data.
            reported = {
                key: flag
                for key, flag in dict.items(value)
                if type(key) is str and key in names and type(flag) is bool
            }
        except RuntimeError:
            return None
        return cls(**reported)
