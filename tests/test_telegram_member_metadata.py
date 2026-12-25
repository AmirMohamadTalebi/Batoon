"""Deferred, mock-only checks of Telegram member editability and expiry metadata."""
import json
import unittest
import httpx
import batoon as bt


def member(status, **extra):
    return {"status": status, "user": {"id": 71, "first_name": "Fixture", "is_bot": False}, **extra}


class TelegramMemberMetadataTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.posts = []
        self.result = member("administrator", can_be_edited=False)
        def fake_api(request):
            self.posts.append((request.url.host, request.url.path.rsplit("/", 1)[-1], json.loads(request.content)))
            return httpx.Response(200, json={"ok": True, "result": self.result})
        client = httpx.AsyncClient(transport=httpx.MockTransport(fake_api), trust_env=False)
        self.addAsyncCleanup(client.aclose)
        self.telegram = bt.Bot("10:TG_SYNTHETIC", http_client=client, platform="telegram")
        self.bale = bt.Bot("BALE_SYNTHETIC", http_client=client)

    async def test_native_admin_editability_exact_bool_not_permission(self):
        for value in (True, False, None, 1, "true"):
            self.result = member("administrator", can_be_edited=value, until_date=12345678)
            report = await self.telegram.get_chat_member(-42, 71)
            self.assertIs(report.can_be_edited, value if type(value) is bool else None)
            self.assertIsNone(report.until_date)
            self.assertEqual(report.raw, self.result)
            self.assertNotIn("12345678", repr(report))
            self.assertNotIn("can_be_edited", repr(report))
            with self.assertRaises(ValueError):
                report.check_permissions("can_be_edited")
        self.assertEqual(self.posts[-1], ("api.telegram.org", "getChatMember", {"chat_id": -42, "user_id": 71}))
        self.result = [member("administrator", can_be_edited=True), member("creator", can_be_edited=True)]
        reports = await self.telegram.get_chat_administrators(-42)
        self.assertIs(reports[0].can_be_edited, True)
        self.assertIsNone(reports[1].can_be_edited)
        self.assertEqual(self.posts[-1], ("api.telegram.org", "getChatAdministrators", {"chat_id": -42}))

    async def test_expiry_reported_only_for_documented_status_and_zero_semantics(self):
        for status in ("restricted", "kicked", "member", "left", "creator", "administrator"):
            for value in (0, 12345678, None, True, 1.0, -1, 2**63):
                self.result = member(status, until_date=value, can_be_edited=True)
                report = await self.telegram.get_chat_member(-42, 71)
                expected = value if (type(value) is int and 0 <= value < 2**63 and (
                    status in ("restricted", "kicked") or (status == "member" and value > 0))) else None
                self.assertEqual(report.until_date, expected)
                self.assertIs(report.can_be_edited, True if status == "administrator" else None)
                if expected == 12345678:
                    self.assertNotIn(str(expected), repr(report))

    async def test_telegram_member_requested_and_returned_identity_bounds(self):
        for user_id in (0, -1, 2**52):
            with self.assertRaises(ValueError):
                await self.telegram.get_chat_member(-42, user_id)
        self.assertEqual(self.posts, [])
        for returned_id in (0, -1, 2**52, 72):
            self.result = member("administrator", user={"id": returned_id})
            with self.assertRaises(bt.ResponseError):
                await self.telegram.get_chat_member(-42, 71)
        self.result = [member("administrator", user={"id": 0})]
        with self.assertRaises(bt.ResponseError):
            await self.telegram.get_chat_administrators(-42)
        self.result = member("member", user={"id": 0})
        self.assertEqual((await self.bale.get_chat_member(-42, 0)).user.id, 0)

    async def test_bale_legacy_model_and_raw_calls_unchanged(self):
        self.result = member("restricted", until_date=12345678, can_be_edited=True)
        report = await self.bale.get_chat_member(-42, 71)
        self.assertIsNone(report.until_date)
        self.assertIsNone(report.can_be_edited)
        self.assertIsNone(bt.ChatMember.from_dict(self.result).until_date)
        self.assertEqual(await self.telegram.call("getChatMember", chat_id=-42, user_id=71), self.result)
        self.assertEqual(report.raw, self.result)
