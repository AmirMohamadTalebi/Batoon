"""Version transition regression tests for targeted CI."""
import unittest

from ci_versions import is_patch_upgrade


class VersionSelectionTests(unittest.TestCase):
    def test_only_increasing_fourth_component_selects_patch_checks(self):
        for previous, current in (
            ("0.1.25.2", "0.1.25.3"), ("0.1.25.2", "0.1.25.12"),
            ("0.1.25.9", "0.1.25.10"), ("1.0.0.0", "1.0.0.1"),
        ):
            with self.subTest(previous=previous, current=current):
                self.assertTrue(is_patch_upgrade(previous, current))

    def test_first_second_third_downgrade_and_unchanged_are_full(self):
        previous = "0.1.25.2"
        for current in ("1.1.25.3", "0.2.25.3", "0.1.26.3", "0.1.25.2", "0.1.25.1"):
            with self.subTest(current=current):
                self.assertFalse(is_patch_upgrade(previous, current))

    def test_legacy_transition_and_noncanonical_versions_are_full_in_both_directions(self):
        current = "0.1.25.2"
        for other in (
            "0.25.3", "0.25.4", "0.1.25.1rc1", "0.1.25.3rc1", "0.1.25.3+local",
            "0.1.25.03", "0.1.25.٣", "0.1.25.3.0", "0.1.25.3\n", None,
        ):
            with self.subTest(other=other):
                self.assertFalse(is_patch_upgrade(other, current))
                self.assertFalse(is_patch_upgrade(current, other))
        self.assertFalse(is_patch_upgrade("0.25.3", "0.25.4"))
