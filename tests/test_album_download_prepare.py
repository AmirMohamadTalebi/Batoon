import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import httpx
import batoon as bt


def collect(buffer, bot, mid, file_id, *, chat=-42, group='album'):
    message = bt.Message.from_dict(bot, {'message_id': mid, 'chat': {'id': chat},
        'media_group_id': group, 'photo': [{'file_id': file_id, 'file_unique_id': 'synthetic',
                                           'width': 10, 'height': 10}]})
    return buffer.collect(message, attachment=message.best_photo)


class AlbumDownloadPrepareTests(unittest.IsolatedAsyncioTestCase):
    async def test_peek_prepare_order_detachment_and_explicit_save(self):
        calls = []
        def respond(request):
            if request.method == 'POST' and request.url.path.endswith('/getFile'):
                file_id = json.loads(request.content)['file_id']
                calls.append(('info', file_id))
                return httpx.Response(200, json={'ok': True, 'result': {'file_path': 'media/' + file_id}})
            if request.method == 'GET':
                file_id = request.url.path.rsplit('/', 1)[-1]
                calls.append(('get', file_id))
                return httpx.Response(200, content=file_id.encode('ascii'))
            raise AssertionError('unexpected synthetic request')
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            async with httpx.AsyncClient(transport=httpx.MockTransport(respond), trust_env=False) as http:
                bot = bt.Bot('SYNTHETIC_ALBUM_PREPARE', http_client=http)
                buffer = bt.MediaGroupBuffer()
                self.assertEqual(buffer.peek(chat_id=-42, media_group_id='album'), ())
                collect(buffer, bot, 9, 'same')
                collect(buffer, bot, 1, 'same')
                collect(buffer, bot, 5, 'other', chat=-43)
                first, second = root / 'first', root / 'second'
                observed = buffer.peek(chat_id=-42, media_group_id='album')
                self.assertEqual([item.message_id for item in observed], [9, 1])
                self.assertIsNot(buffer.peek(chat_id=-42, media_group_id='album'), observed)
                targets = {1: (second, 4), 9: (first, 4)}
                with patch.object(Path, 'stat', side_effect=AssertionError('no target stat during prepare')):
                    batch = buffer.prepare_download_batch(bot, chat_id=-42, media_group_id='album',
                                                          targets=targets, max_total_size=8)
                self.assertEqual(batch.phase, 'idle')
                self.assertEqual(calls, [])
                self.assertFalse(first.exists())
                self.assertEqual(buffer.peek(chat_id=-42, media_group_id='album'), observed)
                targets.clear()
                self.assertEqual(buffer.take(chat_id=-42, media_group_id='album'), observed)
                collect(buffer, bot, 9, 'new')
                buffer.clear(chat_id=-42, media_group_id='album')
                receipts = await batch.save()
                self.assertEqual([item.path for item in receipts], [first.absolute(), second.absolute()])
                self.assertEqual(calls, [('info', 'same'), ('get', 'same')] * 2)
                self.assertEqual([first.read_bytes(), second.read_bytes()], [b'same', b'same'])
                self.assertEqual([item.message_id for item in buffer.peek(chat_id=-43, media_group_id='album')], [5])

    async def test_missing_extra_invalid_keys_and_native_preflight_keep_group(self):
        class Collision:
            armed = False
            def __hash__(self):
                return hash(9)
            def __eq__(self, other):
                if self.armed:
                    raise AssertionError('custom equality hook')
                return False
        calls = []
        def deny(request):
            calls.append(request)
            raise AssertionError('unexpected request')
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            async with httpx.AsyncClient(transport=httpx.MockTransport(deny), trust_env=False) as http:
                bot = bt.Bot('SYNTHETIC_ALBUM_PREPARE', http_client=http)
                buffer = bt.MediaGroupBuffer()
                first, second = root / 'first', root / 'second'
                with self.assertRaises(ValueError):
                    buffer.prepare_download_batch(bot, chat_id=-42, media_group_id='album', targets={}, max_total_size=0)
                collect(buffer, bot, 9, 'a')
                collect(buffer, bot, 1, 'b')
                existing = buffer.peek(chat_id=-42, media_group_id='album')
                key = Collision()
                colliding = {key: (second, 1), 9: (first, 1)}
                del colliding[key]
                colliding[key] = (second, 1)
                key.armed = True
                for targets, total in (({9: (first, 1)}, 2), ({9: (first, 1), 2: (second, 1)}, 2),
                                       ({9: (first, 1), True: (second, 1)}, 2),
                                       ({9: (first, 1), 2**63: (second, 1)}, 2),
                                       (colliding, 2), ([(9, (first, 1)), (1, (second, 1))], 2),
                                       ({9: [first, 1], 1: (second, 1)}, 2),
                                       ({9: (first, 1), 1: (first, 1)}, 2),
                                       ({9: (first, 1), 1: (second, 1)}, 1),
                                       ({9: (first, True), 1: (second, 1)}, 2)):
                    with self.assertRaises((TypeError, ValueError)):
                        buffer.prepare_download_batch(bot, chat_id=-42, media_group_id='album',
                                                      targets=targets, max_total_size=total)
                    self.assertEqual(buffer.peek(chat_id=-42, media_group_id='album'), existing)
                with self.assertRaises(TypeError):
                    buffer.peek(chat_id=True, media_group_id='album')
                self.assertEqual(calls, [])
                self.assertFalse(first.exists())
                self.assertEqual(buffer.take(chat_id=-42, media_group_id='album'), existing)

    async def test_group_over_native_batch_limit_rejected_without_removing_items(self):
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda req: self.fail('unexpected request'))) as http:
            bot = bt.Bot('SYNTHETIC_ALBUM_PREPARE', http_client=http)
            buffer = bt.MediaGroupBuffer(max_items_per_group=33)
            for i in range(33):
                collect(buffer, bot, i, str(i))
            with self.assertRaises(ValueError):
                buffer.prepare_download_batch(bot, chat_id=-42, media_group_id='album', targets={}, max_total_size=0)
            self.assertEqual(len(buffer.peek(chat_id=-42, media_group_id='album')), 33)

    async def test_selected_plan_preserves_order_and_retention(self):
        calls = []
        def respond(request):
            if request.method == 'POST':
                file_id = json.loads(request.content)['file_id']
                calls.append(('info', file_id))
                return httpx.Response(200, json={'ok': True, 'result': {'file_path': 'media/' + file_id}})
            file_id = request.url.path.rsplit('/', 1)[-1]
            calls.append(('get', file_id))
            return httpx.Response(200, content=file_id.encode('ascii'))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            async with httpx.AsyncClient(transport=httpx.MockTransport(respond), trust_env=False) as http:
                bot = bt.Bot('SYNTHETIC_SELECTED', http_client=http)
                buffer = bt.MediaGroupBuffer()
                for mid, file_id in ((9, 'a'), (1, 'b'), (5, 'c')):
                    collect(buffer, bot, mid, file_id)
                first, third = root / 'first', root / 'third'
                targets = {5: (third, 1), 9: (first, 1)}
                existing = buffer.peek(chat_id=-42, media_group_id='album')
                with patch.object(Path, 'stat', side_effect=AssertionError('no target stat')):
                    batch = buffer.prepare_selected_download_batch(bot, chat_id=-42, media_group_id='album',
                                                                   targets=targets, max_total_size=2)
                self.assertEqual(buffer.peek(chat_id=-42, media_group_id='album'), existing)
                self.assertEqual(calls, [])
                targets.clear()
                buffer.take_items(9, chat_id=-42, media_group_id='album')
                collect(buffer, bot, 9, 'new')
                result = await batch.save()
                self.assertEqual([item.path for item in result], [first.absolute(), third.absolute()])
                self.assertEqual(calls, [('info', 'a'), ('get', 'a'), ('info', 'c'), ('get', 'c')])
                self.assertEqual([i.message_id for i in buffer.peek(chat_id=-42, media_group_id='album')], [1, 5, 9])

    async def test_selected_plan_rejects_bad_keys_and_keeps_large_group(self):
        def deny(request):
            raise AssertionError('unexpected network')
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            async with httpx.AsyncClient(transport=httpx.MockTransport(deny), trust_env=False) as http:
                bot = bt.Bot('SYNTHETIC_SELECTED', http_client=http)
                buffer = bt.MediaGroupBuffer(max_items_per_group=40)
                for mid in range(1, 34):
                    collect(buffer, bot, mid, 'a')
                existing = buffer.peek(chat_id=-42, media_group_id='album')
                good = {3: (root / 'one', 1)}
                batch = buffer.prepare_selected_download_batch(bot, chat_id=-42, media_group_id='album', targets=good, max_total_size=1)
                self.assertEqual(batch.phase, 'idle')
                for targets in ({}, {40: (root / 'one', 1)}, {True: (root / 'one', 1)},
                                {2**63: (root / 'one', 1)}, [(3, (root / 'one', 1))],
                                {3: [root / 'one', 1]}, {3: (root / 'one', 1), 4: (root / 'one', 1)},
                                {i: (root / str(i), 1) for i in range(1, 34)}):
                    with self.assertRaises((TypeError, ValueError)):
                        buffer.prepare_selected_download_batch(bot, chat_id=-42, media_group_id='album', targets=targets, max_total_size=33)
                self.assertEqual(buffer.peek(chat_id=-42, media_group_id='album'), existing)
                self.assertFalse((root / 'one').exists())
