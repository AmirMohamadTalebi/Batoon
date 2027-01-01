"""Pure refresh of developer-owned choice lists; no provider calls."""
import unittest

import batoon as bt
from test_offline_network import block_external_network


def rows(pager, page):
    return pager.page(page).keyboard().to_dict()["inline_keyboard"]


class InlineChoicePagerReplaceTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(block_external_network())

    def test_refresh_removes_old_items_preserves_retained_item_and_navigation_settings(self):
        original = bt.InlineChoicePager(
            {"book": "کتاب", "pencil": "مداد", "old": "قدیمی", "notebook": "دفتر"},
            item_namespace="products", navigation_namespace="page", revision=3,
            page_size=3, columns=2, previous_text="قبلی", next_text="بعدی",
        )
        old_navigation = rows(original, 1)[-1][0]
        old_book = rows(original, 1)[0][0]
        old_removed = rows(original, 1)[1][0]
        self.assertEqual(old_removed["callback_data"], "products:old")
        choices = [("pencil", "مداد جدید"), ("book", "کتاب جدید"),
                   ("notebook", "دفتر"), ("new", "تراش"), ("eraser", "پاک کن")]
        replacement = original.replace_choices(choices, next_revision=7)
        choices.clear()
        self.assertEqual((replacement.page_count, replacement.item_count, replacement.revision), (2, 5, 7))
        self.assertEqual(replacement.page(1).item_keys, ("pencil", "book", "notebook"))
        self.assertEqual(replacement.page(2).item_keys, ("new", "eraser"))
        self.assertEqual([len(row) for row in rows(replacement, 1)], [2, 1, 1])
        self.assertEqual(rows(replacement, 1)[0][1]["callback_data"], old_book["callback_data"])
        self.assertEqual(rows(replacement, 1)[0][1]["text"], "کتاب جدید")
        self.assertEqual(rows(replacement, 1)[-1][0], {"text": "بعدی", "callback_data": "page:7:2"})
        self.assertEqual(rows(replacement, 2)[-1][0], {"text": "قبلی", "callback_data": "page:7:1"})
        self.assertEqual(replacement.decode_navigation(old_navigation["callback_data"]).reason, "stale")
        self.assertEqual(replacement.decode_navigation("page:7:2").value, 2)
        self.assertEqual(replacement.decode_item(old_book["callback_data"]), "book")
        self.assertIsNone(replacement.decode_item(old_removed["callback_data"]))
        self.assertEqual(original.decode_item(old_removed["callback_data"]), "old")
        self.assertEqual(original.page(1).item_keys, ("book", "pencil", "old"))
        self.assertEqual((original.item_count, original.revision), (4, 3))

    def test_initial_single_page_keeps_invisible_settings_after_growth_and_shrink(self):
        pager = bt.InlineChoicePager({"a": "A"}, item_namespace="i", navigation_namespace="n",
                                    revision=0, page_size=3, columns=2,
                                    previous_text="back", next_text="forward")
        # Both labels were previously invisible, but survive catalog changes.
        larger = pager.replace_choices({"a": "A", "b": "B", "c": "C", "d": "D"}, next_revision=1)
        self.assertEqual(larger.page_count, 2)
        self.assertEqual([len(row) for row in rows(larger, 1)], [2, 1, 1])
        self.assertEqual(rows(larger, 1)[-1][0]["text"], "forward")
        self.assertEqual(rows(larger, 2)[-1][0]["text"], "back")
        smaller = larger.replace_choices({"d": "D"}, next_revision=2)
        self.assertEqual((smaller.page_count, smaller.item_count), (1, 1))
        self.assertEqual(rows(smaller, 1), [[{"text": "D", "callback_data": "i:d"}]])
        self.assertEqual(smaller.decode_navigation("n:1:2").reason, "stale")
        self.assertIsNone(smaller.decode_item("i:a"))
        self.assertEqual(smaller.decode_item("i:d"), "d")

    def test_conservative_limits_and_revision_rejections_leave_original_unchanged(self):
        pager = bt.InlineChoicePager({"a": "A"}, item_namespace="i", navigation_namespace="n",
                                    revision=4, page_size=1)
        old_rows = rows(pager, 1)
        for revision in (3, 4, -1, 2**63):
            with self.assertRaises(ValueError):
                pager.replace_choices({"a": "A"}, next_revision=revision)
        for revision in (True, "5"):
            with self.assertRaises(TypeError):
                pager.replace_choices({"a": "A"}, next_revision=revision)
        for choices in ({}, [("a", "A"), ("a", "B")], {"a": " "},
                        {str(i): "x" for i in range(257)}):
            with self.assertRaises(ValueError):
                pager.replace_choices(choices, next_revision=5)
        self.assertEqual(rows(pager, 1), old_rows)
        self.assertEqual(pager.revision, 4)
        self.assertEqual(pager.decode_item("i:a"), "a")

    def test_existing_rendered_snapshot_equality_is_unchanged(self):
        common = {"item_namespace": "i", "navigation_namespace": "n", "revision": 0}
        first = bt.InlineChoicePager({"a": "A"}, page_size=2, columns=1, **common)
        second = bt.InlineChoicePager({"a": "A"}, page_size=9, columns=2, **common)
        self.assertEqual(first, second)
        self.assertEqual(hash(first), hash(second))
