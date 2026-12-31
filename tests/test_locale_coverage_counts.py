"""Coverage count parity for immutable fallback catalogs at realistic sizes."""

import itertools
import random
import unittest

import batoon as bt


class LocaleCoverageCountTests(unittest.TestCase):
    def _assert_coverage(self, catalog, config, default, hint, normalized):
        # Independent key-by-key specification: exact first, then strictly
        # the primary subtag, and then the configured (possibly regional) default.
        counts = [0, 0, 0]
        for key in config[default]:
            source = default
            if normalized is not None and key in config.get(normalized, {}):
                counts[0] += 1
                source = normalized
            elif normalized is not None and "-" in normalized and key in config.get(
                normalized.split("-")[0], {}
            ):
                counts[1] += 1
                source = normalized.split("-")[0]
            else:
                counts[2] += 1
            self.assertEqual(catalog.text(key, language_code=hint), config[source][key])
        report = catalog.coverage(language_code=hint)
        self.assertEqual((report.exact, report.primary, report.default), tuple(counts))
        self.assertEqual(report.total, len(config[default]))

    def test_all_small_exact_primary_overlap_and_empty_subsets(self):
        keys = ("greeting", "Case", "case", "blank")
        default_values = {key: f"default {key}" for key in keys}
        subsets = [subset for size in range(len(keys) + 1)
                   for subset in itertools.combinations(keys, size)]
        for exact, primary in itertools.product(subsets, repeat=2):
            config = {
                "en-us": default_values,
                "fa-ir": {key: "" for key in exact},
                "fa": {key: f"متن {key}" for key in primary},
            }
            catalog = bt.LocaleCatalog(config, default="EN-US")
            for hint, normalized in (
                ("FA-iR", "fa-ir"), ("fa", "fa"), ("fa-AF", "fa-af"),
                ("EN-US", "en-us"), ("en-GB", "en-gb"), ("de", "de"),
                (None, None), ("fa_IR", None),
            ):
                self._assert_coverage(catalog, config, "en-us", hint, normalized)

    def test_full_catalog_sparse_and_overlapping_fallbacks(self):
        rng = random.Random(102)
        for size in (1, 2, 16, 32, 128):
            keys = [f"کلید{i}" for i in range(size)]
            for _ in range(10):
                config = {
                    "en": {key: f"default {key}" for key in keys},
                    "fa": {key: " " for key in keys if rng.randrange(2)},
                    "fa-ir": {key: "سلام" for key in keys if rng.randrange(2)},
                    "fa-latn-ir": {key: "😀" for key in keys if rng.randrange(2)},
                    "fa-latn": {key: "ignored intermediate script"
                                for key in keys if rng.randrange(2)},
                }
                catalog = bt.LocaleCatalog(config, default="en")
                for hint, normalized in (
                    ("FA-ir", "fa-ir"), ("fa-Latn-IR", "fa-latn-ir"),
                    ("fa-Latn-XX", "fa-latn-xx"), ("fa", "fa"),
                    ("en-GB", "en-gb"), ("fa-Latn", "fa-latn"),
                    ("fa--IR", None), ("\ud800", None), (7, None),
                ):
                    self._assert_coverage(catalog, config, "en", hint, normalized)
