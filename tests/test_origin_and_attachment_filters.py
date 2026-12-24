"""Deferred offline regression coverage for typed provenance and attachment filters."""
import unittest
from unittest.mock import AsyncMock

import batoon as bt


class OriginAndAttachmentFilterTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)

    def message(self, **raw):
        return bt.Message(7, bt.Chat(-30, "group"), raw.get("text"), raw, self.bot)

    def test_chat_id_reads_only_typed_destination_not_origin_or_raw_mismatch(self):
        for value, expected in ((-30, -30), (0, 0), (True, None), ("-30", None), (None, None)):
            with self.subTest(value=value):
                msg = bt.Message(7, bt.Chat(value), None, {
                    "chat": {"id": -31}, "sender_chat": {"id": -40},
                    "forward_from_chat": {"id": -50},
                }, self.bot)
                self.assertEqual(msg.chat_id, expected)
        callback = bt.CallbackQuery("synthetic", "p:1", {
            "message": {"message_id": 7, "chat": {"id": -30}},
            "from": {"id": 8},
        }, self.bot)
        self.assertEqual(callback.chat_id, -30)
        self.assertFalse(self.bot.mock_calls)

    def test_sender_id_properties_do_not_fall_back_to_other_identities(self):
        for fields, user_id, chat_id in (
            ({"from": {"id": 8}}, 8, None),
            ({"from": {"id": 8}, "sender_chat": None}, 8, None),
            ({"from": {"id": 8}, "sender_chat": {"id": -40}}, None, -40),
            ({"from": {"id": 8}, "sender_chat": {"id": True}}, None, None),
            ({"from": {"id": True}}, None, None),
            ({"from": {"id": 0}}, 0, None),
            ({"forward_from": {"id": 8}, "forward_from_chat": {"id": -50}}, None, None),
            ({}, None, None),
        ):
            with self.subTest(fields=fields):
                msg = self.message(**fields)
                self.assertEqual(msg.sender_id, user_id)
                self.assertEqual(msg.sender_chat_id, chat_id)
        self.assertFalse(self.bot.mock_calls)

    async def test_sender_bot_flag_routes_only_known_current_user_senders(self):
        f = bt.filters
        app = bt.App(self.bot)
        human, bot, fallback = AsyncMock(), AsyncMock(), AsyncMock()
        app.on_message(f.sender_is_bot(False))(human)
        app.on_message(f.sender_is_bot(True))(bot)
        app.on_message(fallback)
        for index, info in enumerate((
            {"from": {"id": 8, "is_bot": False}, "forward_from": {"id": 9, "is_bot": True}},
            {"from": {"id": 8, "is_bot": True}, "forward_from": {"id": 9, "is_bot": False}},
            {"from": {"id": 8}},
            {"from": {"id": 8, "is_bot": 0}},
            {"from": {"id": 8, "is_bot": "false"}},
            {"from": {"id": 8, "is_bot": False}, "sender_chat": {"id": -40}},
            {"from": {"id": 8, "is_bot": True}, "sender_chat": {"id": True}},
            {"forward_from": {"id": 9, "is_bot": False}},
        ), 1):
            await app.dispatch({"update_id": index, "message": {
                "message_id": index, "chat": {"id": -30}, **info,
            }})
        human.assert_awaited_once()
        bot.assert_awaited_once()
        self.assertEqual(human.await_args.args[0].message_id, 1)
        self.assertEqual(bot.await_args.args[0].message_id, 2)
        self.assertEqual([call.args[0].message_id for call in fallback.await_args_list], [3, 4, 5, 6, 7, 8])
        for bad in (None, 0, 1, "false"):
            with self.subTest(bad=bad), self.assertRaisesRegex(TypeError, "must be a boolean"):
                f.sender_is_bot(bad)
        with self.assertRaisesRegex(TypeError, "uncalled filter factory"):
            app.on_message(f.sender_is_bot)
        self.assertFalse(self.bot.mock_calls)

    def test_current_destination_sender_chat_and_forwarded_source_are_separate(self):
        f = bt.filters
        msg = self.message(sender_chat={"id": -40}, **{
            "from": {"id": 8},
            "forward_from_chat": {"id": -50},
            "forward_from_message_id": 17,
        })
        self.assertTrue((f.chat_id(-30) & f.sender_chat_id(-40) & f.has_sender_chat).matches(msg))
        self.assertFalse(f.has_sender.matches(msg))
        self.assertFalse(f.sender_chat_id(-50).matches(msg))
        self.assertFalse(f.sender_chat_id(-30).matches(msg))
        self.assertTrue(f.forwarded_from(chat_id=-50, message_id=17).matches(msg))
        self.assertFalse(f.forwarded_from(chat_id=-40, message_id=17).matches(msg))
        self.assertFalse(f.forwarded_from(chat_id=-50, message_id=18).matches(msg))
        self.assertFalse(f.forwarded_from(user_id=8).matches(msg))

    def test_sender_chat_allowlist_does_not_match_destination_forwarded_or_user_ids(self):
        f = bt.filters
        allowed = f.sender_chat_ids(-40, -41, -40)
        for sender in (-40, -41, -42, True, "-40"):
            with self.subTest(sender=sender):
                msg = self.message(sender_chat={"id": sender}, forward_from_chat={"id": -40})
                self.assertEqual(allowed.matches(msg), type(sender) is int and sender in (-40, -41))
        self.assertFalse(allowed.matches(self.message(forward_from_chat={"id": -40})))
        self.assertFalse(allowed.matches(self.message(**{"from": {"id": -40}})))
        self.assertFalse(f.sender_chat_ids(-30).matches(self.message(sender_chat={"id": -40})))
        self.assertFalse(f.sender_chat_ids().matches(self.message(sender_chat={"id": -40})))
        for bad in (True, "-40", -40.0):
            with self.assertRaises(TypeError):
                f.sender_chat_ids(-41, bad)
        self.assertFalse(self.bot.mock_calls)

    async def test_unthreaded_route_does_not_match_malformed_or_other_chat_messages(self):
        f = bt.filters
        app = bt.App(self.bot)
        main, topic, fallback = AsyncMock(), AsyncMock(), AsyncMock()
        app.on_message(f.chat_id(-30) & f.unthreaded)(main)
        app.on_message(f.chat_id(-30) & f.thread_id(7))(topic)
        app.on_message(fallback)
        for index, (chat_id, fields) in enumerate((
            (-30, {}),
            (-30, {"message_thread_id": None}),
            (-30, {"message_thread_id": 7}),
            (-30, {"message_thread_id": False}),
            (-30, {"message_thread_id": "7"}),
            (-30, {"message_thread_id": 7.0}),
            (-31, {}),
        ), 1):
            await app.dispatch({"update_id": index, "message": {
                "message_id": index, "chat": {"id": chat_id}, **fields,
            }})
        self.assertEqual([call.args[0].message_id for call in main.await_args_list], [1, 2])
        self.assertEqual([call.args[0].message_id for call in topic.await_args_list], [3])
        self.assertEqual([call.args[0].message_id for call in fallback.await_args_list], [4, 5, 6, 7])
        for bad in (None, False, "7", 7.0):
            with self.subTest(bad=bad), self.assertRaisesRegex(TypeError, "must be an integer"):
                f.thread_id(bad)
        self.assertFalse(self.bot.mock_calls)

    def test_chat_threads_matches_exact_pairs_not_cross_product(self):
        f = bt.filters
        allowed = f.chat_threads((-30, 7), (-31, 8), (-30, 7))
        for chat, thread, expected in (
            (-30, 7, True), (-31, 8, True),
            (-30, 8, False), (-31, 7, False),
            (-30, None, False), (-30, True, False),
            (-30, "7", False), (-32, 7, False),
        ):
            with self.subTest(chat=chat, thread=thread):
                msg = bt.Message(7, bt.Chat(chat, "group"), None,
                                 {"message_thread_id": thread}, self.bot)
                self.assertEqual(allowed.matches(msg), expected)
        self.assertFalse(f.chat_threads().matches(self.message(message_thread_id=7)))
        for bad_pair in ((-30,), (-30, 7, 8), [-30, 7], (True, 7), (-30, True), (-30, "7")):
            with self.subTest(bad_pair=bad_pair), self.assertRaises(TypeError):
                f.chat_threads(bad_pair)
        self.assertFalse(self.bot.mock_calls)

    def test_partial_and_malformed_forward_or_sender_data_is_never_guessed(self):
        f = bt.filters
        empty = self.message(sender_chat={"id": True}, **{
            "from": {"id": 8}, "forward_from": {"id": "8"}, "forward_from_chat": {"id": False},
            "forward_from_message_id": True, "forward_date": "19",
        })
        self.assertFalse(f.forwarded.matches(empty))
        self.assertFalse(f.has_sender.matches(empty))
        self.assertFalse(f.has_sender_chat.matches(empty))
        date_only = self.message(forward_date=0, **{"from": {"id": 8}})
        self.assertTrue(f.forwarded.matches(date_only))
        self.assertFalse(f.forwarded_from(user_id=8).matches(date_only))
        self.assertTrue(f.sender_id(8).matches(date_only))
        origin = self.message(forward_from={"id": 8}, forward_from_chat={"id": -9})
        self.assertTrue(f.forwarded_from(user_id=8, chat_id=-9).matches(origin))
        self.assertFalse(f.forwarded_from(user_id=8, chat_id=-10).matches(origin))

    def test_source_registration_requires_explicit_scope_and_integer_ids(self):
        f = bt.filters
        for kwargs, error in (
            ({}, ValueError), ({"message_id": 7}, ValueError),
            ({"user_id": 8, "message_id": 7}, ValueError), ({"chat_id": False}, TypeError),
            ({"user_id": True}, TypeError), ({"chat_id": -5, "message_id": "7"}, TypeError),
        ):
            with self.subTest(kwargs=kwargs), self.assertRaises(error):
                f.forwarded_from(**kwargs)
        with self.assertRaises(TypeError):
            f.sender_chat_id(True)

    def test_attachment_uses_typed_media_instead_of_key_presence(self):
        f = bt.filters
        ids = {"file_id": "synthetic-file", "file_unique_id": "synthetic-unique"}
        geometry = {"width": 20, "height": 10}
        cases = {
            "photo": [{**ids, **geometry}], "video": {**ids, **geometry, "duration": 3},
            "document": ids, "audio": {**ids, "duration": 3}, "voice": {**ids, "duration": 3},
            "animation": {**ids, **geometry, "duration": 3}, "sticker": {**ids, **geometry, "type": "regular"},
        }
        for key, media in cases.items():
            with self.subTest(key=key):
                self.assertTrue(f.has_attachment.matches(self.message(**{key: media})))
                self.assertFalse(f.has_attachment.matches(self.message(**{key: {}})))
        self.assertFalse(f.has_attachment.matches(self.message(photo=[{**ids, "width": False, "height": 7}])))
        non_file = self.message(caption="نمونه", contact={"phone_number": "000", "first_name": "A"},
                                location={"latitude": 1.0, "longitude": 2.0})
        self.assertTrue((f.contact & f.location & f.caption).matches(non_file))
        self.assertFalse(f.has_attachment.matches(non_file))

    async def test_forwarded_attachment_filter_ignores_the_current_sender_chat(self):
        f = bt.filters
        app = bt.App(self.bot)
        inbox, fallback = AsyncMock(), AsyncMock()
        app.on_message(f.forwarded_from(chat_id=-42) & f.has_attachment)(inbox)
        app.on_message(fallback)
        document = {"file_id": "synthetic", "file_unique_id": "synthetic"}
        for index, info in enumerate((
            {"sender_chat": {"id": -42}, "document": document},
            {"forward_from_chat": {"id": -42}, "document": {}},
            {"forward_from_chat": {"id": -42}, "document": document},
        ), 1):
            await app.dispatch({"update_id": index, "message": {
                "message_id": index, "chat": {"id": -30}, **info,
            }})
        inbox.assert_awaited_once()
        self.assertEqual(inbox.await_args.args[0].message_id, 3)
        self.assertEqual(fallback.await_count, 2)
        self.assertEqual(self.bot.mock_calls, [])
