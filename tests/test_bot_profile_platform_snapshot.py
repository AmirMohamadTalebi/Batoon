"""Existing local profile preview honors opt-in Telegram setter constraints."""
import copy
from dataclasses import FrozenInstanceError
import json
import pickle
import unittest

import httpx
import batoon as bt


class BotProfilePlatformSnapshotTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []

        def respond(request):
            self.calls.append((request.url.path.rsplit("/", 1)[-1], json.loads(request.content)))
            return httpx.Response(200, json={"ok": True, "result": True})

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(respond), trust_env=False)
        self.addAsyncCleanup(self.http.aclose)
        self.telegram = bt.Bot("1:synthetic", platform="telegram", http_client=self.http)
        self.bale = bt.Bot("synthetic", http_client=self.http)

    def test_explicit_telegram_current_empty_and_short_limit(self):
        profile = bt.BotProfileSnapshot(
            name="", description="", short_description="😀"*120, platform="telegram",
        )
        self.assertEqual(profile.platform, "telegram")
        self.assertEqual(profile.name, "")
        self.assertEqual(profile.diff(name="نام"), ("name",))
        self.assertEqual(profile.diff(name=""), ())
        self.assertEqual(profile.diff(short_description=""), ("short_description",))
        with self.assertRaises(ValueError):
            profile.diff(short_description="😀"*121)
        with self.assertRaises(ValueError):
            bt.BotProfileSnapshot(name="", description="", short_description="")
        with self.assertRaises(ValueError):
            bt.BotProfileSnapshot(name="نام", description="", short_description="😀"*121, platform="telegram")
        self.assertEqual(self.calls, [])

    async def test_native_setter_boundary_parity_for_both_platforms(self):
        for bot in (self.bale, self.telegram):
            telegram = bot is self.telegram
            platform = "telegram" if telegram else "bale"
            profile = bt.BotProfileSnapshot(
                name="نام", description="توضیح", short_description="سلام", platform=platform,
            )
            for field, value, bale_ok, telegram_ok in (
                ("name", "", False, True),
                ("name", " ", False, False),
                ("name", "😀"*64, True, True),
                ("name", "😀"*65, False, False),
                ("description", "", True, True),
                ("description", "ی"*512, True, True),
                ("description", "ی"*513, False, False),
                ("short_description", "", True, True),
                ("short_description", "😀"*120, True, True),
                ("short_description", "😀"*121, True, False),
                ("short_description", "😀"*255, True, False),
                ("short_description", "😀"*256, False, False),
                ("description", "PRIVATE\ud800", False, False),
            ):
                count = len(self.calls)
                setter = getattr(bot, f"set_my_{field}")
                options = {"language_code": "fa"} if telegram else {}
                ok = telegram_ok if telegram else bale_ok
                kwargs = {field: value}
                with self.subTest(platform=platform, field=field, accepted=ok):
                    if ok:
                        self.assertEqual(profile.diff(**kwargs), (field,))
                        self.assertEqual(len(self.calls), count)
                        self.assertTrue(await setter(value, **options))
                        self.assertEqual(self.calls[-1][1], {field: value, **options})
                        self.assertEqual(len(self.calls), count+1)
                    else:
                        with self.assertRaises(ValueError) as diff:
                            profile.diff(**kwargs)
                        with self.assertRaises(ValueError) as publish:
                            await setter(value, **options)
                        self.assertEqual(str(diff.exception), str(publish.exception))
                        self.assertNotIn("PRIVATE", str(diff.exception))
                        self.assertEqual(len(self.calls), count)

    def test_default_bale_repr_equality_and_immutable_platform(self):
        common = dict(name="PRIVATE", description="", short_description="")
        default = bt.BotProfileSnapshot(**common)
        bale = bt.BotProfileSnapshot(**common, platform="bale")
        telegram = bt.BotProfileSnapshot(**common, platform="telegram")
        self.assertEqual(default, bale)
        self.assertEqual(hash(default), hash(bale))
        self.assertNotEqual(bale, telegram)
        self.assertEqual(repr(default), "BotProfileSnapshot()")
        self.assertEqual(repr(telegram), "BotProfileSnapshot()")
        self.assertIs(copy.copy(telegram), telegram)
        self.assertIs(copy.deepcopy(telegram), telegram)
        with self.assertRaises(TypeError):
            pickle.dumps(telegram)
        with self.assertRaises(FrozenInstanceError):
            telegram.platform = "bale"
        with self.assertRaises(TypeError):
            telegram.__init__(**common, platform="bale")
        for invalid in ("Telegram", "", None, True, b"telegram"):
            with self.assertRaises(ValueError) as caught:
                bt.BotProfileSnapshot(**common, platform=invalid)
            self.assertNotIn("PRIVATE", str(caught.exception))
        self.assertEqual(self.calls, [])

    async def test_localized_reset_is_only_explicitly_published(self):
        profile = bt.BotProfileSnapshot(
            name="نام فارسی", description="", short_description="", platform="telegram",
        )
        self.assertEqual(profile.diff(name=""), ("name",))
        self.assertEqual(profile.name, "نام فارسی")
        self.assertEqual(self.calls, [])
        self.assertTrue(await self.telegram.set_my_name("", language_code="fa"))
        self.assertEqual(self.calls, [("setMyName", {"name": "", "language_code": "fa"})])
