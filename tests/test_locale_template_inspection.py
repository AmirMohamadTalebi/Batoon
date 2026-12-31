"""Pure selected-key locale template diagnostics, no provider calls."""
import copy
from dataclasses import FrozenInstanceError
from itertools import product
import pickle
import re
import unittest

import batoon as bt
from test_offline_network import block_external_network


class LocaleTemplateInspectionTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(block_external_network())

    def test_practical_multilingual_order_typo_missing_fallback_and_fix(self):
        translations = {
            "EN": {"greeting": "Hello {name}, total {total}", "other": "{broken"},
            "fa": {"greeting": "سلام {nam}، مبلغ {total}"},
            "FA-ir": {"other": "literal"},
            "ar": {"greeting": "{name}"},
            "de": {"greeting": "{total} {name}"},
            "en-US": {"greeting": "{{name}} {total}"},
            "fr": {"greeting": "{total} {name} {"},
        }
        catalog = bt.LocaleCatalog(translations, default="EN")
        result = catalog.inspect_template("greeting", names=("name", "total"))
        self.assertEqual(tuple((i.locale, i.reason, i.missing_names, i.unexpected_names)
                               for i in result), (
            ("fa", "placeholder_mismatch", ("name",), ("nam",)),
            ("ar", "placeholder_mismatch", ("total",), ()),
            ("en-us", "placeholder_mismatch", ("name",), ()),
            ("fr", "malformed", (), ()),
        ))
        # Omitted fa-IR greeting resolves through the already inspected fa
        # entry, and an unrelated malformed default key does not get scanned.
        self.assertEqual(catalog.text("greeting", language_code="fa-IR"), "سلام {nam}، مبلغ {total}")
        with self.assertRaises(KeyError):
            catalog.render("greeting", {"name": "Sara", "total": "20"}, language_code="fa-IR")
        self.assertEqual(catalog.render("greeting", {"name": "Sara", "total": "20"}),
                         "Hello Sara, total 20")
        translations["fa"]["greeting"] = "سلام {name}، مبلغ {total}"
        translations["ar"]["greeting"] = "{name} {total}"
        translations["en-US"]["greeting"] = "{name} {total}"
        translations["fr"]["greeting"] = "{name} {total}"
        fixed = bt.LocaleCatalog(translations, default="en")
        self.assertEqual(fixed.inspect_template("greeting", names=("name", "total")), ())
        self.assertEqual(fixed.render("greeting", {"name": "Sara", "total": "20"}, language_code="fa-IR"),
                         "سلام Sara، مبلغ 20")
        self.assertEqual(catalog.inspect_template("greeting", names=("name", "total")), result)

    def test_literal_escaped_repeated_and_ordered_distinct_names(self):
        forms = {
            "en": {"x": "🌿 {{literal}} {{{name}}} {name} {_X2}"},
            "fa": {"x": "{z} {a} {z} {_X2}"},
            "ar": {"x": ""},
            "de": {"x": "{{}} {{name}}"},
            "fr": {"x": "{name}{_X2} {bad!r}"},
        }
        c = bt.LocaleCatalog(forms, default="en")
        issues = c.inspect_template("x", names=("_X2", "name"))
        self.assertEqual(tuple((i.locale, i.reason, i.missing_names, i.unexpected_names)
                               for i in issues), (
            ("fa", "placeholder_mismatch", ("name",), ("z", "a")),
            ("ar", "placeholder_mismatch", ("_X2", "name"), ()),
            ("de", "placeholder_mismatch", ("_X2", "name"), ()),
            ("fr", "malformed", (), ()),
        ))
        self.assertEqual(c.render("x", {"name": "🌱", "_X2": "abc"}), "🌿 {literal} {🌱} 🌱 abc")
        blank = bt.LocaleCatalog({"en": {"x": ""}, "fa": {"x": "{{name}}"}}, default="en")
        self.assertEqual(blank.inspect_template("x", names=()), ())

    def test_grammar_exact_render_agreement_with_empty_values(self):
        tokens = ("{", "}", "{{", "}}", "{a}", "{b}", "{a.x}", "{a[0]}",
                  "{a:3}", "{a!r}", "{آ}", "🌿", "x", "\n")
        for parts in product(tokens, repeat=3):
            template = "".join(parts)
            catalog = bt.LocaleCatalog({"en": {"x": template}}, default="en")
            # Independently read literal braces left to right. A regular
            # expression identifies possible render values only, allowing
            # the real renderer to decide syntax even when concatenated
            # test fragments accidentally create additional valid names.
            all_values = dict.fromkeys(re.findall(r"\{([A-Za-z_][A-Za-z0-9_]{0,63})\}", template), "")
            index = 0
            actual = []
            expected = None
            while index < len(template):
                if template.startswith(("{{", "}}"), index):
                    index += 2
                elif template[index] == "{":
                    end = template.find("}", index + 1)
                    candidate = template[index + 1:end] if end >= 0 else ""
                    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,63}", candidate):
                        expected = "malformed"
                        break
                    if candidate not in actual:
                        actual.append(candidate)
                    index = end + 1
                elif template[index] == "}":
                    expected = "malformed"
                    break
                else:
                    index += 1
            try:
                catalog.render("x", all_values)
            except ValueError:
                renderer = "malformed"
            else:
                renderer = None
            self.assertEqual(renderer, expected, parts)
            for names in ((), ("a",), ("b",), ("a", "b"), ("a", "b", "extra")):
                issues = catalog.inspect_template("x", names=names)
                if expected == "malformed":
                    self.assertEqual(tuple((i.reason, i.missing_names, i.unexpected_names)
                                           for i in issues), (("malformed", (), ()),))
                else:
                    missing = tuple(n for n in names if n not in actual)
                    unexpected = tuple(n for n in actual if n not in names)
                    wanted = (("placeholder_mismatch", missing, unexpected),) if missing or unexpected else ()
                    self.assertEqual(tuple((i.reason, i.missing_names, i.unexpected_names)
                                           for i in issues), wanted)
                    if not issues:
                        catalog.render("x", {name: "" for name in names})

    def test_input_boundaries_and_hostile_subclasses_do_not_execute(self):
        class BadName(str):
            def __hash__(self):
                raise AssertionError("hostile string hash")
            def strip(self, *_):
                raise AssertionError("hostile string strip")

        class BadTuple(tuple):
            def __len__(self):
                raise AssertionError("hostile tuple len")
            def __iter__(self):
                raise AssertionError("hostile tuple iter")

        c = bt.LocaleCatalog({"en": {"x": "PRIVATE raw {name}"}}, default="en")
        for names in ([], None, True, BadTuple(("name",)), ("name", "name"), ("",), ("{name}",),
                      ("a" * 65,), ("0abc",), ("نام",), ("bad\ud800",), (BadName("name"),),
                      (False,), tuple(f"n{i}" for i in range(129))):
            with self.assertRaises((TypeError, ValueError)) as caught:
                c.inspect_template("x", names=names)
            self.assertNotIn("PRIVATE", str(caught.exception))
        for key in (None, True, "", "x\n", "x\ud800", "x" * 129, BadName("x")):
            with self.assertRaises((ValueError, TypeError)):
                c.inspect_template(key, names=())
        with self.assertRaises(KeyError) as missing:
            c.inspect_template("PRIVATE missing", names=())
        self.assertNotIn("PRIVATE", str(missing.exception))

    def test_limits_and_neutral_immutable_issues(self):
        names = tuple(f"n{i}" for i in range(127)) + ("x" * 64,)
        template = " ".join("{" + name + "}" for name in names)
        locales = {"en": {"x": template}}
        locales.update({f"en-{i:03d}": {"x": template} for i in range(31)})
        c = bt.LocaleCatalog(locales, default="en")
        self.assertEqual(c.inspect_template("x", names=names), ())
        c = bt.LocaleCatalog({"en": {"x": "PRIVATE_TEXT {PRIVATE_NAME}"}, "fa": {"x": "{broken"}},
                             default="en")
        mismatch, malformed = c.inspect_template("x", names=("PRIVATE_EXPECTED",))
        self.assertEqual(mismatch.unexpected_names, ("PRIVATE_NAME",))
        self.assertEqual(mismatch.missing_names, ("PRIVATE_EXPECTED",))
        for issue in (mismatch, malformed):
            self.assertIsInstance(issue, bt.LocaleTemplateIssue)
            self.assertNotIn("PRIVATE", repr(issue))
            self.assertIs(copy.copy(issue), issue)
            self.assertIs(copy.deepcopy(issue), issue)
            with self.assertRaises(FrozenInstanceError):
                issue.reason = "malformed"
            with self.assertRaises(TypeError):
                issue.__init__()
            with self.assertRaises(TypeError):
                pickle.dumps(issue)
        with self.assertRaises(TypeError):
            bt.LocaleTemplateIssue()
        self.assertEqual((malformed.missing_names, malformed.unexpected_names), ((), ()))
