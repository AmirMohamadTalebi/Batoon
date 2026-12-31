"""Same-Bot typed Bale menu writes reject overlap without a second request."""
import asyncio
import json
import unittest

import httpx

import batoon as bt
from test_offline_network import block_external_network


_MENU = [bt.BotCommand("help", "help text")]


def _reply(value, *, status=200):
    return httpx.Response(status, json={"ok": status < 400, "result": value})


class BaleCommandMenuLeaseTests(unittest.IsolatedAsyncioTestCase):
    async def test_typed_set_and_delete_share_one_lease_with_app(self):
        for first_op in ("set", "delete"):
            entered, resume = asyncio.Event(), asyncio.Event()
            requests = []

            async def serve(request):
                method = request.url.path.rsplit("/", 1)[-1]
                requests.append((method, json.loads(request.content)))
                if len(requests) == 1:
                    entered.set()
                    await resume.wait()
                return _reply(True if method != "getMyCommands" else [])

            with self.subTest(first_op=first_op), block_external_network():
                async with httpx.AsyncClient(transport=httpx.MockTransport(serve), trust_env=False) as http:
                    bot = bt.Bot("SYNTHETIC-PRIVATE-TOKEN", http_client=http)
                    other = bt.Bot("SYNTHETIC-PRIVATE-TOKEN", http_client=http)
                    app = bt.App(bot)
                    first = asyncio.create_task(
                        bot.set_my_commands(_MENU) if first_op == "set" else bot.delete_my_commands()
                    )
                    try:
                        await asyncio.wait_for(entered.wait(), timeout=1)
                        for attempt in (
                            lambda: app.publish_command_menu(clear_if_empty=True),
                            lambda: bot.set_my_commands(_MENU),
                            lambda: asyncio.to_thread(lambda: asyncio.run(bot.delete_my_commands())),
                        ):
                            with self.assertRaisesRegex(RuntimeError, "already in progress") as caught:
                                await asyncio.wait_for(attempt(), timeout=1)
                            self.assertNotIn("SYNTHETIC-PRIVATE-TOKEN", str(caught.exception))
                        self.assertEqual(len(requests), 1)
                        # Read-only typed calls, raw writes and another Bot are outside the lease.
                        self.assertEqual(await bot.get_my_commands(), [])
                        self.assertIs(await bot.call("deleteMyCommands"), True)
                        self.assertIs(await other.set_my_commands(_MENU), True)
                    finally:
                        resume.set()
                        self.assertIs(await asyncio.wait_for(first, timeout=1), True)
                    self.assertIs(await bot.delete_my_commands(), True)
            self.assertEqual([method for method, _ in requests], [
                "setMyCommands" if first_op == "set" else "deleteMyCommands",
                "getMyCommands", "deleteMyCommands", "setMyCommands", "deleteMyCommands",
            ])

    async def test_cancellation_releases_lease_for_next_write(self):
        entered, resume = asyncio.Event(), asyncio.Event()
        calls = []

        async def serve(request):
            calls.append(request.url.path.rsplit("/", 1)[-1])
            if len(calls) == 1:
                entered.set()
                await resume.wait()
            return _reply(True)

        with block_external_network():
            async with httpx.AsyncClient(transport=httpx.MockTransport(serve), trust_env=False) as http:
                bot = bt.Bot("SYNTHETIC", http_client=http)
                active = asyncio.create_task(bot.set_my_commands(_MENU))
                try:
                    await asyncio.wait_for(entered.wait(), timeout=1)
                    active.cancel()
                    with self.assertRaises(asyncio.CancelledError):
                        await asyncio.wait_for(active, timeout=1)
                    self.assertIs(await bot.delete_my_commands(), True)
                finally:
                    resume.set()
                    await asyncio.gather(active, return_exceptions=True)
        self.assertEqual(calls, ["setMyCommands", "deleteMyCommands"])

    async def test_invalid_results_transport_failures_and_false_leave_no_lease(self):
        outcomes = iter((False, 1, 503, httpx.ReadTimeout, True))

        def serve(request):
            outcome = next(outcomes)
            if outcome is httpx.ReadTimeout:
                raise httpx.ReadTimeout("private-marker", request=request)
            return _reply(outcome) if outcome != 503 else _reply(None, status=503)

        with block_external_network():
            async with httpx.AsyncClient(transport=httpx.MockTransport(serve), trust_env=False) as http:
                bot = bt.Bot("SYNTHETIC", http_client=http)
                self.assertIs(await bot.delete_my_commands(), False)
                for error in (bt.ResponseError, bt.APIError, bt.NetworkError):
                    with self.assertRaises(error):
                        await bot.set_my_commands(_MENU)
                self.assertIs(await bot.delete_my_commands(), True)

    async def test_telegram_and_structural_uninitialized_subclass_still_overlap(self):
        for adapter in (False, True):
            entered, resume = asyncio.Event(), asyncio.Event()
            calls = []

            async def result(method):
                calls.append(method)
                if len(calls) == 1:
                    entered.set()
                    await resume.wait()
                return True

            class LegacyBot(bt.Bot):
                def __init__(self):
                    pass

                async def call(self, method, **params):
                    return await result(method)

            async def serve(request):
                return _reply(await result(request.url.path.rsplit("/", 1)[-1]))

            with self.subTest(adapter=adapter), block_external_network():
                async with httpx.AsyncClient(transport=httpx.MockTransport(serve), trust_env=False) as http:
                    bot = LegacyBot() if adapter else bt.Bot("SYNTHETIC", http_client=http, platform="telegram")
                    active = asyncio.create_task(bot.set_my_commands(_MENU))
                    try:
                        await asyncio.wait_for(entered.wait(), timeout=1)
                        self.assertIs(await asyncio.wait_for(bot.delete_my_commands(), timeout=1), True)
                    finally:
                        resume.set()
                        self.assertIs(await asyncio.wait_for(active, timeout=1), True)
            self.assertEqual(calls, ["setMyCommands", "deleteMyCommands"])
