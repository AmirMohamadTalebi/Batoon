"""Opt-in photo matching must use one genuine variant for every condition."""
import unittest
from unittest.mock import AsyncMock

import batoon as bt
import httpx
from test_typed_media_filters import VALID


def photo(file_id, width, height, size=None):
    raw = {'file_id':file_id,'file_unique_id':'unique-'+file_id,'width':width,'height':height}
    if size is not None:
        raw['file_size']=size
    return raw


class PhotoAnyVariantTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        def forbidden(_):
            self.fail('filter must never request network')
        self.http=httpx.AsyncClient(transport=httpx.MockTransport(forbidden),trust_env=False)
        self.addAsyncCleanup(self.http.aclose)
        self.bots=(bt.Bot('synthetic',http_client=self.http),
                   bt.Bot('1:synthetic',platform='telegram',http_client=self.http))

    def message(self, bot, **extra):
        return bt.Message.from_dict(bot,{'message_id':11,'date':1,
            'chat':{'id':42,'type':'private'},'from':{'id':7,'first_name':'Mock','is_bot':False},**extra})

    def test_same_variant_matches_all_constraints(self):
        for bot in self.bots:
            m=self.message(bot,photo=[photo('small',100,200,100),photo('big',600,700,10000)],
                           caption='receipt')
            self.assertEqual(m.choose_photo(max_size=200).file_id,'small')
            for typed in (False,True):
                self.assertFalse(bt.filters.photo(max_size=200,require_typed=typed).matches(m))
                self.assertTrue(bt.filters.photo(any_variant=True,require_typed=typed,max_size=200,
                    min_width=80,max_height=200,file_id='small',file_unique_id='unique-small',
                    caption='receipt').matches(m))
                for kwargs in ({'file_id':'big'},{'file_unique_id':'unique-big'},
                               {'min_width':600},{'min_height':700},{'caption':'other'}):
                    self.assertFalse(bt.filters.photo(any_variant=True,require_typed=typed,
                                                     max_size=200,**kwargs).matches(m))

    def test_unknown_sizes_and_malformed_variants(self):
        for bot in self.bots:
            for size in (None,False,-1,1.5,'100'):
                m=self.message(bot,photo=[photo('small',100,200,size)])
                self.assertFalse(bt.filters.photo(any_variant=True,max_size=200).matches(m))
                self.assertTrue(bt.filters.photo(any_variant=True,max_width=200).matches(m))
            for broken in ({'file_id':'https://example.invalid/a'},
                           {'width':False},{'file_unique_id':''},{'file_id':'attach://file'}):
                m=self.message(bot,photo=[{**photo('small',100,200,100),**broken}])
                self.assertFalse(bt.filters.photo(any_variant=True,max_size=200).matches(m))

    def test_exact_boolean_and_photo_only(self):
        for kind in VALID:
            factory=getattr(bt.filters,kind)
            for flag in (1,None,'true',[]):
                with self.assertRaises(TypeError):
                    factory(any_variant=flag)
            if kind!='photo':
                with self.assertRaises(ValueError):
                    factory(any_variant=True)

    def test_default_flag_parity(self):
        # Catches unintended changes to ordinary, structural, and provider media matching.
        bot=AsyncMock(spec=bt.Bot)
        for kind,valid in VALID.items():
            factory=getattr(bt.filters,kind)
            for raw in (dict(valid),{'file_id':'incomplete'}, {},None):
                value=[raw] if kind=='photo' else raw
                m=self.message(bot,**{kind:value},caption='test')
                for typed in (False,True):
                    for opts in ({},{'caption':'test'},{'caption':'other'},
                                 {'file_id':valid['file_id']},{'max_size':200}):
                        old=factory(require_typed=typed,**opts).matches(m)
                        explicit=factory(require_typed=typed,any_variant=False,**opts).matches(m)
                        self.assertEqual(old,explicit)
        self.assertEqual(bot.mock_calls,[])
