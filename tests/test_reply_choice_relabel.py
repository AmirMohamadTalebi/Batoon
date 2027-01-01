"""Fresh local display-language snapshots retaining semantic keys and rows."""
from itertools import permutations
import json
import unittest

import batoon as bt
from test_offline_network import block_external_network


class ReplyChoiceRelabelTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(block_external_network())

    def test_exact_custom_order_and_every_row_partition_survives(self):
        source = bt.ReplyChoiceMenu({"a": "یک", "b": "دو", "c": "سه", "d": "چهار"},
                                    columns=3, trim=True, persian_letters=True)
        labels = {"a": "A", "b": "B", "c": "C", "d": "D"}
        for order in permutations(source.labels):
            for mask in range(8):
                rows = [[order[0]]]
                for i, key in enumerate(order[1:]):
                    if mask & (1 << i):
                        rows.append([])
                    rows[-1].append(key)
                menu = source.with_rows(*rows)
                before = menu.to_dict()
                # Reverse incoming dictionary order irrespective of display order.
                replacement = {key: labels[key] for key in reversed(order)}
                refreshed = menu.relabel(replacement)
                expected = menu.with_rows(*rows).to_dict()
                expected["options"] = [[key, labels[key]] for key in order]
                self.assertEqual(refreshed.to_dict(), expected)
                self.assertEqual(menu.to_dict(), before)
                self.assertEqual(refreshed.keyboard().to_dict(),
                                 {"keyboard": [[labels[key] for key in row] for row in rows]})
                self.assertEqual(list(refreshed.labels), list(order))
                for key in order:
                    self.assertEqual(refreshed.parse(" " + labels[key] + " ").value, key)
                    self.assertEqual(menu.parse(source.labels[key]).value, key)
                    self.assertEqual(refreshed.parse(source.labels[key]).reason, "not_a_choice")
                self.assertEqual(bt.ReplyChoiceMenu.from_dict(
                    json.loads(json.dumps(refreshed.to_dict()))), refreshed)
                self.assertIsNot(refreshed, menu)
                replacement.clear()
                self.assertEqual(refreshed.to_dict(), expected)
        self.assertEqual(source.to_dict()["schema_version"], 1)

    def test_uniform_columns_and_exact_or_normalized_labels(self):
        source = bt.ReplyChoiceMenu({"a": "Old A", "b": "Old B", "c": "Old C"},
                                    columns=1, trim=True, persian_letters=True)
        before = source.to_dict()
        refreshed = source.relabel({"c": "سه", "a": "یک", "b": "دو"})
        self.assertEqual(refreshed.to_dict(), before | {"options": [
            ["a", "یک"], ["b", "دو"], ["c", "سه"]]})
        self.assertEqual(refreshed.keyboard().to_dict(), {"keyboard": [["یک"], ["دو"], ["سه"]]})
        self.assertEqual(refreshed.parse(" يك ").value, "a")
        self.assertEqual(source.parse("Old A").value, "a")
        self.assertEqual(refreshed.parse("Old A").reason, "not_a_choice")
        self.assertEqual(bt.ReplyChoiceMenu.from_dict(refreshed.to_dict()), refreshed)
        identical = source.relabel(source.labels)
        self.assertEqual(identical, source)
        self.assertIsNot(identical, source)
        strict = bt.ReplyChoiceMenu({"a": "Old", "b": "Other"}).relabel({"a": "یک", "b": "يك"})
        self.assertEqual(strict.parse("يك").value, "b")

    def test_catalog_exact_primary_default_and_previous_snapshot(self):
        catalog = bt.LocaleCatalog({
            "fa": {"help": "راهنما", "cancel": "لغو", "one": "یک"},
            "en": {"help": "Help", "cancel": "Cancel"},
            "en-US": {"help": "Support"},
        }, default="fa")
        for old in (bt.ReplyChoiceMenu.from_catalog(catalog, ["help", "cancel", "one"],
                        columns=3, trim=True, persian_letters=True),
                    bt.ReplyChoiceMenu.from_catalog(catalog, ["help", "cancel", "one"],
                        trim=True, persian_letters=True).with_rows(("one",), ("cancel", "help"))):
            before = old.to_dict()
            new = old.relabel_from_catalog(catalog, language_code="EN-us")
            self.assertEqual(new.labels, {"help": "Support", "cancel": "Cancel", "one": "یک"})
            self.assertEqual(new.parse("Support").value, "help")
            self.assertEqual(new.parse("Cancel").value, "cancel")
            self.assertEqual(new.parse(" يك ").value, "one")
            self.assertEqual(old.parse("راهنما").value, "help")
            self.assertEqual(old.parse("Support").reason, "not_a_choice")
            self.assertEqual(new.parse("راهنما").reason, "not_a_choice")
            self.assertEqual(new.to_dict(), old.relabel(new.labels).to_dict())
            self.assertEqual(old.to_dict(), before)
            self.assertEqual(old.relabel_from_catalog(catalog, language_code="bad_tag"), old)
            self.assertEqual(bt.ReplyChoiceMenu.from_dict(new.to_dict()), new)
            self.assertEqual(new.to_dict()["schema_version"], before["schema_version"])

    def test_validation_ambiguity_and_missing_keys_leave_original(self):
        source = bt.ReplyChoiceMenu({"a": "one", "b": "two"}, trim=True,
                                    persian_letters=True).with_rows(("b",), ("a",))
        before = source.to_dict()
        class CustomDict(dict):
            pass
        class CustomText(str):
            pass
        for labels in ([], CustomDict(a="new", b="next"), {CustomText("a"): "new", "b": "next"},
                       {1: "new", "b": "next"}, {"a": CustomText("new"), "b": "next"},
                       {"a": None, "b": "next"}):
            with self.assertRaises(TypeError):
                source.relabel(labels)
        for labels in ({}, {"a": "only"}, {"a": "one", "c": "two"},
                       {"a": "one", "b": "two", "c": "extra"},
                       {"a": "same", "b": "same"}, {"a": "یک", "b": "يك"},
                       {"a": " new ", "b": "next"}, {"a": " ", "b": "new"},
                       {"a": "\ud800", "b": "new"}, {"a": "x"*4097, "b": "new"}):
            with self.assertRaises(ValueError):
                source.relabel(labels)
        missing = bt.LocaleCatalog({"en": {"a": "new"}}, default="en")
        with self.assertRaises(KeyError):
            source.relabel_from_catalog(missing)
        ambiguous = bt.LocaleCatalog({"fa": {"a": "یک", "b": "دو"},
                                      "en": {"b": "يك"}}, default="fa")
        with self.assertRaises(ValueError):
            source.relabel_from_catalog(ambiguous, language_code="en")
        with self.assertRaises(TypeError):
            source.relabel_from_catalog("en")
        self.assertEqual(source.to_dict(), before)

    def test_maximum_options_and_detachment(self):
        labels = {str(i): f"old{i}" for i in range(64)}
        source = bt.ReplyChoiceMenu(labels, columns=7)
        newer = {str(i): f"new{i}" for i in reversed(range(64))}
        new = source.relabel(newer)
        self.assertEqual(len(new.labels), 64)
        self.assertEqual(list(new.labels), list(source.labels))
        self.assertEqual([len(row) for row in new.keyboard().to_dict()["keyboard"]], [7]*9+[1])
        wire = new.to_dict()
        new.labels.clear()
        new.keyboard().row("extra")
        newer.clear()
        self.assertEqual(new.to_dict(), wire)
        self.assertEqual(source.parse("old63").value, "63")
        self.assertEqual(new.parse("new63").value, "63")
        # Existing aggregate bound is enforced, including repeated key bytes.
        too_large = {str(i): "😀"*4094 + f"{i:02d}" for i in range(64)}
        with self.assertRaises(ValueError):
            source.relabel(too_large)


if __name__ == "__main__":
    unittest.main()
