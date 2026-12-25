import copy
from dataclasses import FrozenInstanceError
import unittest
from unittest.mock import AsyncMock
import batoon as bt


class CallbackRouteExplanationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot=AsyncMock(spec=bt.Bot)
        self.app=bt.App(self.bot)

    def check(self,data,reason,route,has_fallback):
        result=self.app.explain_callback_route(data)
        self.assertEqual((result.reason,result.route,result.has_fallback),(reason,route,has_fallback))
        self.assertEqual(result.route,self.app.callback_route_for(data))
        self.assertNotIn("PRIVATE",repr(result))
        return result

    def test_missing_invalid_unregistered_and_fallback_flags(self):
        cases=((None,"missing_data"),("","unregistered"),("PRIVATE","unregistered"),
               ("x"*65,"invalid_data"),("😀"*17,"invalid_data"),("PRIVATE\ud800","invalid_data"))
        for data,reason in cases:
            self.check(data,reason,None,False)
        fallback=AsyncMock()
        self.app.on_callback(fallback)
        for data,reason in cases:
            self.check(data,reason,"fallback",True)
        fallback.assert_not_awaited()
        self.assertEqual(self.bot.mock_calls,[])

    def test_exact_priority_group_legacy_empty_and_boundaries(self):
        exact,group,empty,fallback=AsyncMock(),AsyncMock(),AsyncMock(),AsyncMock()
        self.app.callback("PRIVATE:exact")(exact)
        self.app.callback_group("PRIVATE")(group)
        self.app.callback("")(empty)
        self.app.on_callback(fallback)
        self.check("PRIVATE:exact","exact","exact",True)
        self.check("PRIVATE:value","group","group",True)
        self.check("PRIVATE:","unregistered","fallback",True)
        self.check("","exact","exact",True)
        self.check(None,"missing_data","fallback",True)
        self.app.callback("😀"*16)(exact)
        self.check("😀"*16,"exact","exact",True)
        self.check("😀"*17,"invalid_data","fallback",True)
        for handler in (exact,group,empty,fallback):
            handler.assert_not_awaited()

    def test_wrong_type_and_safe_string_subclass(self):
        class HostileString(str):
            def __str__(self):
                raise AssertionError("custom str hook")
            def __hash__(self):
                raise AssertionError("custom hash hook")
        self.app.callback("PRIVATE")(AsyncMock())
        self.check(HostileString("PRIVATE"),"exact","exact",False)
        for bad in (True,7,[],{}):
            with self.assertRaises(TypeError):
                self.app.explain_callback_route(bad)

    async def test_real_native_dispatch_unchanged(self):
        exact,group,fallback=AsyncMock(),AsyncMock(),AsyncMock()
        self.app.callback("PRIVATE:exact")(exact)
        self.app.callback_group("PRIVATE")(group)
        self.app.on_callback(fallback)
        for data,reason,route in (("PRIVATE:exact","exact","exact"),("PRIVATE:value","group","group"),
                                  (None,"missing_data","fallback"),("x"*65,"invalid_data","fallback"),
                                  ("other","unregistered","fallback")):
            self.check(data,reason,route,True)
            await self.app.dispatch({"update_id":1,"callback_query":{"id":"PRIVATE-ID","data":data}})
        self.assertEqual((exact.await_count,group.await_count,fallback.await_count),(1,1,3))
        self.assertEqual(self.bot.mock_calls,[])

    def test_native_only_new_api_legacy_custom_router_and_immutable_result(self):
        class CustomRouter(bt.Router):
            def callback_route_for(self,data):
                return "fallback"
        custom=bt.App(self.bot,router=CustomRouter())
        self.assertEqual(custom.callback_route_for("PRIVATE"),"fallback")
        with self.assertRaises(TypeError):
            custom.explain_callback_route("PRIVATE")
        result=self.check("PRIVATE","unregistered",None,False)
        self.assertIs(copy.copy(result),result)
        self.assertIs(copy.deepcopy(result),result)
        with self.assertRaises(FrozenInstanceError):
            result.reason="exact"
        for operation in (lambda:result.__init__(),lambda:result.__setstate__([]),lambda:bt.CallbackRouteExplanation()):
            with self.assertRaises(TypeError):
                operation()
        self.assertEqual(result.reason,"unregistered")

    def test_handler_name_is_opt_in_for_exact_group_and_fallback(self):
        async def PRIVATE_exact(callback):
            raise AssertionError("diagnostic executed exact handler")

        async def PRIVATE_group(callback, value):
            raise AssertionError("diagnostic executed group handler")

        class Fallback:
            async def PRIVATE_fallback(self, callback):
                raise AssertionError("diagnostic executed fallback handler")

        self.app.callback("PRIVATE:exact")(PRIVATE_exact)
        self.app.callback_group("PRIVATE")(PRIVATE_group)
        self.app.on_callback(Fallback().PRIVATE_fallback)
        for data, route, name in (
            ("PRIVATE:exact", "exact", "PRIVATE_exact"),
            ("PRIVATE:group", "group", "PRIVATE_group"),
            ("PRIVATE-unregistered", "fallback", "PRIVATE_fallback"),
            (None, "fallback", "PRIVATE_fallback"),
            ("x" * 65, "fallback", "PRIVATE_fallback"),
        ):
            with self.subTest(route=route):
                self.assertIsNone(self.app.explain_callback_route(data).handler_name)
                report = self.app.explain_callback_route(data, include_handler_name=True)
                self.assertEqual((report.route, report.handler_name), (route, name))
                self.assertNotIn("PRIVATE", repr(report))
                self.assertIs(copy.copy(report), report)
                with self.assertRaises(FrozenInstanceError):
                    report.handler_name = "changed"
        for bad_flag in (0, 1, None, "true"):
            with self.assertRaises(TypeError):
                self.app.explain_callback_route("PRIVATE:exact", include_handler_name=bad_flag)
        self.assertEqual(self.bot.mock_calls, [])

    def test_handler_names_skip_custom_callables_and_non_identifier_names(self):
        class Hostile:
            @property
            def __name__(self):
                raise AssertionError("callable __name__ was read")

            async def __call__(self, callback):
                raise AssertionError("diagnostic executed callable")

        async def weird_name(callback):
            raise AssertionError("diagnostic executed handler")

        weird_name.__name__ = "not a simple name"
        self.app.callback("hostile")(Hostile())
        self.app.callback("weird")(weird_name)
        for data, route in (("hostile", "exact"), ("weird", "exact"), ("missing", None)):
            report = self.app.router.explain_callback_route(data, include_handler_name=True)
            self.assertEqual(report.route, route)
            self.assertIsNone(report.handler_name)
        self.assertEqual(self.bot.mock_calls, [])
