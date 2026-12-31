"""Telegram-only document/audio albums, using synthetic files and MockTransport."""
import asyncio
from collections.abc import Sequence
from email import policy
from email.parser import BytesParser
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import batoon as bt
import httpx

from test_offline_network import block_external_network


def _result(entries, *, chat_id=42, thread_id=None):
    messages = []
    for index, entry in enumerate(entries):
        item = {"message_id": 30 - index, "chat": {"id": chat_id, "type": "private"}}
        if thread_id is not None:
            item["message_thread_id"] = thread_id
        if entry["type"] in ("document", "audio"):
            report = {"file_id": f"synthetic-id-{index}", "file_unique_id": f"synthetic-unique-{index}"}
            if entry["type"] == "audio":
                report["duration"] = 0
            item[entry["type"]] = report
        messages.append(item)
    return messages


class TelegramExtendedAlbumTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(block_external_network())

    async def test_json_homogeneous_document_and_audio_order_caption_and_size(self):
        cases = ((bt.AlbumDocument, "document", "https://example.invalid/sheet.pdf"),
                 (bt.AlbumAudio, "audio", "https://example.invalid/track.mp3"))
        for cls, kind, url in cases:
            for count in (2, 10):
                posts = []

                def transport(request):
                    body = json.loads(request.content)
                    posts.append((request.method, request.url.host, request.url.path.rsplit("/", 1)[1], body))
                    return httpx.Response(200, json={"ok": True, "result": _result(body["media"])})

                entries = [cls("synthetic-ref", caption="نمونه"), cls(url, caption="")]
                entries.extend(cls(f"id-{i}") for i in range(count - 2))
                expected = [{"type": kind, "media": "synthetic-ref", "caption": "نمونه"},
                            {"type": kind, "media": url, "caption": ""}]
                expected.extend({"type": kind, "media": f"id-{i}"} for i in range(count - 2))
                with self.subTest(kind=kind, count=count):
                    async with httpx.AsyncClient(transport=httpx.MockTransport(transport), trust_env=False) as http:
                        bot = bt.Bot("synthetic-token", http_client=http, platform="telegram")
                        sent = await bot.send_media_group(42, entries, reply_to_message_id=14)
                    self.assertEqual(posts, [("POST", "api.telegram.org", "sendMediaGroup", {
                        "chat_id": 42, "media": expected, "reply_parameters": {"message_id": 14},
                    })])
                    self.assertEqual([m.message_id for m in sent], list(range(30, 30-count, -1)))
                    self.assertTrue(all(m._bot is bot and kind in m.media_types for m in sent))
                    self.assertNotIn("synthetic-ref", repr(entries[0]))
                    self.assertNotIn("نمونه", repr(entries[0]))

    async def test_multipart_local_files_exact_parts_and_saved_topic_wrappers(self):
        for cls, kind, suffix in ((bt.AlbumDocument, "document", ".pdf"), (bt.AlbumAudio, "audio", ".mp3")):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as root:
                folder = Path(root)
                (folder / "one").mkdir()
                (folder / "two").mkdir()
                one = folder / "one" / f"same{suffix}"
                two = folder / "two" / f"same{suffix}"
                one.write_bytes(b"sample bytes only one")
                two.write_bytes(b"sample bytes only two")
                posts = []

                def transport(request):
                    ct = request.headers["Content-Type"]
                    self.assertTrue(ct.startswith("multipart/form-data;"))
                    parsed = BytesParser(policy=policy.default).parsebytes(
                        f"Content-Type: {ct}\r\n\r\n".encode() + request.content
                    )
                    parts = {p.get_param("name", header="content-disposition"): p for p in parsed.iter_parts()}
                    body = {name: json.loads(part.get_payload(decode=True))
                            for name, part in parts.items() if name not in {"media_0", "media_2"}}
                    self.assertEqual(body["media"], [
                        {"type": kind, "media": "attach://media_0", "caption": "اول"},
                        {"type": kind, "media": "from-id"},
                        {"type": kind, "media": "attach://media_2", "caption": "دوم"},
                    ])
                    self.assertEqual(body["chat_id"], 42)
                    for name, path in (("media_0", one), ("media_2", two)):
                        self.assertEqual(parts[name].get_filename(), path.name)
                        self.assertEqual(parts[name].get_payload(decode=True), path.read_bytes())
                    posts.append(body)
                    return httpx.Response(200, json={
                        "ok": True, "result": _result(body["media"], thread_id=body["message_thread_id"]),
                    })

                items = [cls(one, "اول"), cls("from-id"), cls(two, "دوم")]
                async with httpx.AsyncClient(transport=httpx.MockTransport(transport), trust_env=False) as http:
                    bot = bt.Bot("synthetic-token", http_client=http, platform="telegram")
                    message = bt.Message.from_dict(bot, {"message_id": 12, "chat": {"id": 42, "type": "private"},
                                                        "is_topic_message": True, "message_thread_id": 7})
                    handle = bt.MessageHandle.from_dict(bot, bt.MessageHandle.from_message(message).to_dict())
                    for method in (message.answer_media_group, message.reply_media_group, handle.reply_media_group):
                        sent = await method(items)
                        self.assertEqual([m.message_thread_id for m in sent], [7, 7, 7])
                        self.assertEqual([m.message_id for m in sent], [30, 29, 28])
                        self.assertEqual(posts[-1]["message_thread_id"], 7)
                        if method.__name__.startswith("reply"):
                            self.assertEqual(posts[-1]["reply_parameters"], {"message_id": 12})
                        else:
                            self.assertNotIn("reply_parameters", posts[-1])
                self.assertEqual(len(posts), 3)
                self.assertEqual(one.read_bytes(), b"sample bytes only one")
                self.assertEqual(two.read_bytes(), b"sample bytes only two")

    async def test_local_preflight_rejects_bale_mixing_wrong_size_before_prepare_or_io(self):
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda req: self.fail("unexpected IO")),
                                     trust_env=False) as http:
            bale = bt.Bot("synthetic-token", http_client=http)
            telegram = bt.Bot("synthetic-token", http_client=http, platform="telegram")
            missing = Path("never-inspected-private-path.pdf")
            doc, audio = bt.AlbumDocument(missing), bt.AlbumAudio(missing)
            photo, video = bt.AlbumPhoto(missing), bt.AlbumVideo(missing)
            with patch("batoon.client._prepare_album", side_effect=AssertionError("unexpected prepare")):
                for values in ([doc], [audio, audio], [photo, doc], [audio, video], [doc, audio]):
                    with self.subTest(platform="bale", types=[type(v).__name__ for v in values]):
                        with self.assertRaisesRegex(ValueError, "only on Telegram"):
                            await bale.send_media_group(42, values)
                for values in ([doc, audio], [doc, photo], [video, audio], [doc, object()]):
                    with self.subTest(platform="telegram", types=[type(v).__name__ for v in values]):
                        with self.assertRaisesRegex(ValueError, "only documents or only audio"):
                            await telegram.send_media_group(42, values)
                for values in ([], [doc], [audio] * 11, [doc] * 11):
                    with self.assertRaisesRegex(ValueError, "2 to 10"):
                        await telegram.send_media_group(42, values)
                # Saved reply wrapper shares the same platform/type preflight.
                with self.assertRaisesRegex(ValueError, "only on Telegram"):
                    await bt.MessageHandle(bale, chat_id=42, message_id=8).reply_media_group([doc, doc])
                with self.assertRaisesRegex(ValueError, "only documents or only audio"):
                    await bt.MessageHandle(telegram, chat_id=42, message_id=8).reply_media_group([doc, audio])
                message = bt.Message.from_dict(bale, {"message_id": 8, "chat": {"id": 42, "type": "private"}})
                for method in (message.answer_media_group, message.reply_media_group):
                    with self.assertRaisesRegex(ValueError, "only on Telegram"):
                        await method([doc, doc])

    async def test_album_snapshot_sequence_bounds_and_strict_media_preflight(self):
        class LyingSequence(Sequence):
            def __init__(self):
                self.read = 0

            def __len__(self):
                return 2

            def __getitem__(self, index):
                self.read += 1
                if self.read > 11:
                    raise AssertionError("snapshot beyond one extra")
                return bt.AlbumDocument("synthetic")

        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda req: self.fail("unexpected IO")),
                                     trust_env=False) as http:
            bot = bt.Bot("synthetic-token", http_client=http, platform="telegram")
            seq = LyingSequence()
            with patch("batoon.client._prepare_album", side_effect=AssertionError("unexpected prepare")):
                with self.assertRaisesRegex(ValueError, "does not match"):
                    await bot.send_media_group(42, seq)
            self.assertEqual(seq.read, 11)
            for cls in (bt.AlbumDocument, bt.AlbumAudio):
                for bad in (cls(""), cls("attach://private-marker"), cls(42), cls("bad\ud800"),
                            cls("known", caption="a" * 1025), cls("known", caption=True),
                            cls("known", caption="\ud800")):
                    with self.subTest(cls=cls.__name__, bad=repr(bad)), \
                         patch("batoon.album._open_upload_stream", side_effect=AssertionError("unexpected file open")):
                        with self.assertRaises((TypeError, ValueError)) as caught:
                            await bot.send_media_group(42, [cls(Path("never-open")), bad])
                        self.assertNotIn("private-marker", str(caught.exception))

    async def test_receipt_rejections_and_redirect_do_not_replay(self):
        cases = (
            (200, {"ok": True, "result": []}, bt.ResponseError),
            (200, {"ok": True, "result": [{"message_id": 1, "chat": {"id": 42}}]}, bt.ResponseError),
            (200, {"ok": True, "result": [{"message_id": 1, "chat": {"id": 42}},
                                         {"message_id": 1, "chat": {"id": 42}}]}, bt.ResponseError),
            (200, {"ok": True, "result": [{"message_id": 1, "chat": {"id": 42}},
                                         {"message_id": 2, "chat": {"id": 43}}]}, bt.ResponseError),
            (200, {"ok": True, "result": [{"message_id": 1, "chat": {"id": 42}, "message_thread_id": 7},
                                         {"message_id": 2, "chat": {"id": 42}, "message_thread_id": 8}]}, bt.ResponseError),
            (200, {"ok": True, "result": [{"message_id": 1, "chat": {"id": 42}},
                                         {"message_id": 2, "chat": {"id": 42}, "business_connection_id": "synthetic"}]},
             bt.ResponseError),
            (429, {"ok": False, "description": "private-marker", "parameters": {"retry_after": 7}}, bt.APIError),
            (307, {"ok": True, "result": []}, bt.ResponseError),
        )
        for cls in (bt.AlbumDocument, bt.AlbumAudio):
            for status, payload, kind in cases:
                posts = []

                def transport(request):
                    posts.append(request.url.path.rsplit("/", 1)[1])
                    return httpx.Response(status, json=payload, headers={"Location": "https://example.invalid/replay"})

                with self.subTest(cls=cls.__name__, status=status, payload=payload):
                    async with httpx.AsyncClient(transport=httpx.MockTransport(transport), trust_env=False,
                                                 follow_redirects=True) as http:
                        bot = bt.Bot("synthetic-token", http_client=http, platform="telegram")
                        with self.assertRaises(kind) as caught:
                            await bot.send_media_group(42, [cls("first"), cls("second")], message_thread_id=7)
                        self.assertTrue(http.follow_redirects)
                    self.assertEqual(posts, ["sendMediaGroup"])
                    self.assertNotIn("private-marker", str(caught.exception))

    async def test_local_streams_close_on_failure_and_cancellation(self):
        from batoon.album import _open_upload_stream

        for cls in (bt.AlbumDocument, bt.AlbumAudio):
            for cancel in (False, True):
                opened = []
                entered = asyncio.Event()
                requests = []

                def track(path):
                    stream = _open_upload_stream(path)
                    opened.append(stream)
                    return stream

                async def transport(request):
                    requests.append(request.url.path.rsplit("/", 1)[1])
                    if cancel:
                        entered.set()
                        await asyncio.Event().wait()
                    return httpx.Response(400, json={"ok": False})

                with self.subTest(cls=cls.__name__, cancel=cancel), tempfile.TemporaryDirectory() as root:
                    one, two = Path(root) / "one.bin", Path(root) / "two.bin"
                    one.write_bytes(b"one synthetic")
                    two.write_bytes(b"two synthetic")
                    async with httpx.AsyncClient(transport=httpx.MockTransport(transport), trust_env=False) as http:
                        bot = bt.Bot("synthetic-token", http_client=http, platform="telegram")
                        with patch("batoon.album._open_upload_stream", side_effect=track):
                            if cancel:
                                task = asyncio.create_task(bot.send_media_group(42, [cls(one), cls(two)]))
                                await asyncio.wait_for(entered.wait(), timeout=3)
                                task.cancel()
                                with self.assertRaises(asyncio.CancelledError):
                                    await task
                            else:
                                with self.assertRaises(bt.APIError):
                                    await bot.send_media_group(42, [cls(one), cls(two)])
                    self.assertEqual(requests, ["sendMediaGroup"])
                    self.assertEqual(len(opened), 2)
                    self.assertTrue(all(stream.closed for stream in opened))
                    self.assertEqual(one.read_bytes(), b"one synthetic")
                    self.assertEqual(two.read_bytes(), b"two synthetic")

    async def test_photo_video_bale_only_existing_wire_and_raw_seam_unchanged(self):
        posts = []

        def transport(request):
            body = json.loads(request.content)
            posts.append((request.url.host, body))
            return httpx.Response(200, json={"ok": True, "result": _result(body["media"])})

        async with httpx.AsyncClient(transport=httpx.MockTransport(transport), trust_env=False) as http:
            bale = bt.Bot("synthetic-token", http_client=http)
            telegram = bt.Bot("synthetic-token", http_client=http, platform="telegram")
            items = [bt.AlbumPhoto("photo", "sample"), bt.AlbumVideo("video", width=7, height=0, duration=0)]
            await bale.send_media_group(42, items[:1])
            await bale.send_media_group(42, items * 6)
            await telegram.send_media_group(42, items)
            await telegram.call("sendMediaGroup", chat_id=42, media=[{"type": "document", "media": "raw"}])
        self.assertEqual([len(body["media"]) for _, body in posts], [1, 12, 2, 1])
        self.assertEqual(posts[2][1]["media"], [
            {"type": "photo", "media": "photo", "caption": "sample"},
            {"type": "video", "media": "video", "width": 7, "height": 0, "duration": 0},
        ])
        self.assertEqual(posts[-1][1], {"chat_id": 42, "media": [{"type": "document", "media": "raw"}]})
