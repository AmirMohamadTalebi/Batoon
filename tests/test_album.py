"""Offline sendMediaGroup wire-format and file ownership tests."""
import asyncio
from email import policy
from email.parser import BytesParser
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import httpx

import batoon as bt


def ok(count):
    return httpx.Response(200, json={"ok": True, "result": [
        {"message_id": 90 - i, "chat": {"id": 42, "type": "private"}} for i in range(count)
    ]})


class AlbumTests(unittest.IsolatedAsyncioTestCase):
    async def test_file_id_url_mixed_json_binding_and_result_order(self):
        photo = bt.AlbumPhoto("photo-id", caption="پوستر")
        video = bt.AlbumVideo("https://example.invalid/v.mp4", width=320, height=240, duration=0)
        def transport(request):
            self.assertEqual(request.url.path.rsplit("/", 1)[-1], "sendMediaGroup")
            self.assertEqual(request.headers["content-type"], "application/json")
            self.assertEqual(json.loads(request.content), {
                "chat_id": "@sample", "reply_to_message_id": 16,
                "media": [{"type": "photo", "media": "photo-id", "caption": "پوستر"},
                          {"type": "video", "media": video.media, "width": 320, "height": 240, "duration": 0}],
            })
            return ok(2)
        async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as http:
            bot = bt.Bot("TEST", http_client=http)
            messages = await bot.send_media_group("@sample", [photo, video], reply_to_message_id=16)
        self.assertTrue(all(isinstance(m, bt.Message) and m._bot is bot for m in messages))
        self.assertEqual([m.message_id for m in messages], [90, 89])

    async def test_no_undocumented_minimum_two_or_maximum_ten(self):
        def transport(request):
            body = json.loads(request.content)
            self.assertNotIn("reply_to_message_id", body)
            return ok(len(body["media"]))
        async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as http:
            bot = bt.Bot("TEST", http_client=http)
            for n in (1, 11):
                self.assertEqual(len(await bot.send_media_group(42, [bt.AlbumPhoto("id")] * n)), n)

    async def test_multipart_with_repeated_filenames_and_video_thumbnail(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "a").mkdir()
            (root / "b").mkdir()
            one, two, thumb = root / "a" / "item", root / "b" / "item", root / "thumb.jpg"
            for path, data in ((one, b"photo"), (two, b"video"), (thumb, b"synthetic-thumb")):
                path.write_bytes(data)
            def transport(request):
                header = request.headers["Content-Type"]
                self.assertTrue(header.startswith("multipart/form-data;"))
                parsed = BytesParser(policy=policy.default).parsebytes(
                    b"Content-Type: " + header.encode() + b"\r\n\r\n" + request.content)
                parts = {p.get_param("name", header="content-disposition"): p for p in parsed.iter_parts()}
                self.assertEqual(json.loads(parts["media"].get_payload(decode=True)), [
                    {"type": "photo", "media": "attach://media_0", "caption": "عکس"},
                    {"type": "video", "media": "attach://media_1", "thumbnail": "attach://thumb_1"},
                    {"type": "photo", "media": "from-id"},
                ])
                self.assertEqual(parts["reply_to_message_id"].get_payload(), "4")
                self.assertEqual(parts["chat_id"].get_payload(), "42")
                for name, path in (("media_0", one), ("media_1", two), ("thumb_1", thumb)):
                    self.assertEqual(parts[name].get_filename(), path.name)
                    self.assertEqual(parts[name].get_payload(decode=True), path.read_bytes())
                return ok(3)
            async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as http:
                result = await bt.Bot("TEST", http_client=http).send_media_group(42, [
                    bt.AlbumPhoto(one, "عکس"), bt.AlbumVideo(two, thumbnail=thumb), bt.AlbumPhoto("from-id")
                ], reply_to_message_id=4)
            self.assertEqual(len(result), 3)

    async def test_invalid_items_rejected_before_http(self):
        async with httpx.AsyncClient(transport=httpx.MockTransport(
            lambda req: self.fail("Unexpected network request")
        )) as http:
            bot = bt.Bot("TEST", http_client=http)
            for items, exc in (([], ValueError), ("id", TypeError), ([{"type": "document"}], TypeError),
                               ([bt.AlbumPhoto("")], ValueError), ([bt.AlbumVideo("attach://missing")], ValueError),
                               ([bt.AlbumPhoto("id", caption="a" * 1025)], ValueError),
                               ([bt.AlbumVideo("id", thumbnail=Path("thumb.jpg"))], ValueError)):
                with self.subTest(items=items), self.assertRaises(exc):
                    await bot.send_media_group(42, items)

    async def test_files_closed_after_success_error_cancel_or_missing_second_path(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "photo.jpg"
            path.write_bytes(b"synthetic")
            real_open = Path.open
            for mode, error in (("success", None), ("failure", bt.APIError),
                                ("cancel", asyncio.CancelledError), ("missing", FileNotFoundError)):
                opened = []
                entered = asyncio.Event()
                def tracked(p, *args, **kwargs):
                    file = real_open(p, "rb")
                    opened.append(file)
                    return file
                async def transport(request):
                    if mode == "missing":
                        self.fail("Unexpected network request")
                    if mode == "cancel":
                        entered.set()
                        await asyncio.Event().wait()
                    if mode == "failure":
                        return httpx.Response(400, json={"ok": False})
                    return ok(1)
                async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as http:
                    with self.subTest(mode=mode), patch("batoon.album._open_upload_stream", tracked):
                        items = [bt.AlbumPhoto(path)]
                        if mode == "missing":
                            items.append(bt.AlbumVideo(path.with_name("absent")))
                        task = asyncio.create_task(bt.Bot("TEST", http_client=http).send_media_group(42, items))
                        if mode == "cancel":
                            try:
                                await asyncio.wait_for(entered.wait(), timeout=2)
                            finally:
                                task.cancel()
                        if error is None:
                            await task
                        else:
                            with self.assertRaises(error):
                                await task
                    if mode == "missing":
                        self.assertEqual(opened, [])
                    else:
                        self.assertTrue(opened and all(f.closed for f in opened))

    async def test_malformed_results_report_protocol_error(self):
        for result in (None, [], [{"message_id": 1}], [{"chat": {"id": 42}}]):
            with self.subTest(result=result):
                async with httpx.AsyncClient(transport=httpx.MockTransport(
                    lambda req: httpx.Response(200, json={"ok": True, "result": result})
                )) as http:
                    with self.assertRaises(bt.ResponseError):
                        await bt.Bot("TEST", http_client=http).send_media_group(42, [bt.AlbumPhoto("p")])
