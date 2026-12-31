"""Offline Telegram response-parameter diagnostics, never a retargeting action."""
import json
import unittest

import httpx

import batoon as bt
from test_offline_network import block_external_network


OLD_CHAT = -12345
NEW_CHAT = -1000000000042
SECRET = "SYNTHETIC_TOKEN_ONLY"
PRIVATE = "SYNTHETIC_RESPONSE_DETAIL"
MISSING = object()


class TelegramMigrationErrorTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(block_external_network())
        self.calls = []
        self.status = 400
        self.payload = self.envelope()
        self.content = None
        self.headers = {}
        self.http = httpx.AsyncClient(transport=httpx.MockTransport(self.serve), trust_env=False,
                                     follow_redirects=True)
        self.addAsyncCleanup(self.http.aclose)
        self.telegram = bt.Bot(SECRET, http_client=self.http, platform="telegram")
        self.bale = bt.Bot(SECRET, http_client=self.http)

    @staticmethod
    def envelope(migration=NEW_CHAT):
        parameters = {"retry_after": 7, "unknown": PRIVATE}
        if migration is not MISSING:
            parameters["migrate_to_chat_id"] = migration
        return {"ok": False, "error_code": 400, "description": f"{SECRET}: {PRIVATE}",
                "parameters": parameters}

    def serve(self, request):
        self.calls.append((request.url.host, request.url.path.rsplit("/", 1)[-1], json.loads(request.content)))
        if self.content is not None:
            return httpx.Response(self.status, content=self.content, headers=self.headers)
        return httpx.Response(self.status, json=self.payload, headers=self.headers)

    async def send(self):
        return await self.telegram.send_text(OLD_CHAT, "synthetic message")

    def assert_safe(self, error):
        for value in (SECRET, PRIVATE, str(NEW_CHAT)):
            self.assertNotIn(value, str(error))
            self.assertNotIn(value, repr(error))
        self.assertFalse(hasattr(error, "parameters"))
        self.assertFalse(hasattr(error, "response"))
        self.assertIsNone(error.__cause__)
        self.assertIsNone(error.__context__)

    def test_constructor_is_backward_compatible_and_checks_exact_id_type(self):
        old = bt.APIError(429, 429, "wait", retry_after=7)
        self.assertIsNone(old.migrate_to_chat_id)
        self.assertEqual(old.args, ("wait",))
        self.assertEqual(repr(old), "APIError('wait')")
        self.assertIsNone(bt.FileUnavailableError(404, None, "gone").migrate_to_chat_id)
        class IntSubclass(int):
            pass
        for value in (NEW_CHAT, -1, 1, -(2**52-1), 2**52-1):
            with self.subTest(value=value):
                error = bt.APIError(400, 400, "migration reported", migrate_to_chat_id=value)
                self.assertEqual(error.migrate_to_chat_id, value)
                self.assertIs(type(error.migrate_to_chat_id), int)
                self.assert_safe(error)
        for value in (None, True, False, 0, 2**52, -(2**52), "1", 1.0, IntSubclass(2), [], {}):
            with self.subTest(value=value):
                self.assertIsNone(bt.APIError(400, 400, "failure", migrate_to_chat_id=value).migrate_to_chat_id)

    async def test_valid_reported_signed_ids_keep_original_destination_and_retry_metadata(self):
        valid = (NEW_CHAT, -1, 1, -(2**52-1), 2**52-1)
        for status in (200, 400, 429, 503):
            self.status = status
            for value in valid:
                self.payload = self.envelope(value)
                with self.subTest(status=status, value=value), self.assertRaises(bt.APIError) as caught:
                    await self.send()
                error = caught.exception
                self.assertEqual((error.status_code, error.error_code, error.retry_after),
                                 (status, 400, 7))
                self.assertEqual(error.migrate_to_chat_id, value)
                self.assertIs(type(error), bt.APIError)
                self.assert_safe(error)
        self.assertEqual(self.calls, [("api.telegram.org", "sendMessage",
                                     {"chat_id": OLD_CHAT, "text": "synthetic message"})] * 20)
        # A later explicit send still uses the caller's original selected ID.
        self.status = 200
        self.payload = {"ok": True, "result": {"message_id": 1, "chat": {"id": OLD_CHAT, "type": "group"}}}
        self.assertEqual((await self.send()).chat.id, OLD_CHAT)
        self.assertEqual(self.calls[-1][2]["chat_id"], OLD_CHAT)

    async def test_malformed_hint_does_not_change_original_api_error_or_retry_hint(self):
        for value in (MISSING, None, False, True, 0, -0, 2**52, -2**52, 10**100, 1.0, -1.5,
                      "123", "−12", "private", [NEW_CHAT], {"id": NEW_CHAT}):
            self.payload = self.envelope(value)
            with self.subTest(value=value), self.assertRaises(bt.APIError) as caught:
                await self.send()
            self.assertIsNone(caught.exception.migrate_to_chat_id)
            self.assertEqual(caught.exception.retry_after, 7)
            self.assertEqual(caught.exception.description, "sendMessage failed.")
            self.assert_safe(caught.exception)
        for params in (None, [], 7, "bad", {}):
            self.payload = {**self.envelope(), "parameters": params}
            with self.assertRaises(bt.APIError) as caught:
                await self.send()
            self.assertIsNone(caught.exception.migrate_to_chat_id)
            self.assertIsNone(caught.exception.retry_after)
        self.content = b'{"ok":false,"error_code":400,"parameters":{"migrate_to_chat_id":"\\ud800","retry_after":7}}'
        with self.assertRaises(bt.APIError) as caught:
            await self.send()
        self.assertIsNone(caught.exception.migrate_to_chat_id)
        self.assertEqual(caught.exception.retry_after, 7)

    async def test_hint_requires_explicit_failed_envelope_and_exact_nested_field(self):
        for flag in (None, 0, "false", True):
            self.payload = {**self.envelope(), "ok": flag}
            with self.assertRaises(bt.APIError) as caught:
                await self.send()
            self.assertIsNone(caught.exception.migrate_to_chat_id)
            self.assertEqual(caught.exception.retry_after, 7)
        self.headers = {"migrate_to_chat_id": str(NEW_CHAT)}
        self.payload = {"ok": False, "error_code": 400, "migrate_to_chat_id": NEW_CHAT,
                        "description": f"moved to {NEW_CHAT}", "result": self.envelope()}
        with self.assertRaises(bt.APIError) as caught:
            await self.send()
        self.assertIsNone(caught.exception.migrate_to_chat_id)
        self.assertIsNone(caught.exception.retry_after)
        self.assert_safe(caught.exception)
        self.status = 200
        self.payload = {"ok": True, "result": {"message_id": 17, "chat": {"id": OLD_CHAT, "type": "group"}},
                        "parameters": {"migrate_to_chat_id": NEW_CHAT}}
        self.assertEqual((await self.send()).chat.id, OLD_CHAT)

    async def test_ambiguous_duplicate_json_discards_hint_and_preserves_status(self):
        for content in (
            b'{"ok":false,"ok":false,"parameters":{"migrate_to_chat_id":-1,"retry_after":7}}',
            b'{"ok":false,"parameters":{"migrate_to_chat_id":-1},"parameters":{"migrate_to_chat_id":-2}}',
            b'{"ok":false,"parameters":{"migrate_to_chat_id":-1,"migrate_to_chat_id":-1,"retry_after":7}}',
            b'{"ok":false,"parameters":{"migrate_to_chat_id":-1,"migrate_to_chat_id":-2}}',
            b'{"ok":false,"parameters":{"migrate_to_chat_id":-1,"migrate_to_chat_id":null}}',
            b'{"ok":false,"parameters":{"migrate_to_chat_id":-1,"unknown":{"x":1,"x":1}}}',
        ):
            self.content = content
            self.status = 400
            with self.assertRaises(bt.APIError) as caught:
                await self.send()
            self.assertIsNone(caught.exception.migrate_to_chat_id)
            self.assertIsNone(caught.exception.retry_after)
            self.assertEqual(caught.exception.status_code, 400)
            self.assert_safe(caught.exception)
            self.status = 200
            with self.assertRaisesRegex(bt.ResponseError, "invalid JSON"):
                await self.send()

    async def test_raw_bale_and_custom_adapter_paths_never_gain_hint(self):
        class CustomBot(bt.Bot):
            async def call(self, method, **params):
                return await super().call(method, **params)

        custom = CustomBot(SECRET, http_client=self.http, platform="telegram")
        for request in (lambda: self.telegram.call("sendMessage", chat_id=OLD_CHAT, text="synthetic"),
                        lambda: self.telegram.send_message(OLD_CHAT, "synthetic"),
                        lambda: self.bale.send_text(OLD_CHAT, "synthetic"),
                        self.bale.get_me_user, custom.get_me_user,
                        lambda: custom.send_text(OLD_CHAT, "synthetic")):
            with self.assertRaises(bt.APIError) as caught:
                await request()
            self.assertIsNone(caught.exception.migrate_to_chat_id)
            self.assertEqual(caught.exception.retry_after, 7)
            self.assertNotIn(SECRET, str(caught.exception))
        self.assertEqual(len(self.calls), 6)

    async def test_diagnostic_never_resolves_unused_custom_descriptors_or_lookups(self):
        accesses = []

        class RaisesCall(bt.Bot):
            @property
            def call(self):
                accesses.append("call")
                raise RuntimeError("legacy typed getMe does not use this property")

        class RaisesPlatform(bt.Bot):
            @property
            def platform(self):
                accesses.append("platform")
                raise RuntimeError("unused platform property")

        class RaisesDict(bt.Bot):
            @property
            def __dict__(self):
                accesses.append("__dict__")
                raise RuntimeError("unused custom instance dictionary")

        class CustomGetAttribute(bt.Bot):
            def __getattribute__(self, name):
                if name in ("call", "platform", "__dict__"):
                    accesses.append(name)
                return super().__getattribute__(name)

        class CustomGetAttr(bt.Bot):
            def __getattr__(self, name):
                accesses.append(name)
                raise AttributeError(name)

        class CustomMeta(type):
            def __getattribute__(cls, name):
                if name in ("__dict__", "call", "__getattribute__", "platform"):
                    accesses.append("meta:" + name)
                return super().__getattribute__(name)

        class MetaBot(bt.Bot, metaclass=CustomMeta):
            pass

        for cls in (RaisesCall, RaisesPlatform, RaisesDict, CustomGetAttribute, CustomGetAttr, MetaBot):
            bot = cls(SECRET, http_client=self.http, platform="telegram")
            accesses.clear()
            with self.subTest(cls=cls.__name__), self.assertRaisesRegex(bt.APIError, "getMe failed") as caught:
                await bot.get_me_user()
            self.assertEqual(accesses, [], cls.__name__)
            self.assertIsNone(caught.exception.migrate_to_chat_id)
            self.assertEqual((caught.exception.status_code, caught.exception.error_code,
                              caught.exception.retry_after), (400, 400, 7))
            self.assert_safe(caught.exception)
        self.assertEqual(len(self.calls), 6)

    async def test_diagnostic_does_not_reresolve_descriptors_required_for_original_request(self):
        accesses = []
        class RequestDescriptor:
            def __get__(self, instance, owner):
                accesses.append("request")
                return bt.Bot._request.__get__(instance, owner)
        class PrivateDescriptor:
            def __get__(self, instance, owner):
                accesses.append("private")
                return bt.Bot._private_request.__get__(instance, owner)
        class CustomRequest(bt.Bot):
            _request = RequestDescriptor()
        class CustomPrivate(bt.Bot):
            _private_request = PrivateDescriptor()
        for cls, field in ((CustomRequest, "request"), (CustomPrivate, "private")):
            bot = cls(SECRET, http_client=self.http, platform="telegram")
            accesses.clear()
            with self.assertRaises(bt.APIError) as caught:
                await bot.get_me_user()
            self.assertEqual(accesses, [field])
            self.assertIsNone(caught.exception.migrate_to_chat_id)
            self.assertEqual(caught.exception.retry_after, 7)
            self.assert_safe(caught.exception)
        self.assertEqual(len(self.calls), 2)

    async def test_plain_inheritance_is_supported_but_instance_shadows_fail_closed(self):
        class Inherited(bt.Bot):
            pass
        class Aliased(bt.Bot):
            call = bt.Bot.call

        for cls in (bt.Bot, Inherited, Aliased):
            bot = cls(SECRET, http_client=self.http, platform="telegram")
            with self.assertRaises(bt.APIError) as caught:
                await bot.get_me_user()
            self.assertEqual(caught.exception.migrate_to_chat_id, NEW_CHAT)
            self.assertEqual(caught.exception.retry_after, 7)
            for shadow in (bt.Bot.call, bot.call):
                bot.call = shadow
                with self.assertRaises(bt.APIError) as caught:
                    await bot.get_me_user()
                self.assertIsNone(caught.exception.migrate_to_chat_id)
                self.assertEqual(caught.exception.retry_after, 7)
                self.assert_safe(caught.exception)
                del bot.call
        self.assertEqual(len(self.calls), 9)

    async def test_eligibility_fails_closed_without_comparing_unusual_instance_values(self):
        comparisons = []
        class UnusualPlatform:
            def __eq__(self, other):
                comparisons.append("platform")
                raise RuntimeError("unexpected comparison")
        async def hook(response):
            bot._platform = UnusualPlatform()
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(self.serve), event_hooks={"response": [hook]}, trust_env=False,
        ) as http:
            bot = bt.Bot(SECRET, http_client=http, platform="telegram")
            with self.assertRaises(bt.APIError) as caught:
                await bot.get_me_user()
            self.assertEqual(caught.exception.retry_after, 7)
            self.assertIsNone(caught.exception.migrate_to_chat_id)
            self.assertEqual(comparisons, [])
            self.assert_safe(caught.exception)

    async def test_status_hook_retains_hint_only_when_response_body_was_already_buffered(self):
        for buffered in (False, True):
            reads = []
            class Body(httpx.AsyncByteStream):
                async def __aiter__(self):
                    reads.append(True)
                    yield json.dumps(self_payload).encode()
            self_payload = self.envelope()
            async def hook(response):
                if buffered:
                    await response.aread()
                response.raise_for_status()
            async with httpx.AsyncClient(transport=httpx.MockTransport(
                lambda _: httpx.Response(400, stream=Body())), event_hooks={"response": [hook]}, trust_env=False,
            ) as http:
                bot = bt.Bot(SECRET, http_client=http, platform="telegram")
                with self.assertRaises(bt.APIError) as caught:
                    await bot.send_text(OLD_CHAT, "synthetic")
                self.assertEqual(caught.exception.migrate_to_chat_id, NEW_CHAT if buffered else None)
                self.assertEqual(caught.exception.retry_after, 7 if buffered else None)
                self.assertEqual(reads, [True] if buffered else [])
                self.assert_safe(caught.exception)

    async def test_existing_file_unavailable_error_type_is_unchanged(self):
        self.payload = {**self.envelope(), "description": "file not found"}
        with self.assertRaises(bt.FileUnavailableError) as caught:
            await self.telegram.get_file("synthetic-file")
        self.assertEqual(caught.exception.migrate_to_chat_id, NEW_CHAT)
        self.assertEqual(caught.exception.retry_after, 7)
        self.assert_safe(caught.exception)
        with self.assertRaises(bt.FileUnavailableError) as caught:
            await self.bale.get_file("synthetic-file")
        self.assertIsNone(caught.exception.migrate_to_chat_id)
        self.assertEqual(caught.exception.retry_after, 7)
