"""Pure native descriptor group shapes, not provider calls or media inspection."""
from contextlib import ExitStack
import unittest
from unittest.mock import PropertyMock, patch

import batoon as bt
from test_offline_network import block_external_network


class PackPhotoVideoAlbumsTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(block_external_network())

    def descriptors(self, count):
        return tuple(bt.AlbumPhoto(f"synthetic-photo-{i}") if i%2==0
                     else bt.AlbumVideo(f"synthetic-video-{i}") for i in range(count))

    def test_practical_no_singleton_tails(self):
        for count,cap,expected in ((11,10,(9,2)),(21,10,(10,9,2)),(7,3,(3,2,2)),
                                   (10,10,(10,)),(12,10,(10,2)),(4,3,(2,2)),(0,10,())):
            descriptors=self.descriptors(count)
            groups=bt.pack_photo_video_albums(descriptors,max_items=cap)
            self.assertEqual(tuple(map(len,groups)),expected)
            result=tuple(item for group in groups for item in group)
            self.assertTrue(all(a is b for a,b in zip(result,descriptors)))
            self.assertEqual(len(result),count)

    def test_exhaustive_counts_and_caps_against_reference(self):
        descriptors=self.descriptors(256)
        comparisons=0
        for cap in range(2,11):
            # DP independent of closed-form minimum/greedy calculation:
            # enumerate every feasible first group size and take fewest
            # groups, then prefer lexicographically larger earlier groups.
            best=[None]*257
            best[0]=()
            for n in range(1,257):
                choices=[(size,)+best[n-size] for size in range(2,min(cap,n)+1)
                         if best[n-size] is not None]
                if choices:
                    best[n]=min(choices,key=lambda sizes:(len(sizes),tuple(-v for v in sizes)))
            for count in range(257):
                items=descriptors[:count]
                if best[count] is None:
                    with self.assertRaises(ValueError):
                        bt.pack_photo_video_albums(items,max_items=cap)
                else:
                    grouped=bt.pack_photo_video_albums(items,max_items=cap)
                    self.assertEqual(tuple(map(len,grouped)),best[count])
                    flattened=tuple(item for group in grouped for item in group)
                    self.assertEqual(len(flattened),count)
                    self.assertTrue(all(a is b for a,b in zip(flattened,items)))
                    self.assertTrue(all(2<=len(group)<=cap for group in grouped))
                    self.assertIs(type(grouped),tuple)
                    self.assertTrue(all(type(group) is tuple for group in grouped))
                comparisons+=1
        self.assertEqual(comparisons,2313)

    def test_exact_native_and_bounds_validation(self):
        pack=bt.pack_photo_video_albums
        valid=list(self.descriptors(2))
        class CustomList(list): pass
        class CustomTuple(tuple): pass
        class CustomPhoto(bt.AlbumPhoto): pass
        class CustomInt(int): pass
        for wrong in (None, "synthetic-item", CustomList(valid), CustomTuple(valid),
                      [valid[0], "synthetic-id"], [valid[0], bt.AlbumDocument("synthetic-doc")],
                      [valid[0], bt.AlbumAudio("synthetic-audio")],
                      [valid[0], CustomPhoto("synthetic-subclass")]):
            with self.assertRaises(TypeError):
                pack(wrong)
        for cap in (None,True,1.0,CustomInt(2)):
            with self.assertRaises(TypeError):
                pack(valid,max_items=cap)
        for cap in (1,11,-1):
            with self.assertRaises(ValueError):
                pack(valid,max_items=cap)
        for wrong in (self.descriptors(257), self.descriptors(1)):
            with self.assertRaises(ValueError):
                pack(wrong)
        with self.assertRaises(ValueError):
            pack(self.descriptors(3),max_items=2)

    def test_no_descriptor_field_reads_and_detached_shape(self):
        items=list(self.descriptors(11))
        # Replace the old native descriptors' field getters *after* making
        # developer-owned synthetic objects. Shape planning must not read
        # any field, even caption, ID, dimensions or thumbnail.
        with ExitStack() as stack:
            for cls,fields in ((bt.AlbumPhoto,("media","caption")),
                               (bt.AlbumVideo,("media","caption","width","height","duration","thumbnail"))):
                for field in fields:
                    stack.enter_context(patch.object(cls,field,new_callable=PropertyMock,
                                                    side_effect=AssertionError("field read")))
            groups=bt.pack_photo_video_albums(items)
            self.assertEqual(tuple(map(len,groups)),(9,2))
            self.assertTrue(all(a is b for a,b in zip(
                (item for group in groups for item in group),items)))
        expected=tuple(items)
        items.reverse()
        items.clear()
        self.assertEqual(tuple(item for group in groups for item in group),expected)
        # The same descriptor may be used at two positions: preserve both.
        repeated=bt.pack_photo_video_albums([expected[0],expected[0]])
        self.assertIs(repeated[0][0],repeated[0][1])


if __name__ == "__main__":
    unittest.main()
