import unittest
from unittest.mock import AsyncMock
import batoon as bt

class CaptionCommandIntArgTests(unittest.TestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)

    def message(self, caption=None, text=None):
        return bt.Message.from_dict(self.bot, {"message_id": 2, "chat": {"id": 42}, "caption": caption, "text": text})

    def test_exact_unicode_decimal_and_bounds(self):
        for caption, value in (("/document ۱۲",12),("/document +١۲",12),("/document -۱۲",-12),
                               ("/DOCUMENT@MyBot ۰",0),("/document ۰۰۱",1),("/a/b ９",9),("/document " + "9"*64,int("9"*64))):
            m = self.message(caption)
            self.assertEqual(m.caption_command_int_arg(), value)
            self.assertEqual(m.caption_command_int_arg(minimum=value, maximum=value), value)
            self.assertIsNone(m.caption_command_int_arg(minimum=value+1))
            self.assertIsNone(m.caption_command_int_arg(maximum=value-1))
        self.assertEqual(self.bot.mock_calls, [])

    def test_invalid_missing_caption_never_falls_back_to_text(self):
        class CustomText(str):
            def startswith(self, *args, **kwargs):
                raise AssertionError('custom string hook must not run')
            def split(self, *args, **kwargs):
                raise AssertionError('custom string hook must not run')
        for caption in (None, {}, "document 12", "/ 12", "/doc@ 12", "/doc@wrong@bot 12", "/doc\ud800 12",
                        "/document", "/document +", "/document −۱۲", "/document 12.0", "/document 1e2",
                        "/document 1 2", "/document 1_2", "/document ²", "/document １２x", "/document " + "9"*65,
                        '/document "۱۲"', CustomText('/document 12')):
            self.assertIsNone(self.message(caption, text="/text 77").caption_command_int_arg())
        self.assertEqual(self.message("/doc 12", text="/text 77").command_int_arg(),77)
        self.assertEqual(self.message("/doc 12", text="/text 77").caption_command_int_arg(),12)

    def test_bound_errors_precede_caption_read(self):
        class Custom(bt.Message):
            @property
            def caption(self):
                raise AssertionError("Caption must not be read for invalid bounds.")
        m = Custom(2,bt.Chat(42),None,{},self.bot)
        for bounds in ({"minimum":True},{"maximum":"12"},{"minimum":False,"maximum":1}):
            with self.assertRaises(TypeError):
                m.caption_command_int_arg(**bounds)
        with self.assertRaises(ValueError):
            m.caption_command_int_arg(minimum=2, maximum=1)

    def test_caption_read_once_and_ordinary_custom_seam_unchanged(self):
        class Custom(bt.Message):
            reads = 0
            @property
            def caption(self):
                type(self).reads += 1
                return "/doc ۱۲"
            def _command_parts(self):
                return ("custom", "ignored")
            @property
            def command_args(self):
                return "۷۷"
        m = Custom(2,bt.Chat(42),None,{},self.bot)
        self.assertEqual(m.caption_command_int_arg(),12)
        self.assertEqual(Custom.reads,1)
        self.assertEqual(m.command_int_arg(),77)
        self.assertEqual(Custom.reads,1)
