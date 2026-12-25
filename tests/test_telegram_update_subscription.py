"""Deferred offline fixtures for explicit Telegram update subscriptions."""
import json
import unittest
from unittest.mock import AsyncMock, patch

import httpx
import batoon as bt


class TelegramSubscriptionTests(unittest.IsolatedAsyncioTestCase):
    async def test_manual_receive_and_webhook_omit_or_send_exact_explicit_subscription(self):
        requests = []
        endpoint = "https://example.invalid/hooks"

        def fake_api(request):
            operation = request.url.path.rsplit("/", 1)[-1]
            requests.append((request.url.host, operation, json.loads(request.content)))
            value = [] if operation == "getUpdates" else True
            return httpx.Response(200, json={"ok": True, "result": value})

        async with httpx.AsyncClient(transport=httpx.MockTransport(fake_api), trust_env=False) as http:
            bale = bt.Bot("BALE_SYNTHETIC", http_client=http)
            telegram = bt.Bot("10:TG_SYNTHETIC", http_client=http, platform="telegram")
            await bale.get_updates(timeout=0)
            await telegram.get_updates(timeout=0)
            await telegram.get_updates(allowed_updates=[])
            await telegram.get_updates(offset=10, allowed_updates=("callback_query", "future_event_2"))
            await bale.set_webhook(endpoint)
            await telegram.set_webhook(endpoint)
            await telegram.set_webhook(endpoint, allowed_updates=[])
            await telegram.set_webhook(endpoint, secret_token="synthetic", allowed_updates=["message"])
        self.assertEqual(requests, [
            ("tapi.bale.ai", "getUpdates", {"timeout": 0}),
            ("api.telegram.org", "getUpdates", {"timeout": 0}),
            ("api.telegram.org", "getUpdates", {"allowed_updates": []}),
            ("api.telegram.org", "getUpdates", {"offset": 10, "allowed_updates": ["callback_query", "future_event_2"]}),
            ("tapi.bale.ai", "setWebhook", {"url": endpoint}),
            ("api.telegram.org", "setWebhook", {"url": endpoint}),
            ("api.telegram.org", "setWebhook", {"url": endpoint, "allowed_updates": []}),
            ("api.telegram.org", "setWebhook", {"url": endpoint, "secret_token": "synthetic",
                                               "allowed_updates": ["message"]}),
        ])

    async def test_subscription_validation_before_network_lease_and_client_context(self):
        class HostileList(list):
            def __iter__(self):
                raise AssertionError("unexpected list iteration")

        class HostileText(str):
            def __hash__(self):
                raise AssertionError("unexpected hashing")

        invalid = ("message", {}, True, [1], [HostileText("message")], HostileList(["message"]),
                   ["message", "message"], ["PRIVATE"], ["a" * 65], [""], ["a-b"],
                   ["aé"], ["a\n"], ["9event"], ["a" + str(i) for i in range(65)])

        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda request: self.fail("unexpected request")),
                                     trust_env=False) as http:
            telegram = bt.Bot("10:TG_SYNTHETIC", http_client=http, platform="telegram")
            bale = bt.Bot("BALE_SYNTHETIC", http_client=http)
            app = bt.App(telegram)
            # Pure local configuration validation doesn't acquire a lease or make requests.
            app.validate_polling_configuration(allowed_updates=("message", "future_event_2"))
            for value in invalid:
                with self.assertRaises((TypeError, ValueError)) as caught:
                    app.validate_polling_configuration(allowed_updates=value)
                self.assertNotIn("PRIVATE", str(caught.exception))
            with self.assertRaisesRegex(ValueError, "only for Telegram"):
                bt.App(bale).validate_polling_configuration(allowed_updates=[])
            with patch.object(telegram, "_polling_lease", side_effect=AssertionError("unexpected lease")), \
                 patch.object(bt.Bot, "__aenter__", side_effect=AssertionError("unexpected context entry")):
                for value in invalid:
                    for invoke in (
                        lambda: telegram.get_updates(allowed_updates=value),
                        lambda: telegram.set_webhook("https://example.invalid/hooks", allowed_updates=value),
                        lambda: app.start(allowed_updates=value),
                        lambda: bt.start_polling(telegram, bt.Router(), allowed_updates=value),
                    ):
                        with self.assertRaises((ValueError, TypeError)):
                            await invoke()
            for invoke in (
                lambda: bale.get_updates(allowed_updates=[]),
                lambda: bale.set_webhook("https://example.invalid/hooks", allowed_updates=[]),
                lambda: bt.App(bale).start(allowed_updates=[]),
                lambda: telegram.set_webhook("", allowed_updates=[]),
            ):
                with self.assertRaises(ValueError):
                    await invoke()
            self.assertFalse(http.is_closed)

    async def test_snapshot_is_bounded_even_if_list_grows_after_length_check(self):
        from itertools import islice
        source = ["message"]

        def grow_before_snapshot(value, stop):
            # Deterministically simulate growth after the initial len() check;
            # verify the production snapshot caps iteration at limit plus one.
            self.assertIs(value, source)
            self.assertEqual(stop, 65)
            source.extend(f"future_{n}" for n in range(100))
            return islice(value, stop)

        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda request: self.fail("unexpected request")),
                                     trust_env=False) as http:
            bot = bt.Bot("10:TG_SYNTHETIC", http_client=http, platform="telegram")
            with patch("batoon.client.islice", side_effect=grow_before_snapshot) as limited:
                with self.assertRaisesRegex(ValueError, "at most 64"):
                    await bot.get_updates(allowed_updates=source)
            limited.assert_called_once_with(source, 65)

    async def test_managed_polling_snapshots_subscription_and_does_not_local_filter_queued_event(self):
        source = ["callback_query"]
        requests = []
        seen = []

        def fake_api(request):
            method = request.url.path.rsplit("/", 1)[-1]
            body = json.loads(request.content)
            requests.append((method, body))
            if method == "getWebhookInfo":
                # Caller mutation after polling bootstrap must not affect subscription.
                source[:] = ["message"]
                result = {"url": ""}
            elif method == "getMe":
                result = {"id": 7, "is_bot": True, "username": "SyntheticBot"}
            elif method == "getUpdates" and len(requests) == 3:
                # The older queued event still arrives despite the new subscription.
                result = [{"update_id": 8, "message": {"message_id": 42, "chat": {"id": 17},
                                                       "text": "old queued message"}}]
            elif method == "getUpdates":
                return httpx.Response(400, json={"ok": False, "error_code": 400, "description": "stop fixture"})
            else:
                self.fail("unexpected request")
            return httpx.Response(200, json={"ok": True, "result": result})

        async with httpx.AsyncClient(transport=httpx.MockTransport(fake_api), trust_env=False) as http:
            bot = bt.Bot("10:TG_SYNTHETIC", http_client=http, platform="telegram")
            app = bt.App(bot)

            @app.on_message
            async def receive(message):
                seen.append(message.text)

            with self.assertRaises(bt.APIError):
                await app.start(allowed_updates=source)
            self.assertFalse(http.is_closed)
        self.assertEqual(seen, ["old queued message"])
        self.assertEqual(requests, [
            ("getWebhookInfo", {}), ("getMe", {}),
            ("getUpdates", {"timeout": 20, "allowed_updates": ["callback_query"]}),
            ("getUpdates", {"timeout": 20, "offset": 9, "allowed_updates": ["callback_query"]}),
        ])


class TelegramSubscriptionSyncEntryTests(unittest.TestCase):
    def test_run_entry_points_forward_explicit_empty_tuple_only(self):
        # Native Bot with mock transport; _managed_polling is patched before execution.
        http = httpx.AsyncClient(transport=httpx.MockTransport(lambda request: self.fail("unexpected request")),
                                 trust_env=False)
        bot = bt.Bot("10:TG_SYNTHETIC", http_client=http, platform="telegram")
        try:
            with patch("batoon.router._managed_polling", new_callable=AsyncMock) as start:
                bt.run_polling(bot, bt.Router(), allowed_updates=[])
                self.assertEqual(start.await_args.kwargs["allowed_updates"], ())
                bt.run_polling(bot, bt.Router())
                self.assertNotIn("allowed_updates", start.await_args.kwargs)
            with patch("batoon.app.run_polling") as run:
                app = bt.App(bot)
                app.run(allowed_updates=["message"])
                self.assertEqual(run.call_args.kwargs["allowed_updates"], ("message",))
                app.run()
                self.assertNotIn("allowed_updates", run.call_args.kwargs)
        finally:
            # Close the injected local test client, without starting polling.
            import asyncio
            asyncio.run(http.aclose())
