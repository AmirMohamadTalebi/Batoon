"""Telegram read-only profile picture metadata through offline native transport."""
import dataclasses
import json
import unittest

import httpx

import batoon as bt
from test_offline_network import block_external_network


PHOTO = {"file_id": "private-download-id", "file_unique_id": "private-unique-id", "width": 160, "height": 160}
LARGE = {**PHOTO, "file_id": "private-large-id", "width": 640, "height": 640, "file_size": 5000}


class TelegramUserProfilePhotosTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(block_external_network())
        self.calls = []
        self.result = {"total_count": 0, "photos": []}
        self.status = 200
        self.http = httpx.AsyncClient(transport=httpx.MockTransport(self.serve), trust_env=False, follow_redirects=True)
        self.addAsyncCleanup(self.http.aclose)
        self.telegram = bt.Bot("PRIVATE-TEST-TG", http_client=self.http, platform="telegram")
        self.bale = bt.Bot("PRIVATE-TEST-BALE", http_client=self.http)

    def serve(self, request):
        self.calls.append((request.url.host, request.url.path.rsplit("/", 1)[-1], json.loads(request.content)))
        if self.status != 200:
            return httpx.Response(self.status, json={"ok": False, "description": "private-response-marker",
                                                   "parameters": {"retry_after": 4}},
                                  headers={"Location": "https://redirect.invalid"})
        return httpx.Response(200, json={"ok": True, "result": self.result})

    async def test_preserve_grouped_sizes_reported_total_and_partial_page(self):
        self.result = {"total_count": 20, "photos": [[LARGE, PHOTO], [PHOTO]], "unknown": "private-response-marker"}
        page = await self.telegram.get_user_profile_photos(42, offset=5, limit=3)
        self.assertIs(type(page), bt.UserProfilePhotos)
        self.assertEqual(page.total_count, 20)
        self.assertEqual([[p.width for p in group] for group in page.photos], [[640, 160], [160]])
        self.assertEqual([p.file_size for p in page.photos[0]], [5000, None])
        self.assertEqual(page.photos[0][0].file_id, "private-large-id")
        self.assertNotIn("private-", repr(page))
        self.assertNotIn("private-", repr(page.photos))
        with self.assertRaises(dataclasses.FrozenInstanceError):
            page.total_count = 3
        self.assertEqual(self.calls, [("api.telegram.org", "getUserProfilePhotos", {"user_id": 42, "offset": 5, "limit": 3})])
        self.result = {"total_count": 21, "photos": []}
        self.assertEqual(await self.telegram.get_user_profile_photos(42), bt.UserProfilePhotos(21, ()))
        self.assertEqual(self.calls[-1][2], {"user_id": 42})

    async def test_empty_groups_are_kept_in_wire_order_and_count_toward_page_limit(self):
        self.result = {"total_count": 5, "photos": [[], [PHOTO, LARGE], [], [LARGE], []]}
        page = await self.telegram.get_user_profile_photos(42, limit=5)
        self.assertEqual(page.total_count, 5)
        self.assertEqual(tuple(tuple(item.width for item in group) for group in page.photos),
                         ((), (160, 640), (), (640,), ()))
        self.assertIs(type(page.photos[0]), tuple)
        self.assertEqual(len(self.calls), 1)
        with self.assertRaises(bt.ResponseError):
            await self.telegram.get_user_profile_photos(42, limit=4)
        self.assertEqual(len(self.calls), 2)
        self.result = {"total_count": 1, "photos": [[]]}
        self.assertEqual(await self.telegram.get_user_profile_photos(42), bt.UserProfilePhotos(1, ((),)))

    async def test_local_input_and_bale_rejections_before_any_request(self):
        for bad in (True, 0, -1, "42", 2**52):
            with self.assertRaises((TypeError, ValueError)):
                await self.telegram.get_user_profile_photos(bad)
        for kwargs in ({"offset": True}, {"offset": -1}, {"offset": 2**63},
                       {"limit": True}, {"limit": 0}, {"limit": 101}, {"limit": "5"}):
            with self.assertRaises((TypeError, ValueError)):
                await self.telegram.get_user_profile_photos(42, **kwargs)
        with self.assertRaisesRegex(ValueError, "only for Telegram"):
            await self.bale.get_user_profile_photos(42)
        self.assertEqual(self.calls, [])

    async def test_malformed_page_rejects_whole_response_before_returning_any_id(self):
        pages = [None, {}, {"total_count": True, "photos": []},
                 {"total_count": 1, "photos": [[PHOTO], [PHOTO]]},
                 {"total_count": 101, "photos": [[PHOTO]] * 101},
                 {"total_count": 1, "photos": [None]}, {"total_count": 1, "photos": [[PHOTO] * 5]}]
        for field, bad in (("file_id", True), ("file_id", "https://example.invalid/private-response-marker"),
                           ("file_id", "attach://private"), ("file_unique_id", ""), ("width", 0),
                           ("height", True), ("height", 1.0), ("file_size", -1), ("file_size", False),
                           ("file_size", None)):
            pages.append({"total_count": 2, "photos": [[PHOTO], [{**PHOTO, field: bad}]]})
        for result in pages:
            self.result = result
            before = len(self.calls)
            with self.assertRaises(bt.ResponseError) as error:
                await self.telegram.get_user_profile_photos(42)
            self.assertNotIn("private-response-marker", str(error.exception))
            self.assertIsNone(error.exception.__context__)
            self.assertEqual(len(self.calls), before + 1)

    async def test_one_request_no_redirect_no_fallback_on_api_error(self):
        for status,error_type in ((307, bt.ResponseError), (429, bt.APIError), (503, bt.APIError)):
            self.status = status
            before = len(self.calls)
            with self.assertRaises(error_type) as error:
                await self.telegram.get_user_profile_photos(42)
            self.assertEqual(len(self.calls), before + 1)
            self.assertNotIn("private-response-marker", str(error.exception))
            if isinstance(error.exception, bt.APIError):
                self.assertEqual(error.exception.retry_after, 4)
