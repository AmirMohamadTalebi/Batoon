"""Offline response-boundary tests; no requests leave MockTransport."""
import unittest

import httpx
import batoon as bt


class EnvelopeBoundaryTests(unittest.IsolatedAsyncioTestCase):
    async def test_nonfinal_success_status_never_confirms_typed_action_or_follows_location(self):
        for status in (101, 302, 304, 600):
            seen = []
            def fake(request):
                seen.append(request.url.path.rsplit("/",1)[-1])
                return httpx.Response(status, headers={"Location":"https://example.invalid/private-marker"},
                                      json={"ok":True,"result":True,"description":"private-marker"})
            async with httpx.AsyncClient(transport=httpx.MockTransport(fake), follow_redirects=False) as http:
                with self.subTest(status=status), self.assertRaises(bt.ResponseError) as ctx:
                    await bt.Bot("TEST",http_client=http).delete_webhook()
                self.assertIn(str(status), str(ctx.exception))
                self.assertNotIn("private-marker", str(ctx.exception))
                self.assertEqual(seen, ["deleteWebhook"])
                self.assertFalse(http.follow_redirects)

    async def test_explicit_client_redirect_policy_still_applies_before_final_envelope(self):
        calls = []
        def fake(request):
            calls.append(request.method)
            if len(calls) == 1:
                return httpx.Response(307,headers={"Location":"/synthetic-final"})
            return httpx.Response(200,json={"ok":True,"result":{"id":7}})
        async with httpx.AsyncClient(transport=httpx.MockTransport(fake),follow_redirects=True) as http:
            self.assertEqual(await bt.Bot("TEST",http_client=http).get_me(), {"id":7})
            self.assertEqual(calls,["POST","POST"])
            self.assertTrue(http.follow_redirects)

    async def test_raw_method_type_invalid_pre_http_and_valid_shapes_preserved(self):
        seen = []
        def fake(request):
            seen.append(request.url.path.rsplit("/",1)[-1])
            return httpx.Response(200,json={"ok":True,"result":None})
        async with httpx.AsyncClient(transport=httpx.MockTransport(fake)) as http:
            bot = bt.Bot("TEST",http_client=http)
            for bad in (None, 4, b"getMe", True):
                with self.assertRaises(TypeError):
                    await bot.call(bad)
            for bad in ("", "نام", "two/methods"):
                with self.assertRaises(ValueError):
                    await bot.call(bad)
            self.assertEqual(seen,[])
            self.assertIsNone(await bot.call("NewMixedMethod7"))
            self.assertEqual(seen,["NewMixedMethod7"])

    async def test_get_me_partial_dict_preserved_nonobject_result_rejected(self):
        for value in ({"id":7}, {}, {"future_field":7}, None, [], True, "private-marker"):
            def fake(request):
                return httpx.Response(200,json={"ok":True,"result":value})
            async with httpx.AsyncClient(transport=httpx.MockTransport(fake)) as http:
                bot=bt.Bot("TEST",http_client=http)
                if isinstance(value,dict):
                    self.assertEqual(await bot.get_me(),value)
                else:
                    with self.assertRaises(bt.ResponseError) as ctx:
                        await bot.get_me()
                    self.assertNotIn("private-marker",str(ctx.exception))

    async def test_invalid_webhook_and_identity_preflights_stop_before_poll(self):
        for hook, me, expected in (
            *((v, {}, ["getWebhookInfo"]) for v in (None, [], {}, {"url":None}, {"url":False}, {"url":" \n "},
                                                      {"url":{"private-marker":True}})),
            ({"url":""}, [], ["getWebhookInfo","getMe"]),
            ({"url":""}, None, ["getWebhookInfo","getMe"]),
        ):
            calls = []
            def fake(req):
                name=req.url.path.rsplit("/",1)[-1];calls.append(name)
                self.assertIn(name, ("getWebhookInfo","getMe"))
                return httpx.Response(200,json={"ok":True,"result":hook if name=="getWebhookInfo" else me})
            async with httpx.AsyncClient(transport=httpx.MockTransport(fake)) as http:
                bot=bt.Bot("TEST",http_client=http)
                with self.assertRaises(bt.ResponseError) as ctx:
                    await bt.App(bot).start()
                self.assertNotIn("private-marker",str(ctx.exception))
                self.assertEqual(calls,expected)
                if len(expected)==1:
                    with self.assertRaises(bt.ResponseError):
                        await bot.get_webhook_info()
