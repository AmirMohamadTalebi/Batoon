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
