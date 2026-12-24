import unittest
from unittest.mock import AsyncMock
import batoon as bt

class CommandTargetPropertyTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot=AsyncMock(spec=bt.Bot)
        self.app=bt.App(self.bot)

    def message(self, text=None, caption=None):
        return bt.Message.from_dict(self.bot,{"message_id":2,"chat":{"id":42},"text":text,"caption":caption})

    def test_exact_native_spelling_and_independent_fields(self):
        m=self.message("/Upload@MyBot ۱۲", "/عکس@OtherBot توضیح")
        self.assertEqual(m.command_target,("Upload","MyBot"))
        self.assertEqual(m.caption_command_target,("عکس","OtherBot"))
        for raw,expected in (("/help",("help",None)),("/a/b 1",("a/b",None)),
                             ("/Help@بوت 1",("Help","بوت")),("/help \"unclosed",("help",None))):
            self.assertEqual(self.message(text=raw).command_target,expected)
            self.assertEqual(self.message(caption=raw).caption_command_target,expected)
        self.assertIsNone(self.message(text="plain",caption="/help").command_target)
        self.assertIsNone(self.message(text="/help",caption="plain").caption_command_target)
        self.assertEqual(self.bot.mock_calls,[])

    def test_invalid_unicode_syntax_type_and_size(self):
        class StrSubclass(str):
            pass
        for raw in (None,True,{},"", " /help", "/", "/ help", "/help@", "/help@a@b", "/help@a/b",
                    "/help@a:b", "/bad\ud800", "/help PRIVATE\ud800", StrSubclass("/help"), "/x "+"😀"*4094):
            self.assertIsNone(self.message(text=raw).command_target)
            self.assertIsNone(self.message(caption=raw).caption_command_target)
        maximum="/x "+"😀"*4093
        self.assertEqual(self.message(text=maximum).command_target,("x",None))
        self.assertEqual(self.message(caption=maximum).caption_command_target,("x",None))
        self.assertEqual(self.bot.mock_calls,[])

    def test_native_target_does_not_change_custom_ordinary_command_seam(self):
        class Custom(bt.Message):
            def _command_parts(self):
                return ("custom", "argument")
        m=Custom(2,bt.Chat(42),"/Actual@MyBot",{"caption":"/Caption@OtherBot"},self.bot)
        self.assertEqual(m.command_target,("Actual","MyBot"))
        self.assertEqual(m.caption_command_target,("Caption","OtherBot"))
        self.assertEqual(m.command_args,"argument")

    async def test_real_fallback_inspects_target_without_rerouting(self):
        command=AsyncMock()
        seen=[]
        self.app.command("upload")(command)
        @self.app.on_message
        async def fallback(message):
            seen.append((message.command_target,message.caption_command_target))
        await self.app.dispatch({"update_id":1,"message":self.message("/Upload@OtherBot ۱۲","/caption").raw},username="MyBot")
        await self.app.dispatch({"update_id":2,"message":self.message("/upload@MyBot").raw},username="mybot")
        self.assertEqual(seen,[(('Upload','OtherBot'),('caption',None))])
        command.assert_awaited_once()
        self.assertEqual(self.bot.mock_calls,[])
