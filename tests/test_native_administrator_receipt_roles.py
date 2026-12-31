"""Native administrator-list role contract; no authorization or live provider calls."""
import json
import unittest
from unittest.mock import AsyncMock, patch

import batoon as bt
import httpx

from test_offline_network import block_external_network


def member(status, ident=42, **extra):
    return {"status": status, "user": {"id": ident, "first_name": "Synthetic"}, **extra}


class NativeAdministratorReceiptRolesTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(block_external_network())
        self.receipt = []
        self.posts = []

        def transport(req):
            self.posts.append((req.url.host, req.url.path.rsplit("/", 1)[1], json.loads(req.content)))
            return httpx.Response(200, json={"ok": True, "result": self.receipt})

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(transport), trust_env=False)
        self.addAsyncCleanup(self.http.aclose)
        self.bots = [bt.Bot("synthetic-token", http_client=self.http, platform=p) for p in ("bale", "telegram")]

    async def test_native_administrator_roles_only_order_duplicates_flags_and_empty(self):
        for bot in self.bots:
            self.receipt = [
                member("creator", 17, can_pin_messages=True),
                member("administrator", 42, can_delete_messages=False),
                member("administrator", 42, can_manage_video_chats=True),
            ]
            parsed = await bot.get_chat_administrators(-99)
            self.assertEqual([(m.status, m.user.id) for m in parsed], [("creator", 17), ("administrator", 42),
                                                                      ("administrator", 42)])
            self.assertEqual([m.raw for m in parsed], self.receipt)
            self.assertIs(parsed[0].can_pin_messages, True)
            self.assertIs(parsed[1].can_delete_messages, False)
            self.assertEqual(self.posts[-1][1:], ("getChatAdministrators", {"chat_id": -99}))
            self.receipt = []
            self.assertEqual(await bot.get_chat_administrators(-99), [])
        self.assertEqual(len(self.posts), 4)

    async def test_explicit_nonadmin_or_unknown_role_is_rejected_native_only(self):
        for bot in self.bots:
            for role in ("member", "restricted", "left", "kicked", "owner", "Administrator", " administrator ",
                         "", "private-unknown-role-marker"):
                for position in (0, 1):
                    self.receipt = [member("administrator", 17), member("creator", 19)]
                    self.receipt[position] = member(role, 42)
                    old_count = len(self.posts)
                    with self.subTest(platform=bot.platform, role=role, position=position):
                        with self.assertRaisesRegex(bt.ResponseError, "non-administrator role") as caught:
                            await bot.get_chat_administrators(-99)
                        self.assertEqual(len(self.posts), old_count + 1)
                        self.assertEqual(self.posts[-1][1:], ("getChatAdministrators", {"chat_id": -99}))
                        self.assertNotIn("private-unknown-role-marker", str(caught.exception))
                        self.assertNotIn("synthetic-token", str(caught.exception))
                        self.assertIsNone(caught.exception.__context__)
                        self.assertIsNone(caught.exception.__cause__)
                        # Existing raw seam still returns the exact provider data.
                        self.assertEqual(await bot.call("getChatAdministrators", chat_id=-99), self.receipt)
                        self.assertEqual(len(self.posts), old_count + 2)

    async def test_whole_legacy_parse_finishes_before_role_validation_and_errors_unchanged(self):
        for bot in self.bots:
            for payload, message in (
                (None, "getChatAdministrators did not return a list of members."),
                ([member("member"), {"status": "administrator"}],
                 "getChatAdministrators did not return a valid member user."),
                ([{"status": "unknown", "user": {}}, member("administrator")],
                 "getChatAdministrators did not return a valid member user."),
                ([member("member"), {"user": {"id": 1}}],
                 "getChatAdministrators did not return a member status."),
                ([member(None), member("administrator")], "getChatAdministrators did not return a member status."),
                ([member(True), member("administrator")], "getChatAdministrators did not return a member status."),
                ([member(12), member("administrator")], "getChatAdministrators did not return a member status."),
            ):
                self.receipt = payload
                with self.subTest(platform=bot.platform, payload=payload):
                    with self.assertRaises(bt.ResponseError) as caught:
                        await bot.get_chat_administrators(-99)
                    self.assertEqual(str(caught.exception), message)
        self.receipt = [member("member", 0), member("administrator")]
        with self.assertRaisesRegex(bt.ResponseError, "valid Telegram member user ID"):
            await self.bots[1].get_chat_administrators(-99)
        # Do not introduce an undocumented general identity rule for Bale.
        self.receipt = [member("administrator", 0)]
        self.assertEqual((await self.bots[0].get_chat_administrators(-99))[0].user.id, 0)

    async def test_native_member_lookup_not_changed_for_nonadministrators_or_unknown(self):
        for bot in self.bots:
            for role in ("member", "restricted", "left", "kicked", "unknown"):
                self.receipt = member(role)
                item = await bot.get_chat_member(-99, 42)
                self.assertEqual(item.status, role)
                self.assertEqual(item.raw, self.receipt)
                self.assertEqual(self.posts[-1][1:], ("getChatMember", {"chat_id": -99, "user_id": 42}))

    async def test_exact_bot_instance_override_and_subclasses_keep_legacy_path(self):
        class Adapter(bt.Bot):
            async def _private_request(self, method, params, *, files=None):
                self.seen.append((method, params, files))
                return [member("member")]

        class Inherited(bt.Bot):
            pass

        for platform in ("bale", "telegram"):
            bot = Adapter("synthetic-token", http_client=self.http, platform=platform)
            bot.seen = []
            self.assertEqual((await bot.get_chat_administrators(-99))[0].status, "member")
            self.assertEqual(bot.seen, [("getChatAdministrators", {"chat_id": -99}, None)])
            self.receipt = [member("member")]
            inherited = Inherited("synthetic-token", http_client=self.http, platform=platform)
            self.assertEqual((await inherited.get_chat_administrators(-99))[0].status, "member")
        for bot in self.bots:
            with patch.object(bot, "_private_request", new_callable=AsyncMock, return_value=[member("member")]) as mock:
                self.assertEqual((await bot.get_chat_administrators(-99))[0].status, "member")
                mock.assert_awaited_once_with("getChatAdministrators", {"chat_id": -99})
            with patch.object(bot, "_request", new_callable=AsyncMock, return_value=[member("member")]) as mock:
                self.assertEqual((await bot.get_chat_administrators(-99))[0].status, "member")
                mock.assert_awaited_once()

    async def test_static_native_detection_never_resolves_new_call_descriptor_or_parser_override(self):
        calls = []

        class Unexpected:
            def __get__(self, instance, owner):
                calls.append("call descriptor")
                raise RuntimeError("must not read call")

        self.receipt = [member("member")]
        with patch.object(bt.Bot, "call", Unexpected()):
            for bot in self.bots:
                self.assertEqual((await bot.get_chat_administrators(-99))[0].status, "member")
        self.assertEqual(calls, [])

        baseline = bt.Bot._parse_chat_member

        def override(raw, method, *, telegram=False):
            calls.append(("parse", method))
            return baseline(raw, method, telegram=telegram)

        with patch.object(bt.Bot, "_parse_chat_member", staticmethod(override)):
            for bot in self.bots:
                self.assertEqual((await bot.get_chat_administrators(-99))[0].status, "member")
        self.assertEqual(calls, [("parse", "getChatAdministrators")] * 2)

    async def test_custom_http_client_or_post_override_preserved_without_extra_hook(self):
        class CustomHTTP:
            async def post(self, *args, **kwargs):
                self.calls += 1
                return httpx.Response(200, json={"ok": True, "result": [member("member")]})

        client = CustomHTTP()
        client.calls = 0
        bot = bt.Bot("synthetic-token", http_client=client)
        self.assertEqual((await bot.get_chat_administrators(-99))[0].status, "member")
        self.assertEqual(client.calls, 1)

        with patch.object(self.http, "post", new_callable=AsyncMock,
                          return_value=httpx.Response(200, json={"ok": True, "result": [member("member")]})) as mock:
            self.assertEqual((await self.bots[0].get_chat_administrators(-99))[0].status, "member")
            self.assertEqual(mock.await_count, 1)

        accesses = []
        baseline = httpx.AsyncClient.post

        class PostDescriptor:
            def __get__(self, instance, owner):
                accesses.append("post descriptor")
                return baseline.__get__(instance, owner)

        self.receipt = [member("member")]
        with patch.object(httpx.AsyncClient, "post", PostDescriptor()):
            self.assertEqual((await self.bots[0].get_chat_administrators(-99))[0].status, "member")
        self.assertEqual(accesses, ["post descriptor"])

    async def test_one_shot_private_adapter_restores_stock_without_new_role_constraint(self):
        # Exact independent R1 regression: final-only eligibility saw the
        # restored stock method after the custom adapter had already run.
        for bot in self.bots:
            calls = []

            async def once(method, params):
                calls.append((method, params))
                del bot._private_request
                return [member("member")]

            bot._private_request = once
            count = len(self.posts)
            self.assertEqual((await bot.get_chat_administrators(-99))[0].status, "member")
            self.assertEqual(calls, [("getChatAdministrators", {"chat_id": -99})])
            self.assertEqual(len(self.posts), count)
            # The next genuinely stock response is now subject to validation.
            self.receipt = [member("member")]
            with self.assertRaisesRegex(bt.ResponseError, "non-administrator role"):
                await bot.get_chat_administrators(-99)
            self.assertEqual(len(self.posts), count + 1)

    async def test_one_shot_custom_validator_and_http_entry_method_are_legacy(self):
        for bot in self.bots:
            events = []

            async def once(method, params):
                events.append(("adapter", method))
                del bot._private_request
                return [member("member")]

            def validate(chat_id):
                events.append(("validator", chat_id))
                del bot._validate_chat_id
                bot._private_request = once

            bot._validate_chat_id = validate
            count = len(self.posts)
            self.assertEqual((await bot.get_chat_administrators(-99))[0].status, "member")
            self.assertEqual(events, [("validator", -99), ("adapter", "getChatAdministrators")])
            self.assertEqual(len(self.posts), count)

            # Exact ordinary AsyncClient can temporarily override a public
            # entry method and restore itself while providing a legacy result.
            for name in ("post", "request", "send"):
                seen = []

                async def custom(*args, **kwargs):
                    seen.append(name)
                    delattr(self.http, name)
                    response = httpx.Response(200, json={"ok": True, "result": [member("member")]})
                    return response

                setattr(self.http, name, custom)
                self.assertEqual((await bot.get_chat_administrators(-99))[0].status, "member")
                self.assertEqual(seen, [name])
                self.assertEqual(len(self.posts), count)

    async def test_class_http_descriptor_self_restores_without_new_role_constraint(self):
        for bot in self.bots:
            accesses = []

            class CustomHTTP:
                async def post(self, *args, **kwargs):
                    accesses.append("custom post")
                    return httpx.Response(200, json={"ok": True, "result": [member("member")]})

            class Once:
                def __get__(self, instance, owner):
                    accesses.append("http descriptor")
                    del owner._http
                    return CustomHTTP()

                def __set__(self, instance, value):
                    raise AssertionError("unexpected setter")

            setattr(bt.Bot, "_http", Once())
            try:
                self.assertEqual((await bot.get_chat_administrators(-99))[0].status, "member")
                self.assertEqual(accesses, ["http descriptor", "custom post"])
            finally:
                if "_http" in bt.Bot.__dict__:
                    delattr(bt.Bot, "_http")

    async def test_custom_result_shapes_do_not_gain_new_iteration_or_lookup(self):
        events = []

        class CustomList(list):
            def __iter__(self):
                events.append("iter")
                return super().__iter__()

        class CustomDict(dict):
            def get(self, key, default=None):
                events.append(("row-get", key))
                return super().get(key, default)

        class CustomStatus(str):
            def __eq__(self, other):
                raise AssertionError("unexpected custom role comparison")

        cases = (
            CustomList([member("member")]),
            [CustomDict(member("member"))],
            [member(CustomStatus("member"))],
        )
        for result in cases:
            class CustomResponse(httpx.Response):
                def json(self, **kwargs):
                    return {"ok": True, "result": result}

            with self.subTest(kind=type(result).__name__):
                async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: CustomResponse(200)),
                                             trust_env=False) as http:
                    bot = bt.Bot("synthetic-token", http_client=http)
                    # Legacy parser remains enabled for these structural custom
                    # receipts; the new role comparison never executes on them.
                    parsed = await bot.get_chat_administrators(-99)
                    self.assertEqual(str(parsed[0].status), "member")
        self.assertEqual(events.count("iter"), 1)
        # Existing _parse_chat_member/ChatMember.from_dict use get; the new
        # guard only checks plain row type and never calls a custom get again.
        self.assertEqual(events.count(("row-get", "status")), 1)
        self.assertEqual(events.count(("row-get", "user")), 1)
