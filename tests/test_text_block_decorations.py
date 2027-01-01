"""Repeated literal chunk decorations and bound local preparation."""
from itertools import product
import unittest

import batoon as bt
from test_offline_network import block_external_network


class DecoratedPackingTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(block_external_network())

    def test_exact_decorated_unicode_and_old_defaults(self):
        records = ("چای", "کیک", "قهوه")
        options = dict(max_chars=14, separator=" / ", prefix="😀\n", suffix="\n!")
        self.assertEqual(bt.pack_text_blocks(records, **options), ("😀\nچای / کیک\n!", "😀\nقهوه\n!"))
        self.assertEqual(bt.pack_text_blocks(records, max_chars=7), bt.pack_text_blocks(
            records, max_chars=7, prefix="", suffix=""))
        self.assertEqual(bt.pack_text_blocks(("a", "b"), max_chars=9, prefix="😀", suffix="آ",
                                             separator=" ", max_utf8_bytes=8), ("😀aآ", "😀bآ"))
        self.assertEqual(bt.pack_text_blocks(("a", "b"), max_chars=9, prefix="😀", suffix="آ",
                                             separator=" ", max_utf16_units=4), ("😀aآ", "😀bآ"))
        self.assertEqual(bt.pack_text_blocks(("a", "b"), max_chars=9, prefix=" ", suffix=" ",
                                             separator=""), (" ab ",))

    def test_invalid_and_aggregate_output_bounds(self):
        class OtherText(str):
            pass
        for invalid in (None, 1, OtherText("text"), "\ud800", "x" * 65537):
            for key in ("prefix", "suffix"):
                with self.assertRaises((TypeError, ValueError)):
                    bt.pack_text_blocks((), max_chars=5, **{key: invalid})
        self.assertEqual(bt.pack_text_blocks((), max_chars=1, prefix="long", suffix="long"), ())
        for options in (dict(max_chars=2, prefix="ab"), dict(max_chars=10, prefix="😀", max_utf8_bytes=4),
                        dict(max_chars=10, suffix="😀", max_utf16_units=2)):
            with self.assertRaises(ValueError):
                bt.pack_text_blocks(("a",), **options)
        with self.assertRaises(ValueError):
            bt.pack_text_blocks(("a", "b" * 9), max_chars=10, prefix="ab")
        with self.assertRaises(ValueError):
            bt.pack_text_blocks(("ok", " "), max_chars=100, prefix="title")
        # Repeated literals cannot inflate the total output beyond local bounds.
        p = "a" * 32767
        self.assertEqual(bt.pack_text_blocks(("x", "y"), max_chars=32768, prefix=p),
                         (p + "x", p + "y"))
        with self.assertRaises(ValueError):
            bt.pack_text_blocks(("x", "y", "z"), max_chars=32768, prefix=p)
        p = "😀" * 16383
        self.assertEqual(bt.pack_text_blocks(("x", "y", "z", "w"), max_chars=16384, prefix=p),
                         tuple(p + letter for letter in "xyzw"))
        with self.assertRaises(ValueError):
            bt.pack_text_blocks(("x", "y", "z", "w", "v"), max_chars=16384, prefix=p)

    def test_greedy_matches_exhaustive_partitions_with_all_budgets(self):
        for blocks in product(("A", "آ", "😀"), repeat=3):
            for prefix, suffix, sep in (("😀", "", " "), ("", "آ", "😀"), ("x", "z", "")):
                for c, b, u in ((3, 5, 4), (5, 9, 6), (8, 15, 10)):
                    candidates = []
                    for cuts in product((False, True), repeat=2):
                        first = 0
                        parts = []
                        sizes = []
                        for i, cut in enumerate(cuts + (True,), 1):
                            if cut:
                                parts.append(prefix + sep.join(blocks[first:i]) + suffix)
                                sizes.append(i - first)
                                first = i
                        if all(len(t) <= c and len(t.encode("utf-8")) <= b
                               and len(t.encode("utf-16-le")) // 2 <= u for t in parts):
                            candidates.append((tuple(parts), tuple(sizes)))
                    options = dict(prefix=prefix, suffix=suffix, separator=sep, max_chars=c,
                                   max_utf8_bytes=b, max_utf16_units=u)
                    if not candidates:
                        with self.assertRaises(ValueError):
                            bt.pack_text_blocks(blocks, **options)
                    else:
                        expected = min(candidates, key=lambda x: (len(x[0]), tuple(-v for v in x[1])))[0]
                        self.assertEqual(bt.pack_text_blocks(blocks, **options), expected)


class DecoratedReplyTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(block_external_network())

    async def test_bound_replies_remain_idle_and_retained_keyboard_only_final(self):
        for platform in ("bale", "telegram"):
            scenario = bt.OfflineBotScenario(platform=platform)
            async with scenario.bot() as bot:
                message = bt.Message.from_dict(bot, {
                    "message_id": 8, "date": 1, "chat": {"id": -42, "type": "supergroup"},
                    "message_thread_id": 7, "text": "/products",
                })
                handle = bt.MessageHandle.from_message(message)
                for target in (message, handle):
                    keyboard = bt.InlineKeyboard().row(bt.InlineButton.callback("Next", "next"))
                    batch = target.prepare_reply_text_blocks(("Tea", "Cake"), max_chars=11,
                        prefix="List: ", suffix="!", final_inline_keyboard=keyboard)
                    self.assertEqual(batch.preview().parts, ("List: Tea!", "List: Cake!"))
                    self.assertEqual(batch.preview().final_inline_keyboard_part_index, 1)
                    self.assertEqual(batch.progress, bt.TextSendProgress("idle", 2, 0, 0))
                    self.assertEqual((batch._chat, batch._topic, batch._reply), (-42, 7, 8))
                    with self.assertRaises(ValueError):
                        target.prepare_reply_text_blocks(("x",) * 65, max_chars=2, prefix="!")
                self.assertEqual(scenario.matched_count, 0)


if __name__ == "__main__":
    unittest.main()
