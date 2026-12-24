import json
import unittest
from dataclasses import FrozenInstanceError
from unittest.mock import patch

import httpx
import batoon as bt


class BotSetupReportTests(unittest.IsolatedAsyncioTestCase):
    async def test_reported_native_profile_and_exact_one_request(self):
        requests = []

        def respond(request):
            requests.append((request.url.path.rsplit("/", 1)[-1], json.loads(request.content)))
            return httpx.Response(200, json={"ok": True, "result": {
                "id": 710071, "is_bot": True, "first_name": "secret-profile",
                "can_join_groups": False, "has_topics_enabled": True,
            }})

        async with httpx.AsyncClient(transport=httpx.MockTransport(respond), trust_env=False) as http:
            bot = bt.Bot("synthetic-profile-test-token", http_client=http)
            profile = await bot.get_me_user()
            report = profile.check_bot_setup(
                expected_id=710071, can_join_groups=False, has_topics_enabled=False,
                allows_users_to_create_topics=True
            )
            self.assertEqual(report.matched, ("id", "is_bot", "can_join_groups"))
            self.assertEqual(report.mismatched, ("has_topics_enabled",))
            self.assertEqual(report.unknown, ("allows_users_to_create_topics",))
            self.assertFalse(report.ok)
            self.assertTrue(profile.check_bot_setup(expected_id=710071, can_join_groups=False).ok)
            self.assertNotIn("secret-profile", repr(report))
            self.assertNotIn("710071", repr(report))
        self.assertEqual(requests, [("getMe", {})])

    async def test_malformed_typed_values_never_inferred_from_raw(self):
        user = bt.User(
            True, is_bot=1, can_join_groups=None, has_topics_enabled="false",
            allows_users_to_create_topics=True,
            raw={"id": 71, "is_bot": True, "can_join_groups": True, "has_topics_enabled": False}
        )
        report = user.check_bot_setup(
            expected_id=71, can_join_groups=True, has_topics_enabled=False, allows_users_to_create_topics=True
        )
        self.assertEqual(report.unknown, ("id", "is_bot", "can_join_groups", "has_topics_enabled"))
        self.assertEqual(report.matched, ("allows_users_to_create_topics",))
        self.assertFalse(report.ok)
        self.assertEqual(bt.User(71, is_bot=False).check_bot_setup(expected_id=72).mismatched, ("id", "is_bot"))
        for bad in (None, 0, -1, "71", 71.0, False):
            self.assertEqual(bt.User(bad, is_bot=True).check_bot_setup(expected_id=71).unknown, ("id",))

    async def test_all_expected_values_preflight_neutral(self):
        class CustomInt(int):
            pass

        def unexpected(_):
            raise AssertionError("early typed field access")

        user = bt.User(71, is_bot=True)
        with patch.object(bt.User, "id", property(unexpected)):
            for bad in (True, CustomInt(71), "PRIVATE"):
                with self.assertRaises(TypeError) as caught:
                    user.check_bot_setup(expected_id=bad)
                self.assertNotIn("PRIVATE", str(caught.exception))
            for bad in (0, -1):
                with self.assertRaises(ValueError):
                    user.check_bot_setup(expected_id=bad)
            for options in ({"can_join_groups": 1}, {"has_topics_enabled": "PRIVATE"},
                            {"allows_users_to_create_topics": 0}):
                with self.assertRaises(TypeError) as caught:
                    user.check_bot_setup(expected_id=71, **options)
                self.assertNotIn("PRIVATE", str(caught.exception))

    async def test_report_detached_frozen_and_factory_only(self):
        user = bt.User(71, is_bot=True, raw={"id": 71, "is_bot": True})
        report = user.check_bot_setup(expected_id=71)
        user.raw["id"] = 72
        self.assertEqual(report.matched, ("id", "is_bot"))
        self.assertTrue(report.ok)
        with self.assertRaises(FrozenInstanceError):
            report.matched = ()
        with self.assertRaises(TypeError):
            bt.BotSetupReport()
        with self.assertRaises(TypeError):
            report.__init__()
        with self.assertRaises(TypeError):
            report.__setstate__([])
