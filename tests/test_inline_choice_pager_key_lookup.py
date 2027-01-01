"""Pure lookup of developer-configured stable item keys in local pages."""
import unittest

import batoon as bt


def pager(items, *, page_size=2, columns=2):
    return bt.InlineChoicePager(items, item_namespace="items", navigation_namespace="pages",
                                revision=1, page_size=page_size, columns=columns)


class InlineChoicePagerKeyLookupTests(unittest.TestCase):
    def test_exact_keys_duplicate_labels_and_existing_page_identity(self):
        items = [("tea","چای"), ("Tea","چای"), ("چای","چای"), ("milk","شیر"),
                 ("bread","نان")]
        catalog = pager(items)
        for index,(key,_) in enumerate(items):
            found = catalog.page_for_key(key)
            self.assertIs(found,catalog.page(index//2+1))
            self.assertIn(key,found.item_keys)
        self.assertIsNone(catalog.page_for_key("TEA"))
        self.assertIsNone(catalog.page_for_key(" tea"))
        self.assertIsNone(catalog.page_for_key("missing"))
        self.assertIsNot(catalog.page_for_key("tea").keyboard(),
                         catalog.page_for_key("tea").keyboard())
        items.clear()
        self.assertEqual(catalog.page_for_key("bread").number,3)

    def test_refreshed_order_removed_keys_and_original_unchanged(self):
        original = pager([("a","A"),("b","B"),("c","C"),("d","D"),("e","E")])
        refreshed = original.replace_choices([("e","E"),("d","D"),("a","A"),("c","C")],
                                             next_revision=2)
        self.assertEqual(original.page_for_key("e").number,3)
        self.assertEqual(refreshed.page_for_key("e").number,1)
        self.assertEqual(original.page_for_key("a").number,1)
        self.assertEqual(refreshed.page_for_key("a").number,2)
        self.assertIs(original.page_for_key("b"),original.page())
        self.assertIsNone(refreshed.page_for_key("b"))

    def test_maximum_catalog_and_reference_page_order(self):
        items = [(f"item-{i}",f"محصول {i}") for i in range(256)]
        for size in (1,8,64,256):
            catalog=pager(items,page_size=size,columns=4)
            for index,(key,_) in enumerate(items):
                self.assertIs(catalog.page_for_key(key),catalog.page(index//size+1))
            self.assertIsNone(catalog.page_for_key("item-256"))
            self.assertIsNone(catalog.page_for_key("x"*64))

    def test_plain_bounded_key_validation(self):
        catalog=pager({"x":"X"})
        class CustomKey(str):
            pass
        for key in (None,1,True,CustomKey("x"),[]):
            with self.assertRaisesRegex(TypeError,"plain string"):
                catalog.page_for_key(key)
        for key in (""," ","x"*65):
            with self.assertRaisesRegex(ValueError,"bounded, nonblank"):
                catalog.page_for_key(key)
        with self.assertRaisesRegex(ValueError,"valid UTF-8"):
            catalog.page_for_key("\ud800")
        self.assertIsNone(catalog.page_for_key("unknown"))
        self.assertIs(catalog.page_for_key("x"),catalog.page())


if __name__=="__main__":
    unittest.main()
