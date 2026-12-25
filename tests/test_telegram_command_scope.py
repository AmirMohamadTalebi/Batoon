"""Deferred synthetic scope fixtures; no real menu changes."""
import json
import unittest

import httpx

import batoon as bt


class TelegramCommandScopeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []

        def transport(request):
            name = request.url.path.rsplit("/", 1)[-1]
            self.calls.append((name, json.loads(request.content), request.url.host))
            return httpx.Response(200, json={"ok": True, "result": [] if name == "getMyCommands" else True})

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(transport))
        self.addAsyncCleanup(self.http.aclose)
        self.telegram = bt.Bot("synthetic", platform="telegram", http_client=self.http)
        self.bale = bt.Bot("synthetic", http_client=self.http)

    async def test_all_documented_scopes_combined_with_language(self):
        scopes = (
            {"type": "default"},
            {"type": "all_private_chats"},
            {"type": "all_group_chats"},
            {"type": "all_chat_administrators"},
            {"type": "chat", "chat_id": 42},
            {"type": "chat_administrators", "chat_id": "@example"},
            {"type": "chat_member", "chat_id": -10012345, "user_id": 7},
        )
        for scope in scopes:
            await self.telegram.set_my_commands([], scope=scope, language_code="fa")
            await self.telegram.get_my_commands(scope=scope, language_code="fa")
            await self.telegram.delete_my_commands(scope=scope, language_code="")
            self.assertEqual(self.calls[-3:], [
                ("setMyCommands", {"commands": [], "scope": scope, "language_code": "fa"}, "api.telegram.org"),
                ("getMyCommands", {"scope": scope, "language_code": "fa"}, "api.telegram.org"),
                ("deleteMyCommands", {"scope": scope, "language_code": ""}, "api.telegram.org"),
            ])
        await self.telegram.get_my_commands()
        await self.bale.get_my_commands()
        self.assertEqual(self.calls[-2:], [
            ("getMyCommands", {}, "api.telegram.org"), ("getMyCommands", {}, "tapi.bale.ai")
        ])

    async def test_malformed_scope_refused_before_any_io(self):
        class HostileKey:
            def __hash__(self):
                return hash("type")

            def __eq__(self, other):
                raise AssertionError("caller key comparison must not run")

        class HostileDict(dict):
            def items(self):
                raise AssertionError("caller dict subclass must not run")

        invalid = (
            {}, [], HostileDict(type="default"), {HostileKey(): "default"},
            {"type": True},
            {"type": "private-value"},
            {"type": "all_private_chats", "chat_id": 42},
            {"type": "chat"},
            {"type": "chat", "chat_id": False},
            {"type": "chat", "chat_id": 0},
            {"type": "chat", "chat_id": 2**52},
            {"type": "chat", "chat_id": "private-value"},
            {"type": "chat", "chat_id": "@"},
            {"type": "chat_member", "chat_id": 42, "user_id": -1},
            {"type": "chat_member", "chat_id": 42, "user_id": True},
            {"type": "chat_member", "chat_id": 42, "user_id": 7, "extra": 1},
        )
        for scope in invalid:
            for method, args in ((self.telegram.set_my_commands, ([],)),
                                 (self.telegram.get_my_commands, ()),
                                 (self.telegram.delete_my_commands, ())):
                with self.assertRaises((ValueError, TypeError)) as caught:
                    await method(*args, scope=scope)
                self.assertNotIn("private-value", str(caught.exception))
        self.assertEqual(self.calls, [])

    async def test_bale_rejects_explicit_scope_and_scope_snapshot_is_detached(self):
        scope = {"type": "chat", "chat_id": 42}
        for method, args in ((self.bale.set_my_commands, ([],)),
                             (self.bale.get_my_commands, ()),
                             (self.bale.delete_my_commands, ())):
            with self.assertRaisesRegex(ValueError, "only for Telegram"):
                await method(*args, scope=scope)
        self.assertEqual(self.calls, [])
        # Mutating the caller's dict while the sequence is consumed must not
        # change the scope validated at the beginning of the operation.
        class ChangingCommands(list):
            def __iter__(self):
                scope["chat_id"] = 99
                return super().__iter__()

        await self.telegram.set_my_commands(
            ChangingCommands([bt.BotCommand("a", "hint")]), scope=scope
        )
        self.assertEqual(scope["chat_id"], 99)
        self.assertEqual(self.calls[0][1]["scope"], {"type": "chat", "chat_id": 42})
