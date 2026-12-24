"""Deferred offline regressions for reported service member ID filters."""
import unittest
from unittest.mock import AsyncMock

import batoon as bt


def event(**fields):
    return {"update_id": 41, "message": {
        "message_id": 71, "chat": {"id": -82, "type": "group"}, "from": {"id": 9}, **fields,
    }}


class MembershipIDFilterTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)
        self.app = bt.App(self.bot)

    def message(self, **fields):
        return bt.Message.from_dict(self.bot, event(**fields)["message"])

    def test_multi_member_any_match_and_unchanged_member_tuple(self):
        f = bt.filters
        members = [{"id": 7}, {"id": 8, "is_bot": True}, {"id": False}, {"id": 2**53 + 17}]
        msg = self.message(new_chat_members=members)
        self.assertTrue(f.joined_member_ids(8, 999).matches(msg))
        self.assertTrue(f.joined_member_ids(2**53 + 17).matches(msg))
        self.assertFalse(f.joined_member_ids(9).matches(msg))  # inviter/actor
        self.assertFalse(f.joined_member_ids(-82).matches(msg))  # destination
        self.assertFalse(f.joined_member_ids().matches(msg))
        self.assertTrue(f.new_chat_members.matches(msg))
        self.assertEqual(tuple(member.id for member in msg.new_chat_members), (7, 8, 2**53 + 17))
        self.assertIs(msg.raw["new_chat_members"], members)
        self.assertFalse(f.left_member_ids(7).matches(msg))
        self.assertEqual(self.bot.mock_calls, [])

    def test_left_member_exact_ids_and_separate_actor(self):
        f = bt.filters
        for member_id in (0, -7, 8, 2**53 + 17):
            raw = {"id": member_id}
            msg = self.message(left_chat_member=raw)
            self.assertTrue(f.left_member_ids(member_id).matches(msg))
            self.assertFalse(f.left_member_ids(9).matches(msg))
            self.assertFalse(f.left_member_ids().matches(msg))
            self.assertFalse(f.joined_member_ids(member_id).matches(msg))
            self.assertTrue(f.left_chat_member.matches(msg))
            self.assertIs(msg.raw["left_chat_member"], raw)
        self.assertEqual(self.bot.mock_calls, [])

    def test_missing_and_malformed_member_shapes_do_not_match(self):
        f = bt.filters
        for invalid in (None, {}, [], False, "7", {"id": True}, {"id": "7"},
                        {"id": 7, "first_name": []}, {"id": 7, "is_bot": "yes"}):
            self.assertFalse(f.left_member_ids(7, 1).matches(self.message(left_chat_member=invalid)))
            self.assertFalse(f.joined_member_ids(7, 1).matches(self.message(new_chat_members=[invalid])))
        for invalid in (None, {}, False, "7", {"id": 7}):
            self.assertFalse(f.joined_member_ids(7).matches(self.message(new_chat_members=invalid)))
        self.assertFalse(f.joined_member_ids(7).matches(self.message()))
        self.assertFalse(f.left_member_ids(7).matches(self.message()))

    def test_no_inference_from_reply_or_forwarded_origin(self):
        f = bt.filters
        original = event(new_chat_members=[{"id": 7}], left_chat_member={"id": 7})["message"]
        msg = self.message(
            reply_to_message=original, forward_from={"id": 7}, forward_from_chat={"id": 7},
            sender_chat={"id": 7},
        )
        self.assertFalse(f.joined_member_ids(7).matches(msg))
        self.assertFalse(f.left_member_ids(7).matches(msg))
        self.assertEqual(self.bot.mock_calls, [])

    def test_exact_int_guard_even_for_custom_typed_accessors(self):
        class CustomMessage(bt.Message):
            @property
            def new_chat_members(self):
                return (bt.User(True),)

            @property
            def left_chat_member(self):
                return bt.User(True)

        msg = CustomMessage(71, bt.Chat(-82), None, {}, self.bot)
        self.assertFalse(bt.filters.joined_member_ids(1).matches(msg))
        self.assertFalse(bt.filters.left_member_ids(1).matches(msg))

    def test_config_allowlist_validation_and_uncalled_factory_guard(self):
        class IntSubclass(int):
            pass
        for factory in (bt.filters.joined_member_ids, bt.filters.left_member_ids):
            for invalid in (None, True, 1.0, "7", [], IntSubclass(7)):
                with self.assertRaisesRegex(TypeError, "^Allowlist IDs must be integers"):
                    factory(invalid)
            with self.assertRaisesRegex(TypeError, "uncalled filter factory"):
                self.app.on_message(factory)
            with self.assertRaisesRegex(TypeError, "does not accept message filters"):
                self.app.on_callback(factory)

    async def test_real_group_dispatch_and_generic_fallback(self):
        f = bt.filters
        joins, leaves, fallback = AsyncMock(), AsyncMock(), AsyncMock()
        self.app.on_message(f.group & f.joined_member_ids(7, 8))(joins)
        self.app.on_message(f.group & f.left_member_ids(7))(leaves)
        self.app.on_message(fallback)
        for raw in (
            event(new_chat_members=[{"id": 9}]),
            event(new_chat_members=[{"id": 9}], **{"from": {"id": 7}}),
            event(left_chat_member={"id": 8}),
            event(new_chat_members=[{"id": 7}], chat={"id": 5, "type": "private"}),
        ):
            await self.app.dispatch(raw)
        self.assertEqual(fallback.await_count, 4)
        joins.assert_not_called()
        leaves.assert_not_called()
        await self.app.dispatch(event(new_chat_members=[{"id": 8}, {"id": 9}]))
        joins.assert_awaited_once()
        self.assertEqual(tuple(member.id for member in joins.await_args.args[0].new_chat_members), (8, 9))
        await self.app.dispatch(event(left_chat_member={"id": 7}))
        leaves.assert_awaited_once()
        self.assertEqual(leaves.await_args.args[0].left_chat_member.id, 7)
        self.assertEqual(fallback.await_count, 4)
        self.assertEqual(self.bot.mock_calls, [])


if __name__ == "__main__":
    unittest.main()
