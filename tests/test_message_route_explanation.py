"""One-pass local message route explanation with opt-in native handler name."""
from dataclasses import FrozenInstanceError
import unittest
from unittest.mock import AsyncMock, Mock, patch

import batoon as bt


class MessageRouteExplanationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot=AsyncMock(spec=bt.Bot)
        self.app=bt.App(self.bot)

    def msg(self,text):
        return bt.Message(9,bt.Chat(42,"private"),text,{},self.bot)

    async def test_native_targeted_alias_and_default_name_privacy(self):
        guard=Mock(return_value=True)
        other=Mock(return_value=True)
        handled=[]
        @self.app.command("help",aliases="guide",filter=bt.filters.MessageFilter(guard))
        async def PrivateHelpHandler(message):
            handled.append(message)
        @self.app.on_message(bt.filters.MessageFilter(other))
        async def skipped(_):
            self.fail("unexpected route")
        message=self.msg("/guide@MyBot confidential-argument")
        selected=self.app.explain_message_route(message,username="mybot")
        self.assertEqual(selected.reason,"command")
        self.assertEqual(selected.route.command,bt.CommandRoute("guide","help",True))
        self.assertFalse(selected.edited)
        self.assertIsNone(selected.handler_name)
        guard.assert_called_once_with(message)
        guard.reset_mock()
        report=self.app.explain_message_route(message,username="mybot",include_handler_name=True)
        self.assertEqual(report.handler_name,"PrivateHelpHandler")
        self.assertEqual(report.route,selected.route)
        self.assertNotIn("PrivateHelpHandler",repr(report))
        self.assertNotIn("confidential-argument",repr(report))
        self.assertNotIn("guide",repr(report))
        with self.assertRaises(FrozenInstanceError):
            report.handler_name="tampered"
        guard.assert_called_once_with(message)
        other.assert_not_called()
        self.assertEqual(handled,[])
        guard.reset_mock()
        await self.app.dispatch(bt.Update(1,message,{}),username="mybot")
        guard.assert_called_once_with(message)
        self.assertEqual(handled,[message])
        other.assert_not_called()
        self.assertEqual(self.bot.mock_calls,[])

    async def test_declined_command_explains_actual_first_matching_filter(self):
        calls=[]
        def decline(message):
            calls.append("command")
            return False
        def first(message):
            calls.append("first")
            return False
        def second(message):
            calls.append("second")
            return True
        def skipped(message):
            raise AssertionError("a later predicate must not execute")
        @self.app.command("help",filter=bt.filters.MessageFilter(decline))
        async def command_handler(_):
            self.fail("preview executed handler")
        @self.app.on_message(bt.filters.MessageFilter(first))
        async def first_handler(_):
            self.fail("preview executed handler")
        @self.app.on_message(bt.filters.MessageFilter(second))
        async def handle_support(_):
            self.fail("preview executed handler")
        @self.app.on_message(bt.filters.MessageFilter(skipped))
        async def last_handler(_):
            self.fail("preview executed handler")
        report=self.app.explain_message_route(self.msg("/help"),include_handler_name=True)
        self.assertEqual(report.reason,"filtered")
        self.assertEqual(report.route,bt.MessageRoute("filtered",filter_position=2))
        self.assertEqual(report.handler_name,"handle_support")
        self.assertEqual(calls,["command","first","second"])
        self.assertEqual(self.bot.mock_calls,[])

    async def test_edited_message_and_unhandled_routes(self):
        message=self.msg("/hello")
        report=self.app.explain_message_route(message,edited=True,include_handler_name=True)
        self.assertEqual(report,bt.MessageRouteExplanation("unhandled",None,True,None))
        @self.app.command("hello")
        async def normal(_):
            self.fail("preview executed handler")
        @self.app.on_edited_message()
        async def edited_fallback(_):
            self.fail("preview executed handler")
        report=self.app.explain_message_route(message,edited=True,include_handler_name=True)
        self.assertTrue(report.edited)
        self.assertEqual(report.reason,"fallback")
        self.assertEqual(report.route,bt.MessageRoute("fallback"))
        self.assertEqual(report.handler_name,"edited_fallback")
        @self.app.on_edited_message(bt.filters.text("/hello"))
        async def edited_filter(_):
            self.fail("preview executed handler")
        report=self.app.explain_message_route(message,edited=True,include_handler_name=True)
        self.assertEqual(report.reason,"filtered")
        self.assertEqual(report.handler_name,"edited_filter")
        self.assertEqual(report.route.filter_position,1)
        self.assertEqual(self.app.explain_message_route(message).reason,"command")
        self.assertEqual(self.bot.mock_calls,[])

    async def test_native_method_opaque_and_unusable_names(self):
        class Hostile:
            @property
            def __name__(self):
                raise AssertionError("arbitrary callable name accessed")
            async def __call__(self,message):
                self.fail("preview executed handler")
        class Handler:
            async def NamedMethod(self,message):
                raise AssertionError("preview executed method")
        async def bad_name(message):
            raise AssertionError("preview executed handler")
        bad_name.__name__="not a valid name"
        self.app.command("opaque")(Hostile())
        self.app.command("method")(Handler().NamedMethod)
        self.app.command("bad")(bad_name)
        for text,expected in (("/opaque",None),("/method","NamedMethod"),("/bad",None)):
            result=self.app.explain_message_route(self.msg(text),include_handler_name=True)
            self.assertEqual(result.reason,"command")
            self.assertEqual(result.handler_name,expected)
        self.assertEqual(self.bot.mock_calls,[])

    async def test_predicate_registration_uses_same_captured_fallback(self):
        router=self.app.router
        calls=[]
        async def new_handler(_):
            self.fail("preview executed new handler")
        async def original_fallback(_):
            self.fail("preview executed original fallback")
        async def new_fallback(_):
            self.fail("preview executed new fallback")
        async def never(_):
            self.fail("preview executed never handler")
        def register_during_preview(message):
            calls.append("predicate")
            router.on_message(bt.filters.text("target"))(new_handler)
            router.on_message(new_fallback)
            return False
        router.on_message(bt.filters.MessageFilter(register_during_preview))(never)
        router.on_message(original_fallback)
        first=router.explain_message_route(self.msg("target"),include_handler_name=True)
        self.assertEqual((first.reason,first.handler_name),("fallback","original_fallback"))
        self.assertEqual(calls,["predicate"])
        second=router.explain_message_route(self.msg("target"),include_handler_name=True)
        self.assertEqual((second.reason,second.handler_name),("filtered","new_handler"))
        self.assertEqual(second.route.filter_position,2)
        self.assertEqual(calls,["predicate","predicate"])

    async def test_invalid_flags_foreign_owner_and_custom_router_rejected_before_predicates(self):
        condition=Mock(return_value=True)
        async def h(_):pass
        self.app.on_message(bt.filters.MessageFilter(condition))(h)
        for flag in (None,0,1,"true"):
            with self.assertRaises(TypeError):
                self.app.explain_message_route(self.msg("hello"),include_handler_name=flag)
            with self.assertRaises(TypeError):
                self.app.explain_message_route(self.msg("hello"),edited=flag)
        foreign=bt.Message(9,bt.Chat(42,"private"),"hello",{},AsyncMock(spec=bt.Bot))
        with self.assertRaisesRegex(ValueError,"different Bot instance"):
            self.app.explain_message_route(foreign,include_handler_name=True)
        class CustomRouter(bt.Router):
            def message_route_for(self,message,*,username=None,edited=False):
                return bt.MessageRoute("fallback")
        custom=bt.App(self.bot,router=CustomRouter())
        self.assertEqual(custom.message_route_for(self.msg("hello")),bt.MessageRoute("fallback"))
        with self.assertRaises(TypeError):
            custom.explain_message_route(self.msg("hello"),include_handler_name=True)
        self.app.router._select_message_handler=Mock(side_effect=AssertionError("custom private selector"))
        with self.assertRaises(TypeError):
            self.app.explain_message_route(self.msg("hello"))
        condition.assert_not_called()
        self.app.router._select_message_handler.assert_not_called()
        self.assertEqual(self.bot.mock_calls,[])

    async def test_predicate_error_stays_visible_and_does_not_invoke_handler(self):
        predicate=Mock(side_effect=RuntimeError("fixture predicate error"))
        async def h(_):
            self.fail("preview executed handler")
        self.app.on_message(bt.filters.MessageFilter(predicate))(h)
        with self.assertRaisesRegex(RuntimeError,"fixture predicate error"):
            self.app.explain_message_route(self.msg("hello"),include_handler_name=True)
        predicate.assert_called_once()
        self.assertEqual(self.bot.mock_calls,[])


    async def test_router_and_app_dispatch_overrides_reject_before_predicates(self):
        condition=Mock(return_value=True)
        async def handler(_):
            self.fail("preview executed handler")
        self.app.on_message(bt.filters.MessageFilter(condition))(handler)
        message=self.msg("hello")
        for target in (self.app.router,self.app,bt.Router,bt.App):
            with self.subTest(target=type(target).__name__):
                override=AsyncMock(side_effect=AssertionError("preview executed override"))
                with patch.object(target,"dispatch",override):
                    with self.assertRaisesRegex(TypeError,"dispatch"):
                        self.app.explain_message_route(message,include_handler_name=True)
                    if target is self.app.router or target is bt.Router:
                        with self.assertRaisesRegex(TypeError,"dispatch"):
                            self.app.router.explain_message_route(message)
                override.assert_not_called()
        with patch.object(bt.Router,"_select_message_handler",Mock(side_effect=AssertionError("class selector"))):
            with self.assertRaises(TypeError):
                self.app.explain_message_route(message)
        class CustomApp(bt.App):
            async def dispatch(self,update,*,username=None):
                self.fail("custom dispatch executed")
        custom=CustomApp(self.bot,router=self.app.router)
        with self.assertRaisesRegex(TypeError,"dispatch"):
            custom.explain_message_route(message)
        condition.assert_not_called()
        class InheritedApp(bt.App):
            pass
        inherited=InheritedApp(self.bot,router=self.app.router)
        report=inherited.explain_message_route(message,include_handler_name=True)
        self.assertEqual((report.reason,report.handler_name),("filtered","handler"))
        condition.assert_called_once_with(message)
        self.assertEqual(self.bot.mock_calls,[])


    async def test_dynamic_attribute_dispatch_hooks_rejected_without_invoking_them(self):
        condition=Mock(return_value=True)
        async def handler(_):
            self.fail("preview executed handler")
        self.app.on_message(bt.filters.MessageFilter(condition))(handler)
        message=self.msg("hello")
        seen=[]
        alternate=AsyncMock(side_effect=AssertionError("preview executed alternate dispatch"))
        class DynamicApp(bt.App):
            def __getattribute__(self,name):
                if name=="dispatch":
                    seen.append(name)
                    return alternate
                return super().__getattribute__(name)
        dynamic=DynamicApp(self.bot,router=self.app.router)
        with self.assertRaisesRegex(TypeError,"dispatch"):
            dynamic.explain_message_route(message,include_handler_name=True)
        original=object.__getattribute__
        def dynamic_router(router,name):
            if name=="dispatch":
                seen.append(name)
                return alternate
            return original(router,name)
        with patch.object(bt.Router,"__getattribute__",dynamic_router):
            with self.assertRaisesRegex(TypeError,"dispatch"):
                self.app.explain_message_route(message,include_handler_name=True)
        self.assertEqual(seen,[])
        alternate.assert_not_called()
        condition.assert_not_called()
        self.assertEqual(self.bot.mock_calls,[])
