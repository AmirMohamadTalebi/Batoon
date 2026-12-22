"""Version transition regression tests for targeted CI."""
import unittest

from ci_versions import allows_path_selection


class ChangedPathEligibilityTests(unittest.TestCase):
    def test_regular_versions_use_paths_not_the_changed_component(self):
        for old, new in (
            ("0.1.31.0", "0.1.31.0"), ("0.1.31.2", "0.1.31.3"),
            ("0.1.31.9", "0.1.32.0"), ("0.1.32.2", "0.2.0.0"),
            ("1.2.3.4", "2.0.0.0"), ("0.2.9.0", "0.2.10.0"),
            ("0.1.25.9", "0.1.25.10"), ("1.0.0.0", "1.0.0.1"),
        ):
            with self.subTest(old=old, new=new):
                self.assertTrue(allows_path_selection(old, new))

    def test_uncertain_or_beta_transition_requires_full(self):
        for old, new in (
            ("0.1.31.2", "0.1.31.1"), ("0.2.1.0", "0.1.99.9"),
            ("0.1.31.9", "1.0.0"), ("0.1.31.9", "1.0.0.0"),
            ("0.25.3", "0.1.25.2"), ("0.1.31.0rc1", "0.1.31.0"),
            ("0.1.31.0", "0.1.31.01"), ("0.1.31.0", "0.1.31.٣"), (None, "0.1.31.1"),
        ):
            with self.subTest(old=old, new=new):
                self.assertFalse(allows_path_selection(old, new))

    def test_noncanonical_versions_are_full_in_both_directions(self):
        current = "0.1.30.2"
        for other in ("0.25.3", "0.1.30.2rc1", "0.1.30.2+local", "0.1.30.02",
                      "0.1.30.٣", "0.1.30.2.0", "0.1.30.2\n", None):
            with self.subTest(other=other):
                self.assertFalse(allows_path_selection(other, current))
                self.assertFalse(allows_path_selection(current, other))
