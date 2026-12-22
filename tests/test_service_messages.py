"""Synthetic service messages and offline welcome/farewell transport checks."""
import copy
import json
import unittest

import httpx

import batoon as bt


def service_message(**fields):
    return {
        "message_id": 7,
        "chat": {"id": -123, "type": "group"},
        "from": {"id": 2, "first_name": "عامل", "is_bot": False},
        **fields,
    }


class ServiceMessageTests(unittest.IsolatedAsyncioTestCase):
    def test_valid_members_keep_array_order_bot_flags_and_original_payload(self):
        participants = [
            {"id": 9, "first_name": "نیلوفر", "is_bot": False, "future_field": {"extra": 42}},
            {"id": False}, {"id": 4, "first_name": []},
            {"id": 5, "first_name": "بازو", "is_bot": True},
            {"id": 8, "first_name": None}, {"id": 3, "is_bot": "false"},
        ]
        raw = service_message(new_chat_members=participants, left_chat_member=participants[0])
        expected_raw = copy.deepcopy(raw)
        msg = bt.Message.from_dict(None, raw)
        joined = msg.new_chat_members
        self.assertIsInstance(joined, tuple)
        self.assertTrue(all(isinstance(user, bt.User) for user in joined))
        self.assertEqual([(user.id, user.first_name, user.is_bot) for user in joined],
                         [(9, "نیلوفر", False), (5, "بازو", True), (8, None, None)])
        self.assertEqual(msg.left_chat_member, joined[0])
        self.assertEqual(msg.sender.id, 2)
        self.assertEqual(raw, expected_raw)
        self.assertIs(joined[0].raw, participants[0])

    def test_absent_and_malformed_events_do_not_match(self):
        invalid_member = (False, 17, "3", {}, {"id": False}, {"id": "3"},
                          {"id": 3, "username": []}, {"id": 3, "can_join_groups": 1})
        for invalid in (None, [], list(invalid_member), *invalid_member, {"id": 3}):
            with self.subTest(invalid=invalid):
                msg = bt.Message.from_dict(None, service_message(new_chat_members=invalid))
                self.assertEqual(msg.new_chat_members, ())
                self.assertFalse(bt.filters.new_chat_members.matches(msg))
        for invalid in (None, [], *invalid_member):
            with self.subTest(invalid=invalid):
                msg = bt.Message.from_dict(None, service_message(left_chat_member=invalid))
                self.assertIsNone(msg.left_chat_member)
                self.assertFalse(bt.filters.left_chat_member.matches(msg))

    def test_topic_filter_follows_existing_typed_accessor(self):
        for event, expected in (({}, True), ({"new_field": True}, True), (None, False), ([], False)):
            msg = bt.Message.from_dict(None, service_message(forum_topic_created=event))
            self.assertIsNone(msg.message_thread_id)
            self.assertEqual(bt.filters.forum_topic_created.matches(msg), expected)

    async def test_composed_group_routes_use_member_not_actor(self):
        requests = []

        def transport(request):
            body = json.loads(request.content)
            requests.append((request.url.path.rsplit("/", 1)[-1], body))
            return httpx.Response(200, json={
                "ok": True, "result": {"message_id": 60, "chat": {"id": -123}, "text": body["text"]},
            })

        async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as client:
            bot = bt.Bot("synthetic-test-token", http_client=client)
            app = bt.App(bot)
            group = bt.filters.chat_type("group")

            @app.on_message(group & bt.filters.new_chat_members)
            async def welcome(msg):
                names = ", ".join(member.first_name or str(member.id) for member in msg.new_chat_members)
                await msg.reply(f"خوش آمدید {names}")

            @app.on_message(group & bt.filters.left_chat_member)
            async def goodbye(msg):
                member = msg.left_chat_member
                assert member is not None
                await msg.reply(f"خدانگهدار {member.first_name}")

            users = [{"id": 10, "first_name": "رها", "is_bot": False},
                     {"id": 11, "first_name": "نیما", "is_bot": False}]
            for index, message in enumerate((
                service_message(text="متن عادی"),
                service_message(new_chat_members=[None, {"id": True}]),
                service_message(left_chat_member={"id": "11"}),
                {**service_message(new_chat_members=users), "chat": {"id": 123, "type": "private"}},
                service_message(new_chat_members=users),
                service_message(left_chat_member=users[1]),
            )):
                await app.dispatch({"update_id": index + 1, "message": message})

        self.assertEqual(requests, [
            ("sendMessage", {"chat_id": -123, "text": "خوش آمدید رها, نیما", "reply_to_message_id": 7}),
            ("sendMessage", {"chat_id": -123, "text": "خدانگهدار نیما", "reply_to_message_id": 7}),
        ])


if __name__ == "__main__":
    unittest.main()
