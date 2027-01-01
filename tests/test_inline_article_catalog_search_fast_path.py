"""Ordinary local literal catalog search preserves exact result references."""
import itertools
import unittest

from batoon import InlineArticle, InlineArticleCatalog


class ExampleCatalog(InlineArticleCatalog):
    pass


class InlineArticleCatalogSearchFastPathTests(unittest.TestCase):
    def test_native_and_inherited_search_match_reference(self):
        names = ("چای سبز", "Coffee", "Straße", "Café", "گیاه 🌱", "پیراهن آبی")
        fragments = ("سبز", "coffee", "STRASSE", "کالا", "new", "گیاه", "🌱", "Cafe",
                     "مدل 255", "unknown", "", "آبی", "body")
        items = tuple(InlineArticle(f"item-{i}", f"{names[i % len(names)]} مدل {i}",
                                    "ordinary body excluded")
                      for i in range(256))
        aliases = {item.id: ("new", f"کالا {i}", names[i % len(names)], "shop")
                   for i, item in enumerate(items)}
        for size in (0, 1, 5, 50, 256):
            articles = items[:size]
            config = {item.id: aliases[item.id] for item in articles}
            catalogs = (InlineArticleCatalog(articles, keywords=config),
                        ExampleCatalog(articles, keywords=config))
            fields = [(item, tuple(value.casefold() for value in (item.title, *config[item.id])))
                      for item in articles]
            for first, second, limit in itertools.product(fragments, fragments, (1, 3, 50)):
                query = f"{first}\t{second}"
                terms = query.casefold().split()
                expected = tuple(item for item, values in fields
                                 if all(any(term in value for value in values)
                                        for term in terms))[:limit]
                for catalog in catalogs:
                    result = catalog.search(query, limit=limit)
                    self.assertEqual(len(result), len(expected))
                    for actual, reference in zip(result, expected):
                        self.assertIs(actual, reference)

    def test_validation_precedes_matching(self):
        item = InlineArticle("item", "Tea", "ordinary")
        for cls in (InlineArticleCatalog, ExampleCatalog):
            catalog = cls((item,))
            for query, limit, error, message in (
                (None, 0, ValueError, "Inline article catalog limit must be between 1 and 50."),
                (None, True, TypeError, "Inline article catalog limit must be a plain integer."),
                (None, 1, TypeError, "Inline article catalog query must be a plain string."),
                ("a" * 257, 1, ValueError, "Inline article catalog query exceeds 256 characters."),
            ):
                with self.assertRaises(error) as caught:
                    catalog.search(query, limit=limit)
                self.assertEqual(str(caught.exception), message)


if __name__ == "__main__":
    unittest.main()
