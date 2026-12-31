"""Documented Telegram forum target and title parity through offline mocks."""
import json
import unittest

import httpx

import batoon as bt
from test_offline_network import block_external_network


UNCHANGED = object()


class TelegramForumTopicParityTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(block_external_network())
        self.calls = []
        self.status = 200
        self.result_override = UNCHANGED

        def serve(request):
            method = request.url.path.rsplit("/", 1)[-1]
            body = json.loads(request.content)
            self.calls.append((request.url.host, method, body))
            if self.status != 200:
                return httpx.Response(self.status, json={
                    "ok": False, "description": "synthetic failure", "parameters": {"retry_after": 7},
                })
            if self.result_override is not UNCHANGED:
                result = self.result_override
            elif method == "createForumTopic":
                result = {"message_thread_id": 7, "name": body["name"]}
            else:
                result = True
            return httpx.Response(200, json={"ok": True, "result": result})

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(serve), trust_env=False)
        self.addAsyncCleanup(self.http.aclose)
        self.telegram = bt.Bot("TG_SYNTHETIC", platform="telegram", http_client=self.http)
        self.bale = bt.Bot("BALE_SYNTHETIC", http_client=self.http)

    async def test_telegram_documented_username_and_128_character_names(self):
        target = "@example_group"
        name = "گ" * 128
        topic = await self.telegram.create_forum_topic(target, name)
        self.assertEqual(topic, bt.ForumTopic(7, name))
        self.assertTrue(await self.telegram.edit_forum_topic(target, 7, name))
        self.assertTrue(await self.telegram.delete_forum_topic(target, 7))
        self.assertEqual(self.calls, [
            ("api.telegram.org", "createForumTopic", {"chat_id": target, "name": name}),
            ("api.telegram.org", "editForumTopic", {"chat_id": target, "message_thread_id": 7, "name": name}),
            ("api.telegram.org", "deleteForumTopic", {"chat_id": target, "message_thread_id": 7}),
        ])

    async def test_existing_numeric_targets_and_empty_rename_preserved(self):
        for bot, host, targets in (
            (self.telegram, "api.telegram.org", (42, -42, "-00042")),
            (self.bale, "tapi.bale.ai", (42, -42, "00042")),
        ):
            for target in targets:
                before = len(self.calls)
                topic = await bot.create_forum_topic(target, "گ" * 64)
                self.assertEqual(topic.message_thread_id, 7)
                self.assertTrue(await bot.edit_forum_topic(target, 7, ""))
                self.assertTrue(await bot.delete_forum_topic(target, 7))
                self.assertEqual(self.calls[before:], [
                    (host, "createForumTopic", {"chat_id": target, "name": "گ" * 64}),
                    (host, "editForumTopic", {"chat_id": target, "message_thread_id": 7, "name": ""}),
                    (host, "deleteForumTopic", {"chat_id": target, "message_thread_id": 7}),
                ])

    async def test_bale_old_numeric_preflight_and_64_character_limit(self):
        for call in (
            self.bale.create_forum_topic("@example_group", "topic"),
            self.bale.edit_forum_topic("@example_group", 7, "topic"),
            self.bale.delete_forum_topic("@example_group", 7),
            self.bale.create_forum_topic(42, "گ" * 65),
            self.bale.edit_forum_topic(42, 7, "گ" * 65),
        ):
            with self.assertRaises(ValueError):
                await call
        self.assertEqual(self.calls, [])

    async def test_telegram_invalid_targets_names_thread_ids_no_request(self):
        for target in (True, 0, "  ", "+42", "@", "@bad.name", 2**52):
            for call in (
                self.telegram.create_forum_topic(target, "topic"),
                self.telegram.edit_forum_topic(target, 7, "topic"),
                self.telegram.delete_forum_topic(target, 7),
            ):
                with self.assertRaises((ValueError, TypeError)):
                    await call
        for name in ("", " " * 2, "x" * 129, "SYNTHETIC-PRIVATE\ud800", None):
            with self.assertRaises((ValueError, TypeError)) as caught:
                await self.telegram.create_forum_topic("@example_group", name)
            self.assertNotIn("SYNTHETIC-PRIVATE", str(caught.exception))
        for name in (" " * 2, "x" *129, "SYNTHETIC-PRIVATE\ud800", None):
            with self.assertRaises((ValueError, TypeError)):
                await self.telegram.edit_forum_topic("@example_group", 7, name)
        for thread in (True, 0, -1, "7", 7.0):
            with self.assertRaises((ValueError, TypeError)):
                await self.telegram.edit_forum_topic("@example_group", thread, "topic")
            with self.assertRaises((ValueError, TypeError)):
                await self.telegram.delete_forum_topic("@example_group", thread)
        self.assertEqual(self.calls, [])

    async def test_existing_topic_receipt_class_validation_and_primary_failures(self):
        target = "@example_group"
        self.result_override = False
        with self.assertRaises(bt.ResponseError):
            await self.telegram.create_forum_topic(target, "topic")
        self.assertIs(await self.telegram.edit_forum_topic(target, 7, "topic"), False)
        self.assertIs(await self.telegram.delete_forum_topic(target, 7), False)
        self.result_override = {"message_thread_id": True, "name": "topic"}
        with self.assertRaises(bt.ResponseError):
            await self.telegram.create_forum_topic(target, "topic")
        self.status = 429
        before = len(self.calls)
        for call in (
            self.telegram.create_forum_topic(target, "topic"),
            self.telegram.edit_forum_topic(target, 7, "topic"),
            self.telegram.delete_forum_topic(target, 7),
        ):
            with self.assertRaises(bt.APIError) as caught:
                await call
            self.assertEqual(caught.exception.retry_after, 7)
        self.assertEqual(len(self.calls), before + 3)
