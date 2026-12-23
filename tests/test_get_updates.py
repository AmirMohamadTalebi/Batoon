import json
import unittest

import httpx

import batoon as bt


class GetUpdatesTests(unittest.IsolatedAsyncioTestCase):
    async def test_defaults_do_not_advance_cursor_start_poller_or_change_webhook(self):
        requests = []

        def transport(request):
            requests.append((request.url.path.rsplit("/", 1)[-1], json.loads(request.content)))
            return httpx.Response(200, json={"ok": True, "result": [{"update_id": 0}]})

        async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as http:
            bot = bt.Bot("TEST", http_client=http)
            for _ in range(2):
                batch = await bot.get_updates()
                self.assertEqual([u.update_id for u in batch], [0])
                self.assertIsInstance(batch[0], bt.Update)
        self.assertEqual(requests, [("getUpdates", {}), ("getUpdates", {})])

    async def test_signs_limit_bounds_and_read_deadline(self):
        seen = []

        def transport(request):
            seen.append((json.loads(request.content), request.extensions["timeout"]["read"]))
            return httpx.Response(200, json={"ok": True, "result": []})

        async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as http:
            bot = bt.Bot("TEST", http_client=http)
            for args in ({"offset": 0, "limit": 1, "timeout": 0},
                         {"offset": -1, "limit": 100, "timeout": 35}, {"offset": 13}):
                self.assertEqual(await bot.get_updates(**args), [])
                self.assertEqual(seen[-1][0], args)
        self.assertEqual(len(seen), 3)
        self.assertGreater(seen[1][1], 35)

    async def test_decodes_new_edited_callback_unknown_preserving_order_and_owner(self):
        msg = {"message_id": 11, "chat": {"id": 42}, "text": "hello"}
        bodies = [{"update_id": 4, "edited_message": msg},
                  {"update_id": 3, "message": msg},
                  {"update_id": 5, "callback_query": {"id": "synth", "data": "ok"}},
                  {"update_id": 6, "future_feature": {"title": "synthetic"}}]
        requests = []

        def transport(request):
            method = request.url.path.rsplit("/", 1)[-1]
            requests.append(method)
            results = {"getUpdates": bodies, "sendMessage": msg, "answerCallbackQuery": True}
            return httpx.Response(200, json={"ok": True, "result": results[method]})

        async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as http:
            bot = bt.Bot("TEST", http_client=http)
            batch = await bot.get_updates()
            self.assertEqual([u.update_id for u in batch], [4, 3, 5, 6])
            self.assertEqual([batch[0].edited_message.update_id, batch[1].message.update_id,
                              batch[2].callback_query.update_id], [4, 3, 5])
            self.assertEqual(batch[3].raw, bodies[3])
            await batch[1].message.reply("synthetic")
            self.assertTrue(await batch[2].callback_query.answer())
        self.assertEqual(requests, ["getUpdates", "sendMessage", "answerCallbackQuery"])

    async def test_invalid_arguments_fail_before_http(self):
        async with httpx.AsyncClient(transport=httpx.MockTransport(
            lambda request: self.fail("unexpected request"))) as http:
            bot = bt.Bot("TEST", http_client=http)
            for args, err in (({"limit": 0}, ValueError), ({"limit": 101}, ValueError),
                              ({"timeout": -1}, ValueError), ({"timeout": False}, TypeError),
                              ({"limit": 2.5}, TypeError), ({"offset": True}, TypeError),
                              ({"offset": "1"}, TypeError)):
                with self.subTest(args=args), self.assertRaises(err):
                    await bot.get_updates(**args)

    async def test_malformed_batch_raises_without_partial_results_or_retry(self):
        bad_shapes = [None, {}, [False], [{"update_id": True}], [{"update_id": -1}],
                      [{"update_id": 3, "message": "bad"}],
                      [{"update_id": 3, "message": {"message_id": 1, "chat": {}}}],
                      [{"update_id": 3, "edited_message": {"message_id": False, "chat": {"id": 2}}}],
                      [{"update_id": 3, "callback_query": {"id": 4}}],
                      [{"update_id": 3, "callback_query": {"id": "q", "data": 3}}],
                      [{"update_id": 3, "message": {"message_id": 1, "chat": {"id": 2}, "text": False}}],
                      [{"update_id": 3}, {"secret-synthetic-input": "do-not-echo"}]]
        for bad in bad_shapes:
            count = 0
            def transport(request):
                nonlocal count
                count += 1
                return httpx.Response(200, json={"ok": True, "result": bad})
            async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as http:
                with self.subTest(bad=bad), self.assertRaises(bt.ResponseError) as ctx:
                    await bt.Bot("TEST", http_client=http).get_updates()
                self.assertNotIn("do-not-echo", str(ctx.exception))
                self.assertEqual(count, 1)

    async def test_conflicting_repeat_is_rejected_but_identical_replays_and_raw_are_preserved(self):
        first = {"update_id": 7, "future": {"marker": "private-event", "flag": True}}
        identical = {"future": {"flag": True, "marker": "private-event"}, "update_id": 7}
        alternate = {"update_id": 7, "future": {"marker": "private-event", "flag": 1}}
        batch = [first, identical]

        def serve(request):
            return httpx.Response(200, json={"ok": True, "result": batch})

        async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as http:
            bot = bt.Bot("TEST", http_client=http)
            self.assertEqual([update.raw for update in await bot.get_updates()], [first, identical])
            batch.append(alternate)
            with self.assertRaisesRegex(bt.ResponseError, "conflicting events") as caught:
                await bot.get_updates()
            self.assertNotIn("private-event", str(caught.exception))
            self.assertIsNone(caught.exception.__context__)
            self.assertEqual(await bot.call("getUpdates"), batch)

    async def test_existing_webhook_error_does_not_trigger_reconfiguration(self):
        requests = []
        def transport(request):
            requests.append(request.url.path.rsplit("/", 1)[-1])
            return httpx.Response(409, json={"ok": False, "description": "synthetic conflict"})
        async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as http:
            with self.assertRaises(bt.APIError) as ctx:
                await bt.Bot("TEST", http_client=http).get_updates(timeout=1)
            self.assertEqual(ctx.exception.status_code, 409)
        self.assertEqual(requests, ["getUpdates"])

    async def test_raw_getupdates_case_variants_share_read_margin_without_rewriting_or_retrying(self):
        seen = []
        def serve(req):
            seen.append((req.url.path.rsplit("/", 1)[-1], json.loads(req.content), req.extensions["timeout"].copy()))
            return httpx.Response(200, json={"ok": True, "result": []})

        async with httpx.AsyncClient(transport=httpx.MockTransport(serve), timeout=13.0) as http:
            bot = bt.Bot("TEST", http_client=http)
            for name, delay, read in (("getUpdates",45,50), ("GETUPDATES",45,50),
                                      ("getupdates",0,10), ("gEtUpDaTeS",5,10), ("getUpDaTes",6,11)):
                params = {"timeout": delay, "limit": 2, "offset": 0}
                await bot.call(name, **params)
                self.assertEqual(seen[-1], (name, params, {"connect":10.0,"pool":10.0,"read":read,"write":10.0}))
            for name, params in (("GETUPDATES", {}), ("getupdates", {"timeout":"45"}), ("getMe", {"timeout":45})):
                await bot.call(name, **params)
                self.assertEqual(seen[-1][:2], (name, params))
                self.assertEqual(seen[-1][2]["read"], 13.0)
        self.assertEqual(len(seen), 8)

    async def test_raw_noncanonical_getupdates_error_is_propagated_once(self):
        count = 0
        def fail(req):
            nonlocal count
            count += 1
            self.assertEqual(req.extensions["timeout"]["read"], 50)
            raise httpx.ReadTimeout("synthetic timeout", request=req)
        async with httpx.AsyncClient(transport=httpx.MockTransport(fail), timeout=10) as http:
            with self.assertRaises(bt.NetworkError):
                await bt.Bot("TEST",http_client=http).call("GETUPDATES",timeout=45)
        self.assertEqual(count, 1)
