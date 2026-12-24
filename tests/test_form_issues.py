"""Deferred offline acceptance fixtures for ordered, value-free form issues."""

from dataclasses import FrozenInstanceError
import unittest

import batoon as bt


def details(result):
    return [(issue.key, issue.kind, issue.reason) for issue in result.issues]


class FormIssueTests(unittest.TestCase):
    def test_interleaves_invalid_and_missing_known_fields_in_configured_order(self):
        schema = bt.FormSchema({
            "quantity": bt.FormField.integer(minimum=1, maximum=9),
            "note": bt.FormField.text(),
            "category": bt.FormField.choice(["فنی"]),
            "day": bt.FormField.iso_date(),
            "accepted": bt.FormField.text(),
        })
        result = schema.validate({
            "extra_second": "synthetic-private-marker",
            "day": "2023-02-29", "category": None, "accepted": "synthetic-private-marker",
            "quantity": "0", "extra_first": 12,
        })
        self.assertFalse(result.ok)
        self.assertIs(type(result.issues), tuple)
        self.assertTrue(all(isinstance(issue, bt.FormIssue) for issue in result.issues))
        self.assertEqual(details(result), [
            ("quantity", "invalid", "out_of_range"),
            ("note", "missing", None),
            ("category", "invalid", "missing"),
            ("day", "invalid", "invalid_date"),
            ("extra_second", "unknown", None),
            ("extra_first", "unknown", None),
        ])
        self.assertEqual(result.missing_keys, ("note",))
        self.assertEqual(result.invalid_keys, ("quantity", "category", "day"))
        self.assertEqual(result.unknown_keys, ("extra_second", "extra_first"))
        self.assertEqual(list(result.results), ["quantity", "category", "day", "accepted"])
        self.assertEqual(result.results["accepted"].value, "synthetic-private-marker")
        with self.assertRaises(ValueError):
            result.values
        for issue in result.issues:
            self.assertNotIn(issue.key, repr(issue))
            self.assertNotIn("synthetic-private-marker", repr(issue))
        self.assertNotIn("synthetic-private-marker", repr(result))

    def test_absence_vs_supplied_none_and_successful_empty_or_zero(self):
        schema = bt.FormSchema({
            "count": bt.FormField.integer(minimum=0, maximum=3),
            "note": bt.FormField.text(min_length=0),
        })
        absent = schema.validate({})
        self.assertEqual(details(absent), [("count", "missing", None), ("note", "missing", None)])
        supplied = schema.validate({"count": None, "note": ""})
        self.assertEqual(details(supplied), [("count", "invalid", "missing")])
        self.assertEqual(supplied.results["count"].reason, "missing")
        good = schema.validate({"note": "", "count": "۰"})
        self.assertTrue(good.ok)
        self.assertEqual(good.issues, ())
        self.assertEqual(good.values, {"count": 0, "note": ""})
        extra = schema.validate({"note": "", "count": "۰", "unknown": None})
        self.assertFalse(extra.ok)
        self.assertEqual(details(extra), [("unknown", "unknown", None)])

    def test_unknown_values_never_examined_and_issue_repr_does_not_show_keys_or_values(self):
        class Opaque:
            def __repr__(self):
                raise AssertionError("unknown field values must not be inspected")
            def __bool__(self):
                raise AssertionError("unknown field values must not be inspected")

        schema = bt.FormSchema({"synthetic-private-marker-known": bt.FormField.integer(minimum=0, maximum=9)})
        result = schema.validate({"synthetic-private-marker-known": "private-value",
                                  "synthetic-private-marker-unknown": Opaque()})
        self.assertEqual(details(result), [
            ("synthetic-private-marker-known", "invalid", "invalid_integer"),
            ("synthetic-private-marker-unknown", "unknown", None),
        ])
        for item in (result, *result.issues):
            self.assertNotIn("synthetic-private-marker", repr(item))
            self.assertNotIn("private-value", repr(item))
        for issue in result.issues:
            self.assertFalse(hasattr(issue, "value"))
            self.assertFalse(hasattr(issue, "raw"))

    def test_maximum_issue_count_order_and_no_implicit_truncation(self):
        fields = {f"known{i}": bt.FormField.text() for i in range(32)}
        schema = bt.FormSchema(fields)
        supplied = {f"unknown{i}": None for i in reversed(range(64))}
        result = schema.validate(supplied)
        self.assertEqual(len(result.issues), 96)
        self.assertEqual([issue.key for issue in result.issues[:32]], list(fields))
        self.assertEqual([issue.kind for issue in result.issues[:32]], ["missing"] * 32)
        self.assertEqual([issue.key for issue in result.issues[32:]], list(supplied))
        self.assertEqual([issue.kind for issue in result.issues[32:]], ["unknown"] * 64)
        self.assertTrue(all(issue.reason is None for issue in result.issues))

    def test_immutable_detached_issue_and_existing_result_repr_equality_preserved(self):
        rule = bt.FormField.integer(minimum=0, maximum=9)
        first = bt.FormSchema({"invalid": rule, "absent": rule})
        second = bt.FormSchema({"absent": rule, "invalid": rule})
        raw = {"invalid": "bad", "unknown": "synthetic-private-marker"}
        result, reordered = first.validate(raw), second.validate(raw)
        self.assertEqual(result, reordered)
        self.assertEqual(repr(result), repr(reordered))
        self.assertEqual(hash(result), hash(reordered))
        self.assertEqual(details(result), [
            ("invalid", "invalid", "invalid_integer"), ("absent", "missing", None), ("unknown", "unknown", None),
        ])
        self.assertEqual(details(reordered), [
            ("absent", "missing", None), ("invalid", "invalid", "invalid_integer"), ("unknown", "unknown", None),
        ])
        before = details(result)
        raw.clear()
        result.results.clear()
        issue = result.issues[0]
        for name, value in (("key", "changed"), ("kind", "missing"), ("reason", None)):
            with self.assertRaises((FrozenInstanceError, AttributeError, TypeError)):
                setattr(issue, name, value)
        with self.assertRaises((FrozenInstanceError, AttributeError, TypeError)):
            result.issues = ()
        with self.assertRaises(TypeError):
            bt.FormIssue()
        with self.assertRaises(TypeError):
            issue.__init__()
        with self.assertRaises(TypeError):
            result.__init__()
        self.assertEqual(details(result), before)

    def test_caller_can_choose_first_problem_and_explicit_locale_without_automatic_translation(self):
        schema = bt.FormSchema({
            "count": bt.FormField.integer(minimum=1, maximum=9),
            "note": bt.FormField.text(),
        })
        catalog = bt.LocaleCatalog({
            "fa": {"count_bounds": "عدد بین ۱ تا ۹ بفرست.", "other": "فرم را بررسی کن."},
            "en": {"count_bounds": "Send an integer from 1 to 9.", "other": "Check the form."},
        }, default="fa")

        def developer_feedback(result, language):
            if result.ok:
                return None
            first = result.issues[0]
            key = "count_bounds" if (first.key, first.kind, first.reason) == (
                "count", "invalid", "out_of_range",
            ) else "other"
            return catalog.text(key, language_code=language)

        result = schema.validate({"count": "20"})
        self.assertEqual(developer_feedback(result, "en-US"), "Send an integer from 1 to 9.")
        self.assertEqual(developer_feedback(result, "fa-IR"), "عدد بین ۱ تا ۹ بفرست.")
        self.assertEqual(developer_feedback(schema.validate({}), None), "فرم را بررسی کن.")
        self.assertIsNone(developer_feedback(schema.validate({"count": "۲", "note": "good"}), "en"))
