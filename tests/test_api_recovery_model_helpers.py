"""Local-only utilities for reported contact, location and membership fields."""

from dataclasses import replace
import math
import random
import unittest

import batoon as bt
from test_offline_network import block_external_network


class ContactNumberNormalization(unittest.TestCase):
    def test_decimal_spelling_without_country_inference_and_lexical_rejections(self):
        valid = {" ۰۰۰-۱۲۳ ": "000123", "+۰۱ ٢३": "+0123", "00 012": "00012", "𝟎𝟏": "01",
                 "9" * 32: "9" * 32, " " * 127 + "1": "1"}
        invalid = (
            "", " ", "++1", "+ 1", "+", "1--2", "1  2", "1 -2", "-1", "1-", "1\t2",
            "1\u200f2", "1\xa02", "(01)", "01 x 02", "１／２", "＋１", "1²", "①",
            "1\ud8002", "1" * 33, " " * 128 + "9", 123, None,
        )
        for raw, expected in [*valid.items(), *((value, None) for value in invalid)]:
            with self.subTest(raw=raw):
                contact = bt.Contact(raw, "Test", user_id=42)
                self.assertEqual(contact.normalized_phone_number, expected)
                self.assertIs(contact.phone_number, raw)


class ApproximateLocationDistance(unittest.TestCase):
    def test_known_arcs_poles_antimeridian_and_validation(self):
        earth_half = math.pi * 6_371_000
        self.assertAlmostEqual(bt.Location(0, 0).distance_meters_to(0, 180), earth_half, places=7)
        self.assertAlmostEqual(bt.Location(0, 0).distance_meters_to(90, 0), earth_half / 2, places=7)
        self.assertEqual(bt.Location(90, -178).distance_meters_to(90, 170), 0)
        self.assertEqual(bt.Location(34, -180).distance_meters_to(34, 180), 0)
        self.assertAlmostEqual(bt.Location(0, 179.99).distance_meters_to(0, -179.99), 2223.89853289, places=6)
        base = bt.Location(35, 52)
        for lat, long, exception in (
            (True, 42, TypeError), (0, False, TypeError), ("35", 42, TypeError),
            (91, 42, ValueError), (-91, 42, ValueError), (0, 181, ValueError),
            (math.nan, 42, ValueError), (42, math.inf, ValueError), (10**1000, 42, ValueError),
        ):
            with self.assertRaises(exception):
                base.distance_meters_to(lat, long)
            with self.assertRaises(exception):
                bt.Location(lat, long).distance_meters_to(35, 42)
        decorated = replace(base, horizontal_accuracy=2.0, live_period=5, heading=10)
        self.assertEqual(base.distance_meters_to(25, 45), decorated.distance_meters_to(25, 45))

    def test_seeded_pairs_match_vector_reference_and_are_symmetric(self):
        rng = random.Random(283)
        for _ in range(750):
            a, b, c, d = rng.uniform(-90, 90), rng.uniform(-180, 180), rng.uniform(-90, 90), rng.uniform(-180, 180)
            ar, br, cr, dr = map(math.radians, (a, b, c, d))
            u = (math.cos(ar) * math.cos(br), math.cos(ar) * math.sin(br), math.sin(ar))
            v = (math.cos(cr) * math.cos(dr), math.cos(cr) * math.sin(dr), math.sin(cr))
            dot = sum(x * y for x, y in zip(u, v, strict=True))
            cross = math.hypot(u[1]*v[2]-u[2]*v[1], u[2]*v[0]-u[0]*v[2], u[0]*v[1]-u[1]*v[0])
            expected = 6_371_000 * math.atan2(cross, dot)
            distance = bt.Location(a, b).distance_meters_to(c, d)
            self.assertAlmostEqual(distance, expected, delta=1e-7)
            self.assertAlmostEqual(distance, bt.Location(c, d).distance_meters_to(a, b), delta=1e-7)


class ReportedMembershipTransition(unittest.TestCase):
    def setUp(self):
        self.enterContext(block_external_network())

    def test_telegram_genuine_read_path_no_authorization_or_identity_inference(self):
        # Bot's native platform metadata determines whether this update lane exists.
        import asyncio
        import httpx
        async def test_loop():
            def unexpected(request):
                self.fail("Reading a transition must not send a request")
            async with httpx.AsyncClient(transport=httpx.MockTransport(unexpected), trust_env=False) as http:
                for platform in ("bale", "telegram"):
                    bot = bt.Bot("SYNTHETIC_MEMBER_TOKEN", platform=platform, http_client=http)
                    raw = {
                        "update_id": 15, "chat_member": {
                            "chat": {"id": -1, "type": "group"}, "date": 1,
                            "from": {"id": 9, "first_name": "Test", "is_bot": False},
                            "old_chat_member": {"status": "left", "user": {"id": 7}},
                            "new_chat_member": {"status": "restricted", "is_member": True, "user": {"id": 7}},
                        },
                    }
                    change = bt.Update.from_dict(bot, raw).telegram_chat_member_change()
                    if platform == "bale":
                        self.assertIsNone(change)
                        continue
                    raw["chat_member"]["new_chat_member"]["is_member"] = False
                    self.assertEqual(change.membership_transition, "joined")
                    self.assertEqual(bt.Update.from_dict(bot, raw).telegram_chat_member_change().membership_transition, "unchanged")
                    change = replace(change, new_is_member=1)
                    self.assertIsNone(change.membership_transition)
        asyncio.run(test_loop())

    def test_all_status_pairs_ambiguous_restricted_or_contradictory_are_unknown(self):
        user = bt.User(id=2, first_name="Test", is_bot=False)
        member = {"creator": True, "administrator": True, "member": True, "left": False, "kicked": False}
        snapshots = [*((status, None, known) for status, known in member.items()),
                     ("restricted", False, False), ("restricted", True, True),
                     ("restricted", None, None), ("member", False, None), ("left", True, None),
                     ("restricted", "yes", None), ("unfamiliar", None, None)]
        for old, old_flag, previous in snapshots:
            for new, new_flag, current in snapshots:
                change = bt.ChatMemberChange(-1, user, 3, old, new, 4, old_is_member=old_flag, new_is_member=new_flag)
                expected = None if previous is None or current is None else (
                    "unchanged" if previous == current else "joined" if current else "left"
                )
                self.assertEqual(change.membership_transition, expected)
