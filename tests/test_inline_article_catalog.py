"""Literal developer-owned article search using synthetic local fixtures."""
import copy
from dataclasses import FrozenInstanceError
from itertools import product
import pickle
import unittest

import batoon as bt
from test_offline_network import block_external_network


class InlineArticleCatalogTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(block_external_network())

    def test_persian_finglish_store_search_and_body_exclusion(self):
        tea = bt.InlineArticle("tea", "چای سبز", "دمنوش گرم")
        coffee = bt.InlineArticle("coffee", "قهوه", "چای در متن توضیح")
        cake = bt.InlineArticle("cake", "CAKE", "کیک شکلاتی")
        articles = [coffee, tea, cake]
        aliases = {"tea": ("chai", "Green tea"), "cake": ("kik", "کیک")}
        catalog = bt.InlineArticleCatalog(articles, keywords=aliases)
        self.assertIs(catalog.search("چای")[0], tea)
        self.assertEqual(catalog.search("CHAI"), (tea,))
        self.assertEqual(catalog.search("green سبز"), (tea,))
        self.assertEqual(catalog.search("دمنوش"), ())
        self.assertEqual(catalog.search("coffee"), ())  # ID is not an implicit alias.
        self.assertEqual(catalog.search("کیک CAKE"), (cake,))
        self.assertEqual(catalog.search("tea cake"), ())
        self.assertEqual(catalog.search("  "), tuple(articles))
        self.assertEqual(catalog.search("", limit=2), (coffee, tea))

        articles.clear()
        aliases["tea"] = ("changed",)
        self.assertEqual(catalog.search("chai"), (tea,))
        self.assertEqual(catalog.search("changed"), ())

    def test_plain_casefold_substrings_no_guessing_and_original_order(self):
        items = (
            bt.InlineArticle("A", "Straße", "body"),
            bt.InlineArticle("a", "STRASSE", "body"),
            bt.InlineArticle("3", "Café", "body"),
            bt.InlineArticle("4", "Cafe", "body"),
            bt.InlineArticle("5", "repeat", "body"),
        )
        catalog = bt.InlineArticleCatalog(items, keywords={"5": ("first", "second", "foo-bar")})
        self.assertEqual(catalog.search("strasse"), items[:2])
        self.assertEqual(catalog.search("cafe"), (items[3],))
        self.assertEqual(catalog.search("cafe\u0301"), ())
        self.assertEqual(catalog.search("first\tsecond"), (items[4],))
        self.assertEqual(catalog.search("foo-bar"), (items[4],))
        self.assertEqual(catalog.search("foob"), ())
        self.assertEqual(catalog.search("STRASSE", limit=1), (items[0],))
        self.assertEqual(catalog.search("peat"), (items[4],))

    def test_search_reference_matches(self):
        labels = ("آب", "tea", "Tea Coffee", "Straße", "Café", "😀 dessert")
        items = tuple(bt.InlineArticle(str(i), label, "ordinary not searched")
                      for i, label in enumerate(labels))
        aliases = {str(i): ("alias " + label, f"item{i}") for i, label in enumerate(labels)}
        catalog = bt.InlineArticleCatalog(items, keywords=aliases)
        fragments = ("tea", "coffee", "item", "آب", "😀", "café", "ordinary", "", "ss", "TEA")
        for first, second, limit in product(fragments, fragments, (1, 3, 50)):
            query = first + " " + second
            terms = query.casefold().split()
            expected = tuple(item for item in items
                             if all(any(term in value.casefold()
                                        for value in (item.title, *aliases[item.id]))
                                    for term in terms))[:limit]
            self.assertEqual(catalog.search(query, limit=limit), expected)

    def test_bounds_and_validation(self):
        tea = bt.InlineArticle("tea", "Tea", "body")
        for items, keywords in (
            ((tea, tea), None), ((tea,), {"unknown": ("alias",)}),
            ((tea,), {"tea": ["alias"]}), ((tea,), {"tea": ("",)}),
            ((tea,), {"tea": (" ",)}), ((tea,), {"tea": ("x" * 129,)}),
            ((tea,), {"tea": ("x",) * 17}), ((tea,), {"tea": ("\ud800",)}),
            ((tea,), {"tea": (10,)}), ([object()], None), (tea, None),
        ):
            with self.assertRaises((TypeError, ValueError)):
                bt.InlineArticleCatalog(items, keywords=keywords)
        catalog = bt.InlineArticleCatalog((tea,), keywords={"tea": ()})
        for query in (None, 7, "x" * 257, "\ud800"):
            with self.assertRaises((TypeError, ValueError)):
                catalog.search(query)
        for limit in (0, 51, True, 1.5):
            with self.assertRaises((TypeError, ValueError)):
                catalog.search("", limit=limit)
        articles = tuple(bt.InlineArticle(str(i), "Title", "body") for i in range(257))
        bounded = bt.InlineArticleCatalog(articles[:256])
        self.assertEqual(bounded.search(""), articles[:50])
        with self.assertRaises(ValueError):
            bt.InlineArticleCatalog(articles)
        large = tuple(bt.InlineArticle(str(i), "x", "a" * 4096) for i in range(128))
        self.assertEqual(len(bt.InlineArticleCatalog(large[:127]).search("")), 50)
        with self.assertRaises(ValueError):
            bt.InlineArticleCatalog(large)
        with self.assertRaises(ValueError):
            bt.InlineArticleCatalog(large[:127], keywords={str(i): ("x" * 128,) * 16 for i in range(4)})
        self.assertEqual(bt.InlineArticleCatalog(()).search(""), ())

    def test_immutable_catalog_and_no_retained_private_repr(self):
        article = bt.InlineArticle("synthetic-id", "synthetic title", "synthetic body")
        catalog = bt.InlineArticleCatalog([article], keywords={"synthetic-id": ("synthetic alias",)})
        self.assertNotIn("synthetic", repr(catalog))
        self.assertIs(copy.copy(catalog), catalog)
        self.assertIs(copy.deepcopy(catalog), catalog)
        self.assertIs(catalog.search("")[0], article)
        with self.assertRaises(FrozenInstanceError):
            catalog._entries = ()
        with self.assertRaises(TypeError):
            catalog.__init__(())
        with self.assertRaises(TypeError):
            pickle.dumps(catalog)
        with self.assertRaises(TypeError):
            catalog.__setstate__({})


if __name__ == "__main__":
    unittest.main()
