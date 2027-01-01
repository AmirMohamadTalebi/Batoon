"""Explicit alternate long option names for ordinary synthetic command tokens."""
import json
from itertools import product
import unittest

import batoon as bt
from test_offline_network import block_external_network


def parse(options, *tokens):
    return options.parse(bt.CommandTokens(tuple(tokens), None))


class CommandOptionAliasesTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(block_external_network())

    def options(self, aliases=None):
        return bt.CommandOptions({
            "quantity": bt.FormField.integer(minimum=1, maximum=10),
            "label": bt.FormField.text(max_length=12),
        }, required=("quantity",), defaults={"label": "default"},
            flags=("brief",), aliases=aliases)

    def test_practical_aliases_return_canonical_order_and_flags(self):
        aliases = {"q": "quantity", "l": "label", "b": "brief", "quick": "brief"}
        options = self.options(aliases)
        result = parse(options, "--b", "--q", "۲", "--l=medium", "item")
        self.assertTrue(result.ok)
        self.assertEqual(list(result.values.items()), [("quantity", 2), ("label", "medium")])
        self.assertEqual(result.flags, ("brief",))
        self.assertEqual(result.positionals, ("item",))
        self.assertEqual(parse(options, "--q=2").values, {"quantity": 2, "label": "default"})
        self.assertEqual(parse(options, "--quick", "--quantity", "2").flags, ("brief",))
        aliases["q"] = "label"
        self.assertEqual(parse(options, "--q=2").values, {"quantity": 2, "label": "default"})

    def test_existing_errors_apply_to_canonical_names(self):
        options = self.options({"q": "quantity", "l": "label", "b": "brief"})
        for tokens, reason, key in (
            (("--q", "2", "--quantity=3"), "duplicate_option", "quantity"),
            (("--b", "--brief", "--q=2"), "duplicate_option", "brief"),
            (("--q", "--b"), "missing_value", "quantity"),
            (("--q=0",), "invalid_value", "quantity"),
            (("--q=2", "--l="), "invalid_value", "label"),
            (("--q=2", "--b="), "unexpected_value", "brief"),
            (("--l=x",), "missing_option", "quantity"),
            (("--unknown",), "unknown_option", None),
        ):
            result = parse(options, *tokens)
            self.assertEqual((result.reason, result.option), (reason, key))
            self.assertIsNone(result.values)
            self.assertIsNone(result.flags)
            self.assertIsNone(result.positionals)
        literal = parse(options, "--q=2", "--l=--literal", "--", "--b", "-q")
        self.assertEqual(literal.values, {"quantity": 2, "label": "--literal"})
        self.assertEqual(literal.flags, ())
        self.assertEqual(literal.positionals, ("--b", "-q"))
        no_short_syntax = parse(options, "--quantity=2", "-q")
        self.assertTrue(no_short_syntax.ok)
        self.assertEqual(no_short_syntax.positionals, ("-q",))

    def test_alias_and_canonical_forms_exact_parity(self):
        ordinary = self.options()
        aliases = self.options({"q": "quantity", "l": "label", "b": "brief"})
        for quantity, label, flag, order in product(
            (("--quantity=2",), ("--quantity", "3"), ("--quantity=0",), ()),
            (("--label=hello",), ("--label", "world"), ("--label=",), ()),
            (("--brief",), ("--brief=1",), ()),
            (False, True),
        ):
            groups = (quantity, label, flag)
            original = tuple(token for group in (groups[::-1] if order else groups) for token in group)
            alternate = tuple(token.replace("--quantity", "--q", 1) if token.startswith("--quantity")
                              else token.replace("--label", "--l", 1) if token.startswith("--label")
                              else token.replace("--brief", "--b", 1) if token.startswith("--brief")
                              else token for token in original)
            expected = parse(ordinary, *original)
            actual = parse(aliases, *alternate)
            self.assertEqual(actual, expected)
            self.assertEqual((actual.option, actual.field_reason),
                             (expected.option, expected.field_reason))

    def test_snapshot_v2_roundtrip_and_legacy_exact_shape(self):
        plain = self.options()
        empty_aliases = self.options({})
        legacy = plain.to_dict()
        self.assertEqual(legacy, {
            "schema_version": 1, "schema": plain._schema.to_dict(),
            "required": ["quantity"], "flags": ["brief"], "defaults": {"label": "default"},
        })
        self.assertEqual(json.dumps(legacy, ensure_ascii=False),
                         json.dumps(empty_aliases.to_dict(), ensure_ascii=False))
        self.assertEqual(bt.CommandOptions.from_dict(legacy).to_dict(), legacy)

        configured = self.options({"b": "brief", "q": "quantity"})
        snapshot = configured.to_dict()
        self.assertEqual(snapshot, legacy | {"schema_version": 2, "aliases": {"b": "brief", "q": "quantity"}})
        restored = bt.CommandOptions.from_dict(json.loads(json.dumps(snapshot)))
        self.assertEqual(restored.to_dict(), snapshot)
        self.assertEqual(parse(restored, "--b", "--q=2"), parse(configured, "--b", "--q=2"))
        snapshot["aliases"]["q"] = "label"
        self.assertEqual(parse(restored, "--q=2").values, {"quantity": 2, "label": "default"})

        flag_only = bt.CommandOptions({}, flags=("brief",), aliases={"b": "brief"})
        restored_flags = bt.CommandOptions.from_dict(flag_only.to_dict())
        self.assertEqual(parse(restored_flags, "--b").flags, ("brief",))
        self.assertIsNone(flag_only.to_dict()["schema"])

        for malformed in (
            legacy | {"schema_version": 2},
            legacy | {"aliases": {"q": "quantity"}},
            legacy | {"schema_version": 2, "aliases": {}},
            legacy | {"schema_version": 2, "aliases": {"q": "missing"}},
            legacy | {"schema_version": 2, "aliases": [("q", "quantity")]},
        ):
            with self.assertRaises((TypeError, ValueError)):
                bt.CommandOptions.from_dict(malformed)

    def test_configuration_alias_bounds_and_collisions(self):
        for invalid in ({"quantity": "quantity"}, {"brief": "quantity"}, {"q": "missing"},
                        {"q": "other", "other": "quantity"}, {"--q": "quantity"},
                        {"نام": "quantity"}, {"x" * 33: "quantity"},
                        {"q": 1}, {1: "quantity"}, [("q", "quantity")]):
            with self.assertRaises((TypeError, ValueError)):
                self.options(invalid)
        boundary = {f"x{i}": "quantity" for i in range(32)}
        self.assertEqual(parse(self.options(boundary), "--x31=2").values,
                         {"quantity": 2, "label": "default"})
        with self.assertRaises(ValueError):
            self.options(boundary | {"extra": "quantity"})
        with self.assertRaises(ValueError):
            bt.CommandOptions({"quantity": bt.FormField.integer(minimum=1, maximum=10)},
                              required=("q",), aliases={"q": "quantity"})
        with self.assertRaises(ValueError):
            bt.CommandOptions({"quantity": bt.FormField.integer(minimum=1, maximum=10)},
                              defaults={"q": 1}, aliases={"q": "quantity"})


if __name__ == "__main__":
    unittest.main()
