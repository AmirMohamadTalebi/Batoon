"""Deferred checks for outbound album representations; no file or network I/O."""
from dataclasses import asdict, replace
from pathlib import Path
import unittest

import batoon as bt


class AlbumReprPrivacyTests(unittest.TestCase):
    def test_outbound_album_repr_hides_private_media_references_and_captions(self):
        path = Path("synthetic-private-root/private-photo.png")
        thumb = Path("synthetic-private-root/private-thumbnail.jpg")
        photo = bt.AlbumPhoto(path, "private-caption")
        url = bt.AlbumPhoto("https://example.invalid/private-resource?token=private-token")
        video = bt.AlbumVideo("private-reusable-video-id", "private-video-caption", 640, 480, 12, thumb)
        for item in (photo, url, video, [photo, url, video]):
            with self.subTest(kind=type(item).__name__):
                rendered = repr(item)
                self.assertNotIn("private-", rendered)
                self.assertNotIn("example.invalid", rendered)
        self.assertIn("AlbumPhoto", repr(photo))
        self.assertIn("AlbumVideo", repr(video))
        self.assertIn("width=640", repr(video))
        self.assertIn("height=480", repr(video))
        self.assertIn("duration=12", repr(video))
        self.assertEqual(photo.media, path)
        self.assertEqual(photo.caption, "private-caption")
        self.assertEqual(asdict(photo), {"media": path, "caption": "private-caption"})
        self.assertEqual(asdict(video), {
            "media": "private-reusable-video-id", "caption": "private-video-caption",
            "width": 640, "height": 480, "duration": 12, "thumbnail": thumb,
        })
        self.assertEqual(photo, bt.AlbumPhoto(path, "private-caption"))
        self.assertEqual(video, bt.AlbumVideo("private-reusable-video-id", "private-video-caption", 640, 480, 12, thumb))
        self.assertNotEqual(photo, replace(photo, caption="different-private-caption"))
        self.assertNotIn("private-", repr(replace(video, thumbnail=Path("private-other.jpg"))))
        self.assertEqual(asdict(bt.AlbumPhoto("private-id")), {"media": "private-id", "caption": None})
        self.assertEqual(asdict(bt.AlbumVideo("private-id")), {
            "media": "private-id", "caption": None, "width": None, "height": None, "duration": None, "thumbnail": None,
        })
