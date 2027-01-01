"""Catalog-wide local translation structure, no real message/provider data."""
import copy
from dataclasses import FrozenInstanceError
from itertools import product
import pickle
import unittest

import batoon as bt
from test_offline_network import block_external_network


class LocaleAuditTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(block_external_network())

    def test_store_example_and_fallback_unchanged(self):
        catalog = bt.LocaleCatalog({
            "FA-ir": {"greeting": "سلام {customer}", "empty": ""},
            "EN": {"receipt": "Receipt {amount}", "greeting": "Hello {name}", "empty": ""},
            "fa": {"receipt": "رسید {amount}", "greeting": "سلام {name}"},
            "ar": {},
        }, default="EN")
        report = catalog.audit()
        self.assertEqual(tuple((entry.locale, entry.keys) for entry in report.missing_keys),
                         (("fa-ir", ("receipt",)), ("fa", ("empty",)),
                          ("ar", ("receipt", "greeting", "empty"))))
        self.assertEqual(tuple((issue.locale, issue.key, issue.reason, issue.missing_names,
                                issue.unexpected_names) for issue in report.template_issues),
                         (("fa-ir", "greeting", "placeholder_mismatch", ("name",), ("customer",)),))
        self.assertEqual(catalog.coverage(language_code="fa-ir").primary, 1)
        self.assertEqual(catalog.render("receipt", {"amount": "20"}, language_code="fa-IR"), "رسید 20")
        self.assertEqual(catalog.text("empty", language_code="fa-IR"), "")
        self.assertEqual(catalog.audit(), report)
        fixed = bt.LocaleCatalog({
            "en": {"greeting": "Hello {name}", "receipt": "Receipt {amount}"},
            "fa": {"greeting": "سلام {name}", "receipt": "رسید {amount}"}
        }, default="en")
        self.assertEqual(fixed.audit().missing_keys, ())
        self.assertEqual(fixed.audit().template_issues, ())

    def test_default_order_distinct_escaped_malformed_and_unrelated(self):
        catalog = bt.LocaleCatalog({
            "fa": {"bad": "{other}", "second": "{a} {z} {z}", "other": "{private} {"},
            "en": {"other": "{bad!r}", "second": "{{literal}} {b} {a} {b} {c}",
                   "bad": "{broken"},
            "ar": {"bad": "{other} }", "second": "{c} {a} {b}", "other": ""},
        }, default="en")
        actual = tuple((issue.locale, issue.key, issue.reason, issue.missing_names,
                        issue.unexpected_names) for issue in catalog.audit().template_issues)
        self.assertEqual(actual, (
            ("fa", "other", "malformed", (), ()),
            ("fa", "second", "placeholder_mismatch", ("b", "c"), ("z",)),
            ("en", "other", "malformed", (), ()),
            ("en", "bad", "malformed", (), ()),
            ("ar", "bad", "malformed", (), ()),
        ))

    def test_audit_agrees_with_selected_key_existing_inspection(self):
        fragments = ("{", "}", "{{", "}}", "{a}", "{b}", "{bad!r}", "آ", "😀")
        for parts in product(fragments, repeat=3):
            template = "".join(parts)
            c = bt.LocaleCatalog({"en": {"x": "{a} {b} {a}"}, "fa": {"x": template}}, default="en")
            expected = tuple((i.locale, i.reason, i.missing_names, i.unexpected_names)
                             for i in c.inspect_template("x", names=("a", "b")))
            actual = tuple((i.locale, i.reason, i.missing_names, i.unexpected_names)
                           for i in c.audit().template_issues)
            self.assertEqual(actual, expected, parts)

    def test_bounds_and_immutability(self):
        default = {f"key{i}": f"{{name{i}}}" for i in range(128)}
        translations = {"en": default}
        translations.update({f"en-{i:03}": {} for i in range(31)})
        c = bt.LocaleCatalog(translations, default="en")
        audit = c.audit()
        self.assertEqual(len(audit.missing_keys), 31)
        self.assertTrue(all(entry.keys == tuple(default) for entry in audit.missing_keys))
        self.assertEqual(audit.template_issues, ())
        # Valid placeholder grammar can exceed the render values count;
        # the audit deliberately checks structure, not render capacities.
        names = tuple(f"n{i}" for i in range(129))
        template = "".join("{" + n + "}" for n in names)
        large = bt.LocaleCatalog({"en": {"x": template}, "fa": {"x": ""}}, default="en")
        self.assertEqual(large.audit().template_issues[0].missing_names, names)

        secret = bt.LocaleCatalog({"en": {"PRIVATE_KEY": "PRIVATE_TEXT {PRIVATE_NAME}", "missing": ""},
                                   "fa": {"PRIVATE_KEY": "{PRIVATE_UNEXPECTED}"}}, default="en").audit()
        self.assertIsInstance(secret, bt.LocaleAudit)
        self.assertIsInstance(secret.missing_keys[0], bt.LocaleAuditMissingKeys)
        self.assertIsInstance(secret.template_issues[0], bt.LocaleAuditTemplateIssue)
        for obj, field in ((secret, "missing_keys"), (secret.missing_keys[0], "keys"),
                           (secret.template_issues[0], "key")):
            self.assertNotIn("PRIVATE", repr(obj))
            self.assertIs(copy.copy(obj), obj)
            self.assertIs(copy.deepcopy(obj), obj)
            with self.assertRaises(FrozenInstanceError):
                setattr(obj, field, None)
            with self.assertRaises(TypeError):
                obj.__init__()
            with self.assertRaises(TypeError):
                obj.__setstate__({})
            with self.assertRaises(TypeError):
                pickle.dumps(obj)
            with self.assertRaises(TypeError):
                type(obj)()


if __name__ == "__main__":
    unittest.main()
