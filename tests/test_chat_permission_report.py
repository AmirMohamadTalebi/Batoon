import unittest
from dataclasses import FrozenInstanceError, replace
from typing import get_args
from unittest.mock import patch

import batoon as bt


def member(**flags):
    return bt.ChatMember.from_dict({
        "status": "administrator", "user": {"id": 71, "first_name": "secret-member"}, **flags
    })


class ChatPermissionReportTests(unittest.TestCase):
    def test_explicit_flags_and_partition_order(self):
        item = member(
            can_pin_messages=True, can_delete_messages=False, can_send_messages=True,
            can_manage_video_chats=1, can_post_messages=False, can_send_photos="yes"
        )
        report = item.check_permissions(
            "can_manage_video_chats", "can_send_messages", "can_post_messages",
            "can_send_photos", "can_pin_messages", "can_delete_messages"
        )
        self.assertEqual(report.granted, ("can_send_messages", "can_pin_messages"))
        self.assertEqual(report.denied, ("can_post_messages", "can_delete_messages"))
        self.assertEqual(report.unknown, ("can_manage_video_chats", "can_send_photos"))
        self.assertFalse(report.all_granted)
        self.assertTrue(item.check_permissions("can_send_messages", "can_pin_messages").all_granted)
        self.assertNotIn("secret-member", repr(report))

    def test_all_known_fields_and_no_role_or_raw_inference(self):
        names = get_args(bt.ChatPermissionName)
        self.assertEqual(len(names), 22)
        self.assertEqual(len(set(names)), 22)
        all_true = member(**dict.fromkeys(names, True)).check_permissions(*names)
        self.assertEqual(all_true.granted, names)
        self.assertTrue(all_true.all_granted)
        for status in ("creator", "administrator", "member", "restricted", "left"):
            item = member(status=status, is_member=True)
            item.raw["can_delete_messages"] = True
            report = item.check_permissions("can_delete_messages")
            self.assertEqual(report.unknown, ("can_delete_messages",))
            self.assertFalse(report.all_granted)
        self.assertEqual(
            replace(member(), can_delete_messages=1).check_permissions("can_delete_messages").unknown,
            ("can_delete_messages",)
        )

    def test_extra_reported_permissions_are_explicit_and_anonymity_not_a_permission(self):
        names = get_args(bt.ChatPermissionName)
        self.assertEqual(names[:15], (
            "can_pin_messages", "can_delete_messages", "can_manage_video_chats",
            "can_restrict_members", "can_promote_members", "can_change_info",
            "can_invite_users", "can_post_stories", "can_post_messages", "can_edit_messages",
            "can_send_messages", "can_send_audios", "can_send_documents", "can_send_photos",
            "can_send_videos",
        ))
        extra = names[15:]
        self.assertEqual(extra, (
            "can_manage_chat", "can_edit_stories", "can_delete_stories", "can_manage_topics",
            "can_manage_direct_messages", "can_manage_tags", "can_send_welcome_messages",
        ))
        for name in extra:
            for value in (True, False, None, 1, 0, "true", [], {}):
                item = member(**{name: value}, is_anonymous=True)
                report = item.check_permissions(name)
                self.assertEqual(report.granted, (name,) if value is True else ())
                self.assertEqual(report.denied, (name,) if value is False else ())
                self.assertEqual(report.unknown, () if type(value) is bool else (name,))
                self.assertIs(item.is_anonymous, True)
        for value in (True, False, None, 1, "yes"):
            item = member(is_anonymous=value, can_delete_messages=True)
            self.assertIs(item.is_anonymous, value if type(value) is bool else None)
            self.assertEqual(item.check_permissions(*extra).unknown, extra)
        self.assertIsNone(member(status="creator").is_anonymous)
        # Old positional raw parameter is still in the same position.
        raw = {"synthetic": True}
        direct = bt.ChatMember("member", bt.User(id=71), *([None] * 16), raw)
        self.assertIs(direct.raw, raw)
        self.assertEqual(direct.check_permissions(*extra).unknown, extra)

    def test_invalid_names_preflight_and_neutral(self):
        class StrChild(str):
            pass

        def unexpected(_):
            raise AssertionError("early permission access")

        item = member(can_delete_messages=True)
        with patch.object(bt.ChatMember, "can_delete_messages", property(unexpected)):
            for names in (
                (), ("can_delete_messages", "can_delete_messages"),
                ("can_delete_messages", "private-unknown"), ("status",), ("is_member",), ("is_anonymous",),
                (StrChild("can_delete_messages"),), (True,), ([],), ("can_delete_messages",)*23
            ):
                with self.assertRaises(ValueError) as ctx:
                    item.check_permissions(*names)
                self.assertNotIn("private-unknown", str(ctx.exception))

    def test_report_detached_frozen_and_factory_only(self):
        report = member(can_delete_messages=True).check_permissions("can_delete_messages")
        with self.assertRaises(FrozenInstanceError):
            report.granted = ()
        with self.assertRaises(TypeError):
            bt.ChatPermissionReport()
        with self.assertRaises(TypeError):
            report.__init__()
        with self.assertRaises(TypeError):
            report.__setstate__([(), (), ()])
        self.assertTrue(report.all_granted)
