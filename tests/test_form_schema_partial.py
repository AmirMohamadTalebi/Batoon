import unittest
import batoon as bt

class FormSchemaPartialTests(unittest.TestCase):
    def test_selected_canonical_values_without_completeness(self):
        schema = bt.FormSchema({
            'name': bt.FormField.text(trim=True),
            'quantity': bt.FormField.integer(minimum=0, maximum=9),
            'date': bt.FormField.iso_date(),
        })
        raw = {'date': '۲۰۲۶-۱۲-۲۴', 'quantity': '۰'}
        result = schema.validate_partial(raw)
        self.assertIsInstance(result, bt.FormSchemaResult)
        self.assertTrue(result.ok)
        self.assertEqual(list(result.values), ['quantity', 'date'])
        self.assertEqual(result.values, {'quantity': 0, 'date': '2026-12-24'})
        self.assertEqual(result.missing_keys, ())
        self.assertEqual(result.issues, ())
        raw['quantity'] = '8'
        changed = result.values
        changed['quantity'] = 7
        self.assertEqual(result.values['quantity'], 0)
        full = schema.validate(raw)
        self.assertFalse(full.ok)
        self.assertEqual(full.missing_keys, ('name',))
        with self.assertRaises(ValueError):
            _ = full.values
        complete = {'name': ' A ', **raw}
        self.assertEqual(schema.validate_partial(complete), schema.validate(complete))

    def test_invalid_unknown_and_missing_order_and_empty(self):
        schema = bt.FormSchema({
            'one': bt.FormField.integer(minimum=0, maximum=9),
            'two': bt.FormField.text(),
            'three': bt.FormField.text(),
        })
        raw = {'unknown-private': object(), 'three': None,
               'one': '10', 'other-private': 'private-value'}
        result = schema.validate_partial(raw)
        self.assertFalse(result.ok)
        self.assertEqual(result.missing_keys, ())
        self.assertEqual(result.invalid_keys, ('one', 'three'))
        self.assertEqual(result.unknown_keys, ('unknown-private', 'other-private'))
        self.assertEqual([(i.key, i.kind, i.reason) for i in result.issues], [
            ('one', 'invalid', 'out_of_range'), ('three', 'invalid', 'missing'),
            ('unknown-private', 'unknown', None), ('other-private', 'unknown', None),
        ])
        self.assertNotIn('private', repr(result))
        self.assertNotIn('private', repr(result.issues))
        with self.assertRaises(ValueError) as caught:
            _ = result.values
        self.assertNotIn('private', str(caught.exception))
        complete = schema.validate(raw)
        self.assertEqual([(i.key, i.kind) for i in complete.issues], [
            ('one', 'invalid'), ('two', 'missing'), ('three', 'invalid'),
            ('unknown-private', 'unknown'), ('other-private', 'unknown'),
        ])
        empty = schema.validate_partial({})
        self.assertTrue(empty.ok)
        self.assertEqual(empty.values, {})
        self.assertEqual(empty.results, {})
        self.assertEqual(empty.issues, ())
        self.assertFalse(schema.validate({}).ok)

    def test_same_input_validation_and_budgets(self):
        schema = bt.FormSchema({str(i): bt.FormField.text() for i in range(10)})
        class Map(dict):
            pass
        for raw, error in ((Map(), TypeError), ({1: 'x'}, TypeError),
                           ({'PRIVATE\ud800': 'x'}, ValueError),
                           ({str(i): 'x' for i in range(65)}, ValueError),
                           ({str(i): '😀' * 4096 for i in range(8)}, ValueError)):
            for validate in (schema.validate, schema.validate_partial):
                with self.assertRaises(error) as caught:
                    validate(raw)
                self.assertNotIn('PRIVATE', str(caught.exception))
                self.assertIsNone(caught.exception.__context__)
        invalid = schema.validate_partial({'0': 'x' * 4097, '1': 'PRIVATE\ud800'})
        self.assertFalse(invalid.ok)
        self.assertEqual(invalid.invalid_keys, ('0', '1'))
        self.assertEqual(invalid.missing_keys, ())
        self.assertNotIn('PRIVATE', repr(invalid))

    def test_new_private_name_does_not_change_subclass_dispatch(self):
        class Custom(bt.FormSchema):
            def _validate(self, values, *, require_all):
                raise AssertionError('The newly factored helper must not become virtual.')
        schema = Custom({'name': bt.FormField.text()})
        self.assertEqual(schema.validate({'name': 'A'}).values, {'name': 'A'})
        self.assertTrue(schema.validate_partial({}).ok)

    def test_explicit_partial_mode_metadata_does_not_change_value_equality(self):
        schema = bt.FormSchema({"name": bt.FormField.text()})
        partial = schema.validate_partial({"name": "A"})
        full = schema.validate({"name": "A"})
        self.assertTrue(partial.is_partial)
        self.assertFalse(full.is_partial)
        self.assertEqual(partial, full)
        self.assertEqual(repr(partial), repr(full))
        self.assertTrue(schema.validate_partial({}).is_partial)
        self.assertFalse(schema.validate({}).is_partial)
        invalid = schema.validate_partial({"name": None})
        with self.assertRaisesRegex(ValueError, "supplied form fields"):
            _ = invalid.values
        with self.assertRaisesRegex(ValueError, "complete form"):
            _ = schema.validate({}).values
