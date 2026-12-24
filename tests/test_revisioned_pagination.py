import unittest

import batoon as bt


def inventory():
    return [bt.InlineButton.callback_group("کالا", "item", n) for n in range(1, 6)]


class RevisionedPaginationTests(unittest.TestCase):
    def test_revisioned_navigation_and_local_decode(self):
        items = inventory()
        codec = bt.CallbackRevision("page", revision=3, minimum=1, maximum=3)
        keyboard = bt.InlineKeyboard.paginate_revisioned(
            items, codec=codec, page=2, page_size=2, columns=2,
            previous_text="قبلی", next_text="بعدی"
        )
        expected = {"inline_keyboard": [
            [button.to_dict() for button in items[2:4]],
            [{"text": "قبلی", "callback_data": "page:3:1"},
             {"text": "بعدی", "callback_data": "page:3:3"}]
        ]}
        self.assertEqual(keyboard.to_dict(), expected)
        self.assertEqual(codec.decode("page:3:1").value, 1)
        self.assertEqual(codec.decode("page:3:3").value, 3)
        old = bt.CallbackRevision("page", revision=2, minimum=1, maximum=5)
        self.assertEqual(codec.decode(old.encode(5)).reason, "stale")
        self.assertEqual(codec.decode("page:3:4").reason, "out_of_range")
        self.assertEqual(codec.decode("page:03:1").reason, "malformed")
        items.clear()
        self.assertEqual(keyboard.to_dict(), expected)

    def test_first_last_empty_single_legacy_and_subclass(self):
        items = inventory()
        codec = bt.CallbackRevision("page", revision=3, minimum=1, maximum=3)
        first = bt.InlineKeyboard.paginate_revisioned(items, codec=codec, page_size=2)
        last = bt.InlineKeyboard.paginate_revisioned(items, codec=codec, page=3, page_size=2)
        self.assertEqual(first.to_dict()["inline_keyboard"][-1], [{"text": "›", "callback_data": "page:3:2"}])
        self.assertEqual(last.to_dict()["inline_keyboard"], [
            [items[-1].to_dict()], [{"text": "‹", "callback_data": "page:3:2"}]
        ])
        one = bt.CallbackRevision("page", revision=3, minimum=1, maximum=1)
        self.assertEqual(bt.InlineKeyboard.paginate_revisioned([], codec=one).to_dict(), {"inline_keyboard": []})
        self.assertEqual(bt.InlineKeyboard.paginate_revisioned(items[:1], codec=one).to_dict(),
                         {"inline_keyboard": [[items[0].to_dict()]]})
        legacy = bt.InlineKeyboard.paginate(items, namespace="page", page=2, page_size=2)
        self.assertEqual(legacy.to_dict()["inline_keyboard"][-1],
                         [{"text": "‹", "callback_data": "page:1"}, {"text": "›", "callback_data": "page:3"}])

        class CustomKeyboard(bt.InlineKeyboard):
            pass
        self.assertIsInstance(CustomKeyboard.paginate_revisioned(tuple(items), codec=codec, page_size=2), CustomKeyboard)

    def test_navigation_namespace_reserved_across_all_items(self):
        codec = bt.CallbackRevision("page", revision=3, minimum=1, maximum=2)
        for data in ("page:2:1", "page:garbage", "page:"):
            items = [inventory()[0], bt.InlineButton.callback("Private", data)]
            with self.assertRaises(ValueError) as caught:
                bt.InlineKeyboard.paginate_revisioned(items, codec=codec, page_size=1)
            self.assertNotIn(data, str(caught.exception))
        items = [bt.InlineButton.callback("Other", "pages:1"), bt.InlineButton.link("Site", "https://example.com")]
        self.assertIsInstance(bt.InlineKeyboard.paginate_revisioned(items, codec=codec, page_size=1), bt.InlineKeyboard)

    def test_strict_bounds_and_native_inputs(self):
        codec = bt.CallbackRevision("page", revision=3, minimum=1, maximum=1)

        class CustomList(list):
            pass

        class CustomButton(bt.InlineButton):
            pass

        class CustomCodec(bt.CallbackRevision):
            pass

        custom = CustomCodec("page", revision=3, minimum=1, maximum=1)
        for items, options in (
            (CustomList(), {}), ([CustomButton.callback("item", "item:1")], {}),
            ([], {"codec": custom}), ([], {"page": True}), ([], {"columns": True}),
        ):
            with self.assertRaises(TypeError):
                bt.InlineKeyboard.paginate_revisioned(items, **{"codec": codec, **options})
        for items, options in (
            (inventory()[:1]*257, {}), ([], {"page_size": 257}), ([], {"page": 2}),
            ([], {"columns": 5}), ([], {"previous_text": ""}), ([], {"next_text": "PRIVATE\ud800"}),
            ([], {"codec": object.__new__(bt.CallbackRevision)}),
            ([], {"codec": bt.CallbackRevision("page", revision=3, minimum=0, maximum=1)}),
        ):
            with self.assertRaises(ValueError) as caught:
                bt.InlineKeyboard.paginate_revisioned(items, **{"codec": codec, **options})
            self.assertNotIn("PRIVATE", str(caught.exception))
