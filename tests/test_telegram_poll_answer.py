"""Deferred, mock-only checks of explicit Telegram poll-answer reading."""
from dataclasses import FrozenInstanceError, replace
import unittest

import httpx
import batoon as bt


def answer(**extra):
    return {"poll_id": "SYNTHETIC_POLL", "option_ids": [2, 0],
            "user": {"id": 71, "first_name": "SYNTHETIC_USER", "is_bot": False}, **extra}


class TelegramPollAnswerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        client = httpx.AsyncClient(transport=httpx.MockTransport(
            lambda request: self.fail("poll answer inspection must not send requests")
        ), trust_env=False)
        self.addAsyncCleanup(client.aclose)
        self.telegram = bt.Bot("10:TG_SYNTHETIC", http_client=client, platform="telegram")
        self.bale = bt.Bot("BALE_SYNTHETIC", http_client=client)
        self.app = bt.App(self.telegram)
        self.foreign = bt.App(bt.Bot("11:OTHER_SYNTHETIC", http_client=client, platform="telegram"))

    async def test_reported_user_chat_and_withdrawal_are_explicit_unknown_lanes(self):
        raw = {"update_id": 1, "poll_answer": answer(option_persistent_ids=["TWO", "ZERO"])}
        update = self.app.parse_update(raw)
        report = update.telegram_poll_answer()
        self.assertEqual(update.kind, "unknown")
        self.assertIsNone(update.context())
        self.assertEqual(report, bt.PollAnswer("SYNTHETIC_POLL", (2, 0), bt.User(71, "SYNTHETIC_USER", False),
                                              option_persistent_ids=("TWO", "ZERO")))
        self.assertIsNone(report.voter_chat)
        self.assertEqual(repr(report), "PollAnswer()")
        with self.assertRaises(FrozenInstanceError):
            report.option_ids = ()
        raw["poll_answer"]["option_ids"].append(99)
        raw["poll_answer"]["user"]["first_name"] = "Changed"
        self.assertEqual(report.option_ids, (2, 0))
        self.assertEqual(report.user.first_name, "SYNTHETIC_USER")
        data = {"poll_id": "CHAT_POLL", "option_ids": [], "option_persistent_ids": [],
                "voter_chat": {"id": -42, "type": "channel", "title": "GROUP"}}
        result = self.app.parse_update({"update_id": 2, "poll_answer": data}).telegram_poll_answer()
        self.assertEqual(result.option_ids, ())
        self.assertEqual(result.option_persistent_ids, ())
        self.assertIsNone(result.user)
        self.assertEqual(result.voter_chat.id, -42)

    async def test_only_native_original_lane_and_same_owner_can_read(self):
        raw = {"update_id": 1, "poll_answer": answer()}
        update = self.app.parse_update(raw)
        self.assertIsNone(bt.Update(1, None, raw).telegram_poll_answer())
        self.assertIsNone(replace(update).telegram_poll_answer())
        self.assertIsNone(bt.Update.from_dict(self.bale, raw).telegram_poll_answer())
        self.assertIsNone(update.telegram_channel_post())
        with self.assertRaisesRegex(ValueError, "different Bot instance"):
            await self.foreign.dispatch(update)
        seen = []
        @self.app.on_unknown_update()
        async def unknown(event):
            seen.append(event.telegram_poll_answer())
        await self.app.dispatch(update)
        self.assertEqual(len(seen), 1)
        self.assertIsNotNone(seen[0])
        raw["update_id"] = 2
        self.assertIsNone(update.telegram_poll_answer())
        raw["update_id"] = 1
        raw["channel_post"] = {"message_id": 5, "date": 1, "chat": {"id": -42, "type": "channel"}}
        self.assertIsNone(update.telegram_poll_answer())
        del raw["poll_answer"]
        self.assertIsNone(update.telegram_channel_post())

    async def test_invalid_actor_and_indices_fail_closed_optional_persistent_ids_do_not(self):
        for extra in ({"user": None}, {"user": {"id": 0}}, {"voter_chat": {"id": -1, "type": "channel"}},
                      {"poll_id": ""}, {"option_ids": [True]}, {"option_ids": [-1]}, {"option_ids": [0, 0]},
                      {"option_ids": list(range(129))}, {"option_ids": [2**63]}, {"option_ids": ()}):
            raw = {"update_id": 1, "poll_answer": answer(**extra)}
            self.assertIsNone(self.app.parse_update(raw).telegram_poll_answer())
        for value in (["ONE"], ["ONE", "ONE"], ["ONE", "\ud800"], [True, "TWO"], None):
            raw = {"update_id": 1, "poll_answer": answer(option_persistent_ids=value)}
            result = self.app.parse_update(raw).telegram_poll_answer()
            self.assertEqual(result.option_ids, (2, 0))
            self.assertIsNone(result.option_persistent_ids)

    def test_one_pass_lane_selection_preserves_nulls_and_original_binding(self):
        raw = {"update_id": 1, "poll_answer": answer(), "future": None, "inline_query": None}
        update = self.app.parse_update(raw)
        self.assertIsNotNone(update.telegram_poll_answer())
        for marker in (False, 0, "", [], {}):
            raw["future"] = marker
            self.assertIsNone(update.telegram_poll_answer())
            self.assertIsNone(self.app.parse_update(raw).telegram_poll_answer())
        raw["future"] = None
        self.assertIsNotNone(update.telegram_poll_answer())
        raw["inline_query"] = {}
        self.assertIsNone(update.telegram_poll_answer())
        del raw["poll_answer"]
        self.assertIsNone(update.telegram_inline_query())

    def test_shared_bounded_actor_snapshot_preserves_minimal_data_and_limits(self):
        actor = {"id": 71, "first_name": "Name", "is_bot": False,
                 "username": "PRIVATE_OPTIONAL", "language_code": "fa"}
        options = list(range(128))
        ids = [str(index) for index in options]
        data = answer(user=actor, option_ids=options, option_persistent_ids=ids)
        report = self.app.parse_update({"update_id": 1, "poll_answer": data}).telegram_poll_answer()
        self.assertEqual(len(report.option_ids), 128)
        self.assertEqual(len(report.option_persistent_ids), 128)
        self.assertEqual(report.user.raw, {})
        self.assertIsNone(report.user.username)
        self.assertIsNone(report.user.language_code)
        actor["first_name"] = "Changed"
        options.append(128)
        ids.append("128")
        self.assertEqual(report.user.first_name, "Name")
        self.assertEqual(len(report.option_ids), 128)
        self.assertIsNone(self.app.parse_update({"update_id": 1, "poll_answer": data}).telegram_poll_answer())
