"""Deferred direct public constructor reentry regressions for immutable SDK helpers."""

from dataclasses import replace
import unittest

import batoon as bt


class ImmutableHelperReentryTests(unittest.TestCase):
    def assert_reentry_rejected(self, target, *args, **kwargs):
        with self.assertRaises(TypeError) as caught:
            target.__init__(*args, **kwargs)
        self.assertNotIn("synthetic-private-marker", str(caught.exception))

    def test_locale_catalog_reentry_preserves_exact_primary_and_default(self):
        translations = {"fa": {"hello": "سلام"}, "en": {"hello": "Hello"}}
        catalog = bt.LocaleCatalog(translations, default="fa")
        equivalent = bt.LocaleCatalog(translations, default="fa")
        before = (catalog.default, catalog.text("hello"), catalog.text("hello", language_code="en-US"), repr(catalog))
        for table, default in (
            ({"ar": {"hello": "مرحباً"}}, "ar"),
            ({"fa": {"hello": "changed"}}, "fa"),
            ({"synthetic-private-marker": {}}, "synthetic-private-marker"),
            ([], None), ({}, "fa"),
        ):
            self.assert_reentry_rejected(catalog, table, default=default)
            self.assertEqual((catalog.default, catalog.text("hello"),
                              catalog.text("hello", language_code="en-US"), repr(catalog)), before)
            self.assertEqual(catalog, equivalent)

    def test_form_schema_reentry_preserves_configured_order_and_validation(self):
        fields = {"quantity": bt.FormField.integer(minimum=1, maximum=9),
                  "category": bt.FormField.choice(["فنی", "مالی"])}
        schema = bt.FormSchema(fields)
        equivalent = bt.FormSchema(fields)
        before = repr(schema)
        for replacement in ({"new": bt.FormField.text()}, fields, {},
                            {"synthetic-private-marker": 3}, []):
            self.assert_reentry_rejected(schema, replacement)
            accepted = schema.validate({"category": "فنی", "quantity": "۲"})
            self.assertTrue(accepted.ok)
            self.assertEqual(list(accepted.values.items()), [("quantity", 2), ("category", "فنی")])
            rejected = schema.validate({"quantity": "0", "new": "text"})
            self.assertEqual((rejected.invalid_keys, rejected.missing_keys, rejected.unknown_keys),
                             (("quantity",), ("category",), ("new",)))
            self.assertEqual(repr(schema), before)
            self.assertEqual(schema, equivalent)

    def test_callback_revision_reentry_valid_and_invalid_config_never_change_codec(self):
        codec = bt.CallbackRevision("catalog", revision=2, minimum=1, maximum=9)
        equivalent = bt.CallbackRevision(namespace="catalog", revision=2, minimum=1, maximum=9)
        before = (codec.namespace, codec.revision, codec.minimum, codec.maximum, hash(codec), repr(codec))
        for namespace, revision, minimum, maximum in (
            ("other", 3, 0, 100),
            ("catalog", 2, 1, 9),
            ("synthetic-private-marker:invalid", 2, 1, 9),
            (None, 2, 1, 9),
            ("catalog", True, 1, 9),
            ("catalog", -1, 1, 9),
            ("catalog", 2, 9, 1),
        ):
            self.assert_reentry_rejected(codec, namespace, revision=revision, minimum=minimum, maximum=maximum)
            self.assertEqual((codec.namespace, codec.revision, codec.minimum, codec.maximum,
                              hash(codec), repr(codec)), before)
            self.assertEqual(codec, equivalent)
            self.assertEqual(codec.encode(3), "catalog:2:3")
            self.assertEqual(codec.decode("catalog:2:3"), bt.CallbackRevisionResult(3, None))
            self.assertEqual(codec.decode("catalog:1:3").reason, "stale")
            self.assertEqual(codec.decode("catalog:2:0").reason, "out_of_range")
        changed = replace(codec, revision=3, maximum=10)
        self.assertEqual(changed, bt.CallbackRevision("catalog", revision=3, minimum=1, maximum=10))
        self.assertEqual(changed.encode(10), "catalog:3:10")
        self.assertEqual(codec.encode(3), "catalog:2:3")
        # Only the namespace was positional before this change.
        with self.assertRaises(TypeError):
            bt.CallbackRevision("catalog", 2, 1, 9)
        match codec:
            case bt.CallbackRevision("catalog", revision=2, minimum=1, maximum=9):
                matched = True
            case _:
                matched = False
        self.assertTrue(matched)

    def test_callback_revision_result_reentry_and_dataclass_api_preserved(self):
        for result in (bt.CallbackRevisionResult(0, None),
                       bt.CallbackRevisionResult(value=None, reason="stale")):
            before = (result.value, result.reason, result.ok, hash(result), repr(result))
            equivalent = bt.CallbackRevisionResult(result.value, result.reason)
            for value, reason in ((1, None), (None, "malformed"), (None, None), (True, None),
                                  (2**63, None), (3, "stale"), (None, "synthetic-private-marker")):
                self.assert_reentry_rejected(result, value, reason)
                self.assertEqual((result.value, result.reason, result.ok, hash(result), repr(result)), before)
                self.assertEqual(result, equivalent)
            self.assertEqual(replace(result, value=7, reason=None), bt.CallbackRevisionResult(7, None))
            self.assertEqual(replace(result, value=None, reason="out_of_range"),
                             bt.CallbackRevisionResult(None, "out_of_range"))
            match result:
                case bt.CallbackRevisionResult(value, reason):
                    self.assertEqual((value, reason), before[:2])
                case _:
                    self.fail("Result positional match contract changed")

    def test_form_result_reentry_success_failure_empty_and_zero_preserved(self):
        field = bt.FormField.text(min_length=0)
        results = (
            bt.FormResult("synthetic-private-marker", None),
            bt.FormResult(value=0, reason=None),
            field.parse(""), field.parse(None),
        )
        for result in results:
            before = (result.value, result.reason, result.ok, hash(result), repr(result))
            equivalent = bt.FormResult(result.value, result.reason)
            self.assertNotIn("synthetic-private-marker", repr(result))
            for value, reason in (("other", None), (0, None), (None, "missing"), (None, None),
                                  (True, None), ([], None), (1, "too_short"),
                                  (None, "synthetic-private-marker")):
                self.assert_reentry_rejected(result, value=value, reason=reason)
                self.assertEqual((result.value, result.reason, result.ok, hash(result), repr(result)), before)
                self.assertEqual(result, equivalent)
            self.assertEqual(replace(result, value=2, reason=None), bt.FormResult(2, None))
            self.assertEqual(replace(result, value=None, reason="too_long"),
                             bt.FormResult(None, "too_long"))
            match result:
                case bt.FormResult(value, reason):
                    self.assertEqual((value, reason), before[:2])
                case _:
                    self.fail("Result positional match contract changed")

    def test_first_construction_still_reports_neutral_validation_error_types(self):
        invalid = (
            (TypeError, bt.LocaleCatalog, ([],), {"default": "fa"}),
            (ValueError, bt.LocaleCatalog, ({},), {"default": "fa"}),
            (ValueError, bt.LocaleCatalog, ({"fa": {"x": "synthetic-private-marker\ud800"}},), {"default": "fa"}),
            (TypeError, bt.FormSchema, ([],), {}),
            (ValueError, bt.FormSchema, ({},), {}),
            (TypeError, bt.CallbackRevision, (None,), {"revision": 1, "minimum": 1, "maximum": 9}),
            (TypeError, bt.CallbackRevision, ("catalog",), {"revision": True, "minimum": 1, "maximum": 9}),
            (ValueError, bt.CallbackRevision, ("synthetic-private-marker:invalid",),
             {"revision": 1, "minimum": 1, "maximum": 9}),
            (ValueError, bt.CallbackRevision, ("catalog",), {"revision": 1, "minimum": 9, "maximum": 1}),
            (ValueError, bt.CallbackRevisionResult, (True, None), {}),
            (ValueError, bt.CallbackRevisionResult, (None, "synthetic-private-marker"), {}),
            (ValueError, bt.FormResult, (None, None), {}),
            (ValueError, bt.FormResult, ([], None), {}),
            (ValueError, bt.FormResult, (None, "synthetic-private-marker"), {}),
        )
        for index, (error_type, constructor, args, kwargs) in enumerate(invalid):
            with self.subTest(case=index), self.assertRaises(error_type) as caught:
                constructor(*args, **kwargs)
            self.assertNotIn("synthetic-private-marker", str(caught.exception))

    def test_invalid_manual_first_init_does_not_publish_partial_generated_fields(self):
        # If someone explicitly allocates an uninitialized object, invalid
        # first initialization must not install a guard sentinel or any of
        # the validated fields. This is not an alternate supported factory.
        for constructor, bad_args, bad_kwargs, good_args, good_kwargs, fields in (
            (bt.CallbackRevision, ("catalog",), {"revision": -1, "minimum": 1, "maximum": 9},
             ("catalog",), {"revision": 2, "minimum": 1, "maximum": 9},
             ("namespace", "revision", "minimum", "maximum")),
            (bt.CallbackRevisionResult, (True, None), {}, (2, None), {}, ("value", "reason")),
            (bt.FormResult, (None, "synthetic-private-marker"), {}, ("valid", None), {}, ("value", "reason")),
        ):
            bare = object.__new__(constructor)
            with self.assertRaises(ValueError):
                bare.__init__(*bad_args, **bad_kwargs)
            for name in fields:
                self.assertFalse(hasattr(bare, name))
            bare.__init__(*good_args, **good_kwargs)
            self.assertEqual(bare, constructor(*good_args, **good_kwargs))

    def test_existing_factory_only_form_containers_still_reject_direct_init(self):
        rule = bt.FormField.integer(minimum=1, maximum=3)
        schema = bt.FormSchema({"count": rule})
        result = schema.validate({"count": "۲"})
        self.assert_reentry_rejected(rule)
        self.assert_reentry_rejected(result)
        with self.assertRaises(TypeError):
            bt.FormField()
        with self.assertRaises(TypeError):
            bt.FormSchemaResult()
        self.assertEqual(rule.parse("۲"), bt.FormResult(2, None))
        self.assertEqual(result.values, {"count": 2})
