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
        self.assertEqual(len(names), 15)
        self.assertEqual(len(set(names)), 15)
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

    def test_invalid_names_preflight_and_neutral(self):
        class StrChild(str):
            pass

        def unexpected(_):
            raise AssertionError("early permission access")

        item = member(can_delete_messages=True)
        with patch.object(bt.ChatMember, "can_delete_messages", property(unexpected)):
            for names in (
                (), ("can_delete_messages", "can_delete_messages"),
                ("can_delete_messages", "private-unknown"), ("status",), ("is_member",),
                (StrChild("can_delete_messages"),), (True,), ([],), ("can_delete_messages",)*16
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
