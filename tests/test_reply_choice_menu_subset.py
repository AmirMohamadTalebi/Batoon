"""Pure developer-configured reply menu subset preserving layout."""
import itertools
import json
import unittest
import batoon as bt


class ReplyChoiceMenuSubsetTests(unittest.TestCase):
    def test_uniform_columns_and_original_matching(self):
        source = bt.ReplyChoiceMenu(
            {"a": "کالا", "b": "برنامه", "c": "درس", "d": "کمک", "e": "بازگشت"},
            columns=2, trim=True, persian_letters=True)
        before = source.to_dict()
        subset = source.keep_keys(["e", "d", "a"])
        self.assertEqual(subset.labels, {"a": "کالا", "d": "کمک", "e": "بازگشت"})
        self.assertEqual(list(subset.labels), ["a", "d", "e"])
        self.assertEqual(subset.keyboard().to_dict(), {
            "keyboard": [["کالا", "کمک"], ["بازگشت"]]})
        self.assertEqual(subset.parse(" كالا ").value, "a")
        self.assertTrue(source.parse("برنامه").ok)
        self.assertFalse(subset.parse("برنامه").ok)
        self.assertEqual(source.to_dict(), before)
        saved = subset.to_dict()
        self.assertEqual(saved["schema_version"], 1)
        self.assertEqual(saved["columns"], 2)
        restored = bt.ReplyChoiceMenu.from_dict(json.loads(json.dumps(saved, ensure_ascii=False)))
        self.assertEqual(restored.to_dict(), saved)
        self.assertEqual(restored.parse(" كمك "), subset.parse(" كمك "))

    def test_explicit_rows_memberships_kept_and_empty_rows_removed(self):
        source = bt.ReplyChoiceMenu({
            "a": "A", "b": "B", "c": "C", "d": "D", "e": "E", "f": "F"},
            trim=True).with_rows(("c", "e", "a"), ("b",), ("f", "d"))
        before = source.to_dict()
        subset = source.keep_keys(("d", "c", "a"))
        self.assertEqual(list(subset.labels), ["c", "a", "d"])
        self.assertEqual(subset.keyboard().to_dict(), {"keyboard": [["C", "A"], ["D"]]})
        saved = subset.to_dict()
        self.assertEqual(saved["schema_version"], 2)
        self.assertEqual(saved["rows"], [["c", "a"], ["d"]])
        restored = bt.ReplyChoiceMenu.from_dict(saved)
        self.assertEqual(restored.to_dict(), saved)
        self.assertEqual(restored.parse(" D ").value, "d")
        self.assertFalse(restored.parse(" B ").ok)
        self.assertEqual(source.to_dict(), before)
        self.assertEqual(source.parse(" B ").value, "b")
        full = source.keep_keys(tuple(reversed(tuple(source.labels))))
        self.assertIsNot(full, source)
        self.assertEqual(full.to_dict(), before)

    def test_all_nonempty_subsets_of_six_native_rows(self):
        original_rows = (("a", "b", "c"), ("d",), ("e", "f"))
        source = bt.ReplyChoiceMenu({key: key.upper() for row in original_rows for key in row})
        source = source.with_rows(*original_rows)
        all_keys = tuple(source.labels)
        for count in range(1, len(all_keys) + 1):
            for keys in itertools.combinations(all_keys, count):
                subset = source.keep_keys(tuple(reversed(keys)))
                filtered = [[k for k in row if k in keys] for row in original_rows]
                expected = [row for row in filtered if row]
                self.assertEqual(subset.to_dict()["rows"], expected)
                self.assertEqual(subset.keyboard().to_dict()["keyboard"],
                                 [[k.upper() for k in row] for row in expected])
                self.assertEqual(list(subset.labels), [key for key in all_keys if key in keys])
                for key in all_keys:
                    got = subset.parse(key.upper())
                    self.assertEqual(got.ok, key in keys)
                    if got.ok:
                        self.assertEqual(got, source.parse(key.upper()))
                self.assertEqual(bt.ReplyChoiceMenu.from_dict(subset.to_dict()).to_dict(),
                                 subset.to_dict())

    def test_invalid_keys_and_detachment(self):
        source = bt.ReplyChoiceMenu({"a": "A", "b": "B"})
        before = source.to_dict()
        for invalid, error in [((), ValueError), (("a", "a"), ValueError),
                               (("other",), ValueError), (["a", "b", "other"], ValueError),
                               ([""], ValueError), ([1], TypeError),
                               ("a", TypeError), ({"a"}, TypeError)]:
            with self.subTest(invalid=invalid), self.assertRaises(error):
                source.keep_keys(invalid)
        request = ["b"]
        subset = source.keep_keys(request)
        request[:] = ["a"]
        labels = subset.labels
        labels["a"] = "A"
        self.assertEqual(subset.labels, {"b": "B"})
        self.assertEqual(source.to_dict(), before)
        self.assertFalse(subset.parse("A").ok)

    def test_maximum_native_keys_and_column_count(self):
        source = bt.ReplyChoiceMenu({f"k{i}": f"Label {i}" for i in range(64)}, columns=64)
        full = source.keep_keys(tuple(reversed(tuple(source.labels))))
        self.assertEqual(full.to_dict(), source.to_dict())
        subset = source.keep_keys(("k63", "k0"))
        self.assertEqual(subset.to_dict()["columns"], 64)
        self.assertEqual(subset.keyboard().to_dict(), {"keyboard": [["Label 0", "Label 63"]]})
        with self.assertRaises(ValueError):
            source.keep_keys(tuple(source.labels) + ("extra",))
