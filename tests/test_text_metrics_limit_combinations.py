"""All limit combinations preserve independent inclusive budgets and error precedence."""
from itertools import product
from unittest import TestCase
import batoon as bt


def reference(counts, bounds):
    if all(bound is None for bound in bounds):
        return ValueError, "Text metrics require at least one explicit limit."
    for bound in bounds:
        if bound is not None:
            if type(bound) is not int:
                return TypeError, "Text metric limits must be plain integers or None."
            if bound < 0:
                return ValueError, "Text metric limits must be nonnegative."
    return bool, all(bound is None or count <= bound for count, bound in zip(counts, bounds))


class LimitCombinationTests(TestCase):
    def test_all_three_limit_combinations_match_reference(self):
        class IntSubclass(int):
            pass

        for raw in ("", "A", "سلام", "Aی😀", "e\u0301", "😀"*64, "ایران"*256):
            metrics = bt.measure_text(raw)
            counts = (len(raw), len(raw.encode("utf-8")), len(raw.encode("utf-16-le")) // 2)
            choices = [(None, -1, 0, count-1, count, count+1, 10**80, True, 1.0, IntSubclass(8))
                       for count in counts]
            for bounds in product(*choices):
                kind, expected = reference(counts, bounds)
                kwargs = dict(zip(("max_codepoints", "max_utf8_bytes", "max_utf16_units"), bounds))
                if kind is bool:
                    self.assertIs(metrics.fits(**kwargs), expected)
                else:
                    with self.assertRaises(kind) as error:
                        metrics.fits(**kwargs)
                    self.assertEqual(str(error.exception), expected)
