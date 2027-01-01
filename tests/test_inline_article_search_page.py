"""Pure static literal local search pages, never provider query cursors."""
import copy
from dataclasses import FrozenInstanceError
from itertools import product
import pickle
import unittest
from unittest.mock import patch

import batoon as bt
from test_offline_network import block_external_network


class InlineArticleSearchPageTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(block_external_network())

    def test_eighty_matches_across_interleaved_registration_order(self):
        articles = tuple(bt.InlineArticle(str(i), f"Card {i}", "lesson body")
                         for i in range(100))
        aliases = {a.id: ("LESSON", "درس") for i,a in enumerate(articles) if i%5!=0}
        catalog = bt.InlineArticleCatalog(articles, keywords=aliases)
        matches = tuple(a for i,a in enumerate(articles) if i%5!=0)
        first = catalog.search_page("lesson")
        self.assertIs(type(first), bt.InlineArticleSearchPage)
        self.assertEqual(first.total_matches,80)
        self.assertEqual(first.next_offset,50)
        self.assertEqual(first.articles,matches[:50])
        self.assertEqual(first.articles,catalog.search("lesson"))
        second = catalog.search_page("lesson",offset=first.next_offset)
        self.assertEqual(second.total_matches,80)
        self.assertIsNone(second.next_offset)
        self.assertEqual(second.articles,matches[50:])
        self.assertTrue(all(a is b for a,b in zip(first.articles+second.articles,matches)))
        self.assertEqual(catalog.search_page("body").total_matches,0)
        aliases.clear()
        self.assertEqual(catalog.search_page("lesson"),first)

    def test_all_page_boundaries_and_empty_totals(self):
        cards = tuple(bt.InlineArticle(str(i),f"Card {i}","literal") for i in range(256))
        catalog = bt.InlineArticleCatalog(cards)
        for offset,limit in product((0,1,49,50,51,99,100,249,250,255,256),(1,3,49,50)):
            page = catalog.search_page(" ",offset=offset,limit=limit)
            self.assertEqual(page.articles,cards[offset:offset+limit])
            self.assertEqual(page.total_matches,256)
            self.assertEqual(page.next_offset,offset+limit if offset+limit<256 else None)
        empty = bt.InlineArticleCatalog(())
        for offset in (0,1,256):
            page = empty.search_page("",offset=offset)
            self.assertEqual((page.articles,page.total_matches,page.next_offset),((),0,None))
        page = catalog.search_page("Card 1",offset=256)
        first = catalog.search_page("Card 1")
        self.assertEqual((page.articles,page.total_matches,page.next_offset),((),first.total_matches,None))
        self.assertGreater(page.total_matches,0)

    def test_49_50_51_256_late_casefold_alias_continuation_oracle(self):
        cards = tuple(bt.InlineArticle(str(i),f"Card {i}","Straße درس body")
                      for i in range(256))
        for count in (49, 50, 51, 256):
            matched = cards[256-count:]
            aliases = {a.id: ("Straße", "درس") for a in matched}
            catalog = bt.InlineArticleCatalog(cards, keywords=aliases)
            query = "STRASSE\u2003درس"
            for offset,limit in product((0,1,49,50,51,255,256),(1,7,50)):
                page = catalog.search_page(query,offset=offset,limit=limit)
                self.assertEqual(page.total_matches,count)
                self.assertEqual(page.articles,matched[offset:offset+limit])
                self.assertTrue(all(a is b for a,b in zip(page.articles,matched[offset:offset+limit])))
                self.assertEqual(page.next_offset,offset+limit if offset+limit<count else None)
            self.assertEqual(catalog.search_page("body").total_matches,0)
            original_search = bt.InlineArticleCatalog.search
            with patch.object(bt.InlineArticleCatalog,"search",autospec=True,
                              side_effect=original_search) as shared:
                catalog.search_page(query,offset=50)
                shared.assert_called_once_with(catalog,query,limit=50)

    def test_casefold_alias_and_order_parity_independent_oracle(self):
        cards = (
            bt.InlineArticle("a","Straße درس","body only"),
            bt.InlineArticle("b","Course 😀","Straße درس"),
            bt.InlineArticle("c","دَرْس","body only"),
            bt.InlineArticle("d","كتاب","body only"),
        )
        aliases = {"a": ("GREEN","intro"), "b": ("STRASSE","green"), "c": ("green",)}
        native = bt.InlineArticleCatalog(cards,keywords=aliases)
        for query,offset,limit in product(("", "  \t", "strasse", "STRASSE green", "green intro",
                "درس", "دَرْس", "کتاب", "كتاب", "😀", "\u2003Green", "body only", "only"),range(6),(1,2,50)):
            terms = query.casefold().split()
            expected = tuple(a for a in cards if all(any(term in field.casefold()
                for field in (a.title,*aliases.get(a.id,()))) for term in terms))
            page = native.search_page(query,offset=offset,limit=limit)
            self.assertEqual(page.articles,expected[offset:offset+limit])
            self.assertEqual(page.total_matches,len(expected))
            self.assertEqual(page.next_offset,offset+limit if offset+limit<len(expected) else None)
            self.assertEqual(native.search(query,limit=limit),expected[:limit])

    def test_limits_types_and_old_search_unchanged(self):
        class CustomText(str):
            pass
        class CustomInt(int):
            pass
        class CustomCatalog(bt.InlineArticleCatalog):
            pass
        catalog=bt.InlineArticleCatalog(())
        for query in (None, 1, CustomText("a")):
            for fn in (catalog.search,catalog.search_page):
                with self.assertRaises(TypeError):
                    fn(query)
        for query in ("x"*257,"\ud800","😀"*257):
            for fn in (catalog.search,catalog.search_page):
                with self.assertRaises(ValueError):
                    fn(query)
        for query in ("x"*256,"😀"*256):
            self.assertEqual(catalog.search_page(query).total_matches,0)
        for name in ("offset","limit"):
            for bad in (None, True, 1.0, CustomInt(1)):
                with self.assertRaises(TypeError):
                    catalog.search_page("",**{name:bad})
        for bad in (-1,257):
            with self.assertRaises(ValueError):
                catalog.search_page("",offset=bad)
        for bad in (0,51):
            for fn in (catalog.search,catalog.search_page):
                with self.assertRaises(ValueError):
                    fn("",limit=bad)
        with self.assertRaises(TypeError):
            CustomCatalog(()).search_page("")
        self.assertEqual(CustomCatalog(()).search(""),())

    def test_native_page_is_fresh_immutable_and_does_not_show_card_text(self):
        article=bt.InlineArticle("synthetic-id","Synthetic title","Synthetic body")
        catalog=bt.InlineArticleCatalog([article])
        page=catalog.search_page("")
        self.assertIsNot(page,catalog.search_page(""))
        self.assertIs(page.articles[0],article)
        self.assertIs(copy.copy(page),page)
        self.assertIs(copy.deepcopy(page),page)
        self.assertNotIn("Synthetic",repr(page))
        with self.assertRaises(FrozenInstanceError):
            page.total_matches=0
        with self.assertRaises(TypeError):
            bt.InlineArticleSearchPage()
        with self.assertRaises(TypeError):
            pickle.dumps(page)
        with self.assertRaises(TypeError):
            page.__setstate__({})


if __name__ == "__main__":
    unittest.main()
