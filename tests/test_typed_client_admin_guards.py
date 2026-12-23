"""Synthetic transport tests for administrative preflight and diagnostics."""
import json
from pathlib import Path
import unittest

import httpx

import batoon as bt


class TypedAdminGuardTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []
        self.error = False
        self.http = httpx.AsyncClient(transport=httpx.MockTransport(self.respond), trust_env=False)
        self.addAsyncCleanup(self.http.aclose)
        self.bot = bt.Bot("synthetic-admin-token", http_client=self.http)

    def respond(self, request):
        method = request.url.path.rsplit("/", 1)[-1]
        if self.error:
            self.calls.append(method)
            return httpx.Response(429, json={"ok": False, "error_code": 429,
                "description": "contains a synthetic private detail", "parameters": {"retry_after": 4}})
        params = json.loads(request.content)
        self.calls.append((method, params))
        result = {
            "createForumTopic": {"message_thread_id": 4, "name": params.get("name")},
            "copyMessage": {"message_id": 7},
            "forwardMessage": {"message_id": 8, "chat": {"id": 32, "type": "private"}},
        }.get(method, True)
        return httpx.Response(200, json={"ok": True, "result": result})

    async def test_invalid_inputs_fail_before_transport_without_echoing_arguments(self):
        cases = (
            (self.bot.set_my_settings, (), {"can_join_groups": 1}, TypeError),
            (self.bot.set_my_settings, (), {"allows_users_to_create_topics": "synthetic private detail"}, TypeError),
            (self.bot.set_my_name, (None,), {}, TypeError),
            (self.bot.set_my_name, (" ",), {}, ValueError),
            (self.bot.set_my_name, ("synthetic private detail" * 4,), {}, ValueError),
            (self.bot.set_my_description, ("ش" * 513,), {}, ValueError),
            (self.bot.set_my_short_description, ("ش" * 256,), {}, ValueError),
            (self.bot.set_my_description, ("invalid \ud800",), {}, ValueError),
            (self.bot.set_my_profile_photo, ("synthetic private detail",), {}, TypeError),
            (self.bot.create_forum_topic, (1, ""), {}, ValueError),
            (self.bot.create_forum_topic, (True, "پشتیبانی"), {}, TypeError),
            (self.bot.edit_forum_topic, (1, True, "به‌روز"), {}, TypeError),
            (self.bot.edit_forum_topic, (1, 4, "ش" * 65), {}, ValueError),
            (self.bot.delete_forum_topic, (1, "4"), {}, TypeError),
            (self.bot.delete_message, (1, True), {}, TypeError),
            (self.bot.pin_chat_message, ("  ", 4), {}, ValueError),
            (self.bot.unpin_chat_message, (1, 4.0), {}, TypeError),
            (self.bot.copy_message, (1, False, 4), {}, TypeError),
            (self.bot.forward_message, ("\ud800", 1, 4), {}, ValueError),
            (self.bot.forward_message, (1, 2, "4"), {}, TypeError),
        )
        for method, args, kwargs, kind in cases:
            with self.subTest(method=method.__name__, kind=kind), self.assertRaises(kind) as raised:
                await method(*args, **kwargs)
            self.assertNotIn("synthetic private detail", str(raised.exception))
        self.assertEqual(self.calls, [])

    async def test_documented_boundaries_and_empty_fields_are_forwarded_unchanged(self):
        await self.bot.set_my_settings(can_join_groups=False, has_topics_enabled=True,
                                       allows_users_to_create_topics=None)
        await self.bot.set_my_name("ش" * 64)
        await self.bot.set_my_description("م" * 512)
        await self.bot.set_my_short_description("ن" * 255)
        await self.bot.set_my_short_description("")
        topic = await self.bot.create_forum_topic(21, "گ" * 64)
        self.assertEqual(topic.message_thread_id, 4)
        await self.bot.edit_forum_topic(21, 4, "")
        await self.bot.delete_forum_topic(21, 4)
        self.assertEqual(self.calls, [
            ("setMySettings", {"can_join_groups": False, "has_topics_enabled": True}),
            ("setMyName", {"name": "ش" * 64}), ("setMyDescription", {"description": "م" * 512}),
            ("setMyShortDescription", {"short_description": "ن" * 255}),
            ("setMyShortDescription", {"short_description": ""}),
            ("createForumTopic", {"chat_id": 21, "name": "گ" * 64}),
            ("editForumTopic", {"chat_id": 21, "message_thread_id": 4, "name": ""}),
            ("deleteForumTopic", {"chat_id": 21, "message_thread_id": 4}),
        ])

    async def test_chat_operations_do_not_convert_valid_ids_or_handles(self):
        self.assertIs(await self.bot.pin_chat_message(-32, 4), True)
        self.assertIs(await self.bot.delete_message(-32, 4), True)
        self.assertEqual(await self.bot.copy_message("@archive", -32, 4), 7)
        self.assertEqual((await self.bot.forward_message(32, "@archive", 4)).message_id, 8)
        self.assertEqual(self.calls, [
            ("pinChatMessage", {"chat_id": -32, "message_id": 4}),
            ("deleteMessage", {"chat_id": -32, "message_id": 4}),
            ("copyMessage", {"chat_id": "@archive", "from_chat_id": -32, "message_id": 4}),
            ("forwardMessage", {"chat_id": 32, "from_chat_id": "@archive", "message_id": 4}),
        ])

    async def test_typed_failures_keep_diagnostics_without_echo_and_raw_remains_raw(self):
        self.error = True
        with self.assertRaises(bt.APIError) as typed:
            await self.bot.set_my_description("synthetic private detail")
        self.assertEqual((typed.exception.status_code, typed.exception.error_code,
                          typed.exception.retry_after), (429, 429, 4))
        self.assertEqual(typed.exception.description, "setMyDescription failed.")
        self.assertNotIn("synthetic private detail", repr(typed.exception))
        with self.assertRaises(bt.APIError) as raw:
            await self.bot.call("setMyDescription", description="synthetic private detail")
        self.assertIn("synthetic private detail", raw.exception.description)
        self.assertEqual(self.calls, ["setMyDescription", "setMyDescription"])

    async def test_typed_admin_changes_choose_protected_request_without_changing_raw_call(self):
        from unittest.mock import patch

        observed = []

        async def accept_change(url, **options):
            method = url.rsplit("/", 1)[-1]
            observed.append((method, options.get("follow_redirects"), options["json"]))
            result = {"message_thread_id": 4, "name": "گفتگو"} if method == "createForumTopic" else True
            return httpx.Response(200, json={"ok": True, "result": result})

        with patch.object(self.http, "post", side_effect=accept_change):
            self.assertIs(await self.bot.set_my_settings(can_join_groups=False), True)
            self.assertIs(await self.bot.set_my_name("آمار"), True)
            self.assertIs(await self.bot.set_my_description(""), True)
            self.assertIs(await self.bot.set_my_short_description("معرفی"), True)
            self.assertEqual((await self.bot.create_forum_topic(21, "گفتگو")).message_thread_id, 4)
            self.assertIs(await self.bot.edit_forum_topic(21, 4, ""), True)
            self.assertIs(await self.bot.delete_forum_topic(21, 4), True)
            self.assertIs(await self.bot.call("setMyName", name="خام"), True)

        self.assertEqual(observed, [
            ("setMySettings", False, {"can_join_groups": False}),
            ("setMyName", False, {"name": "آمار"}),
            ("setMyDescription", False, {"description": ""}),
            ("setMyShortDescription", False, {"short_description": "معرفی"}),
            ("createForumTopic", False, {"chat_id": 21, "name": "گفتگو"}),
            ("editForumTopic", False, {"chat_id": 21, "message_thread_id": 4, "name": ""}),
            ("deleteForumTopic", False, {"chat_id": 21, "message_thread_id": 4}),
            ("setMyName", None, {"name": "خام"}),
        ])
        self.assertEqual(self.calls, [])

    async def test_profile_upload_marks_multipart_request_as_nonredirecting(self):
        import tempfile
        from unittest.mock import patch

        async def accept_upload(url, **options):
            self.assertTrue(url.endswith("/setMyProfilePhoto"))
            self.assertIs(options["follow_redirects"], False)
            self.assertEqual(json.loads(options["data"]["photo"]),
                             {"type": "static", "photo": "attach://avatar"})
            filename, stream = options["files"]["avatar"]
            self.assertEqual(filename, "logo.jpg")
            self.assertEqual(stream.read(), b"synthetic-photo")
            return httpx.Response(200, json={"ok": True, "result": True})

        with tempfile.TemporaryDirectory() as folder:
            photo = Path(folder) / "logo.jpg"
            photo.write_bytes(b"synthetic-photo")
            with patch.object(self.http, "post", side_effect=accept_upload) as post:
                self.assertIs(await self.bot.set_my_profile_photo(photo), True)
            post.assert_awaited_once()
            self.assertTrue(post.await_args.kwargs["files"]["avatar"][1].closed)
        self.assertEqual(self.calls, [])

    async def test_profile_photo_keeps_local_missing_file_error(self):
        import tempfile

        with tempfile.TemporaryDirectory() as folder, self.assertRaises(FileNotFoundError):
            await self.bot.set_my_profile_photo(Path(folder) / "missing.jpg")
        self.assertEqual(self.calls, [])
