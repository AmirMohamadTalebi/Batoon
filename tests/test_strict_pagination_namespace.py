"""Opt-in ordinary navigation namespace checking preserves the legacy wire."""
import unittest
from collections.abc import Sequence

import batoon as bt


class TracedSequence(Sequence):
    def __init__(self, items):
        self.items = items
        self.calls = []
    def __len__(self):
        self.calls.append('len')
        return len(self.items)
    def __getitem__(self, item):
        self.calls.append('slice' if isinstance(item, slice) else 'get')
        return self.items[item]


class StrictPaginationNamespaceTests(unittest.TestCase):
    def test_reserved_namespace_visible_hidden_and_legacy(self):
        for data in ('page:2', 'page:', 'page:garbage', 'page:0', 'page:3:1'):
            for first in (True, False):
                items = [bt.InlineButton.callback('PRIVATE LABEL', data),
                         bt.InlineButton.callback('other', 'item:2')]
                if not first:
                    items.reverse()
                for page in (1, 2):
                    with self.assertRaises(ValueError) as caught:
                        bt.InlineKeyboard.paginate(items, namespace='page', page=page,
                                                  page_size=1, strict_namespace=True)
                    self.assertNotIn(data, str(caught.exception))
                    self.assertNotIn('PRIVATE LABEL', str(caught.exception))
                    legacy = bt.InlineKeyboard.paginate(items, namespace='page', page=page, page_size=1)
                    explicit = bt.InlineKeyboard.paginate(items, namespace='page', page=page, page_size=1,
                                                         strict_namespace=False)
                    self.assertEqual(legacy.to_dict(),explicit.to_dict())

    def test_exact_boundary_and_wire_parity(self):
        items = [bt.InlineButton.callback('item', x) for x in ('pages:1','Page:1','page','item:1')]
        items += [bt.InlineButton.link('link','https://example.invalid')]
        for page in (1,2,3):
            old = bt.InlineKeyboard.paginate(items, namespace='page', page=page, page_size=2)
            guarded = bt.InlineKeyboard.paginate(tuple(items), namespace='page', page=page,
                                                 page_size=2, strict_namespace=True)
            self.assertEqual(old.to_dict(),guarded.to_dict())

    def test_custom_sequence_default_and_guard_before_access(self):
        values=[bt.InlineButton.callback('a','page:2'),bt.InlineButton.callback('b','item:1')]
        one,two=TracedSequence(values),TracedSequence(values)
        self.assertEqual(bt.InlineKeyboard.paginate(one, namespace='page', page_size=1).to_dict(),
                         bt.InlineKeyboard.paginate(two, namespace='page', page_size=1, strict_namespace=False).to_dict())
        self.assertEqual(one.calls,two.calls)
        for flag in (True,1,None,'true'):
            seq=TracedSequence(values)
            with self.assertRaises(TypeError):
                bt.InlineKeyboard.paginate(seq, namespace='page', strict_namespace=flag)
            self.assertEqual(seq.calls,[])

    def test_native_bound_and_uninitialized(self):
        class CustomList(list): pass
        class CustomButton(bt.InlineButton): pass
        good=bt.InlineButton.callback('item','item:1')
        for inventory,error in ((CustomList([good]),TypeError),
                                ([good,CustomButton.callback('item','item:2')],TypeError),
                                ([good,object()],TypeError),
                                ([good,object.__new__(bt.InlineButton)],ValueError),
                                ([good]*257,ValueError)):
            with self.assertRaises(error):
                bt.InlineKeyboard.paginate(inventory,namespace='page',page_size=1,strict_namespace=True)
        for inventory in ([],[good]*256,tuple([good]*256)):
            self.assertEqual(bt.InlineKeyboard.paginate(inventory,namespace='page',page_size=1,
                              strict_namespace=True).to_dict(),
                             bt.InlineKeyboard.paginate(inventory,namespace='page',page_size=1).to_dict())
