"""Deferred offline regression coverage for explicitly versioned callback payloads."""

from dataclasses import FrozenInstanceError
import unittest
from unittest.mock import AsyncMock

import batoon as bt
from batoon.keyboard import callback_int, callback_value


def click_event(index, data, *, chat_id=42, user_id=7, message_id=8):
    return {"update_id": index, "callback_query": {
        "id": "synthetic-click", "data": data,
        "from": {"id": user_id, "first_name": "Synthetic", "is_bot": False},
        "message": {"message_id": message_id, "chat": {"id": chat_id},
                    "from": {"id": 9000, "is_bot": True}},
    }}


class CallbackRevisionTests(unittest.TestCase):
    def assert_valid(self, result, value):
        self.assertIsInstance(result, bt.CallbackRevisionResult)
        self.assertTrue(result.ok)
        self.assertIsNone(result.reason)
        self.assertEqual(result.value, value)
        self.assertIs(type(result.value), int)

    def assert_invalid(self, result, reason):
        self.assertIsInstance(result, bt.CallbackRevisionResult)
        self.assertFalse(result.ok)
        self.assertIsNone(result.value)
        self.assertEqual(result.reason, reason)

    def test_roundtrip_actual_inline_buttons_canonical_fields_and_bounds(self):
        codec = bt.CallbackRevision("catalog", revision=7, minimum=-10, maximum=10)
        for value in (-10, -1, 0, 1, 10):
            data = codec.encode(value)
            self.assertEqual(data, f"catalog:7:{value}")
            button = bt.InlineButton.callback("نمونه", data)
            self.assertEqual(button.callback_data, data)
            self.assert_valid(codec.decode(button.callback_data), value)
        self.assert_invalid(codec.decode("catalog:7:11"), "out_of_range")
        self.assert_invalid(codec.decode("catalog:7:-11"), "out_of_range")

    def test_existing_unrevisioned_helpers_and_pagination_are_unchanged(self):
        codec = bt.CallbackRevision("catalog", revision=7, minimum=1, maximum=3)
        data = codec.encode(2)
        self.assertEqual(callback_value(data, namespace="catalog"), "7:2")
        self.assertIsNone(callback_int(data, namespace="catalog", minimum=1, maximum=3))
        legacy = bt.InlineButton.callback_group("نمونه", "catalog", 2)
        self.assertEqual(legacy.callback_data, "catalog:2")
        self.assertEqual(callback_int(legacy.callback_data, namespace="catalog", minimum=1, maximum=3), 2)
        self.assert_invalid(codec.decode(legacy.callback_data), "malformed")
        buttons = [bt.InlineButton.callback_group("کالا", "catalog-item", n) for n in range(1, 6)]
        menu = bt.InlineKeyboard.paginate(buttons, namespace="catalog-page", page=2, page_size=2)
        arrows = menu.to_dict()["inline_keyboard"][-1]
        self.assertEqual([arrow["callback_data"] for arrow in arrows], ["catalog-page:1", "catalog-page:3"])

    def test_direct_result_constructor_checks_consistency_and_hides_values(self):
        result = bt.CallbackRevisionResult(value=786542, reason=None)
        self.assert_valid(result, 786542)
        self.assertNotIn("786542", repr(result))
        private = "synthetic-private-result"
        for value, reason in ((True, None), (None, None), (1 << 63, None), (-(1 << 63)-1, None),
                              (private, None), (7, "stale"), (private, "malformed"),
                              (None, private), (None, True)):
            with self.subTest(value_type=type(value), reason_type=type(reason)):
                with self.assertRaises(ValueError) as caught:
                    bt.CallbackRevisionResult(value=value, reason=reason)
                self.assertNotIn(private, str(caught.exception))

    def test_stale_classification_only_after_complete_canonical_shape_validation(self):
        codec = bt.CallbackRevision("catalog", revision=7, minimum=1, maximum=3)
        for data in ("catalog:6:1", "catalog:8:1", "catalog:6:900", "catalog:0:-1",
                     f"catalog:{(1 << 63)-1}:{-(1 << 63)}"):
            with self.subTest(data=data):
                self.assert_invalid(codec.decode(data), "stale")
        # Even old revision with malformed or impossible global value is not
        # a well-formed stale token.
        for data in ("catalog:6:+1", "catalog:6:01", "catalog:6:-0", "catalog:6:۱",
                     "catalog:6:1:2", "catalog:6:", "catalog:6:bad",
                     f"catalog:6:{1 << 63}", f"catalog:6:{-(1 << 63)-1}"):
            with self.subTest(data=data):
                self.assert_invalid(codec.decode(data), "malformed")
        self.assert_invalid(codec.decode("catalog:7:4"), "out_of_range")
        self.assert_invalid(codec.decode("catalog:7:0"), "out_of_range")
        self.assert_valid(codec.decode("catalog:7:3"), 3)

    def test_malformed_namespace_revision_value_and_oversized_raw_are_neutral(self):
        codec = bt.CallbackRevision("catalog", revision=0, minimum=-5, maximum=5)
        marker = "synthetic-private-data"
        malformed = (
            None, False, 7, b"catalog:0:1", [], "", marker,
            "other:0:1", "catalog:1", "catalog::1", "catalog:0:1:2",
            "catalog:-1:1", "catalog:+0:1", "catalog:00:1", "catalog:۰:1",
            f"catalog:{1 << 63}:1", "catalog:0:+1", "catalog:0:-0",
            "catalog:0:۰", "catalog:0:01", "catalog:0:1.0", "catalog:0:1_0",
            "catalog:0:−1", "catalog:0: 1", "catalog:0:1\n",
            "catalog:0:1\ud800", "catalog:0:" + marker + "x" * 1000,
        )
        for data in malformed:
            with self.subTest(data_type=type(data)):
                result = codec.decode(data)
                self.assert_invalid(result, "malformed")
                self.assertNotIn(marker, repr(result))

    def test_utf8_byte_limit_and_signed64_domain(self):
        namespace = "ش" * 30
        codec = bt.CallbackRevision(namespace, revision=0, minimum=1, maximum=1)
        data = codec.encode(1)
        self.assertEqual(len(data.encode("utf-8")), 64)
        self.assert_valid(codec.decode(data), 1)
        self.assert_invalid(codec.decode(data + "0"), "malformed")
        with self.assertRaises(ValueError):
            bt.CallbackRevision(namespace + "ش", revision=0, minimum=1, maximum=1)

        maximum = (1 << 63) - 1
        minimum = -(1 << 63)
        codec = bt.CallbackRevision("x", revision=maximum, minimum=minimum, maximum=maximum)
        self.assert_valid(codec.decode(codec.encode(minimum)), minimum)
        self.assert_valid(codec.decode(codec.encode(maximum)), maximum)
        with self.assertRaises(ValueError):
            codec.encode(maximum + 1)

        # Configuration checks the longest possible value for the current
        # revision, rather than admitting a codec that cannot encode its range.
        with self.assertRaises(ValueError):
            bt.CallbackRevision("x" * 40, revision=maximum, minimum=minimum, maximum=maximum)

    def test_invalid_developer_config_and_encode_are_errors_without_echo(self):
        private = "synthetic-private-config"
        invalid = (
            lambda: bt.CallbackRevision(False, revision=1, minimum=0, maximum=1),
            lambda: bt.CallbackRevision("", revision=1, minimum=0, maximum=1),
            lambda: bt.CallbackRevision(private + ":scope", revision=1, minimum=0, maximum=1),
            lambda: bt.CallbackRevision(private + "\ud800", revision=1, minimum=0, maximum=1),
            lambda: bt.CallbackRevision("x", revision=True, minimum=0, maximum=1),
            lambda: bt.CallbackRevision("x", revision=-1, minimum=0, maximum=1),
            lambda: bt.CallbackRevision("x", revision=1 << 63, minimum=0, maximum=1),
            lambda: bt.CallbackRevision("x", revision=0, minimum=False, maximum=1),
            lambda: bt.CallbackRevision("x", revision=0, minimum=0, maximum=True),
            lambda: bt.CallbackRevision("x", revision=0, minimum=2, maximum=1),
            lambda: bt.CallbackRevision("x", revision=0, minimum=-(1 << 63)-1, maximum=1),
            lambda: bt.CallbackRevision("x", revision=0, minimum=0, maximum=1 << 63),
        )
        for index, make in enumerate(invalid):
            with self.subTest(case=index):
                with self.assertRaises((TypeError, ValueError)) as caught:
                    make()
                self.assertNotIn(private, str(caught.exception))

        codec = bt.CallbackRevision(private, revision=42, minimum=0, maximum=10)
        for value in (True, False, None, private, -1, 11):
            with self.subTest(value_type=type(value)), self.assertRaises((TypeError, ValueError)) as caught:
                codec.encode(value)
            self.assertNotIn(private, str(caught.exception))
        self.assertNotIn(private, repr(codec))
        result = codec.decode(codec.encode(7))
        self.assert_valid(result, 7)
        with self.assertRaises((FrozenInstanceError, AttributeError, TypeError)):
            result.value = 6
        with self.assertRaises((FrozenInstanceError, AttributeError, TypeError)):
            codec.revision = 43


class CallbackRevisionIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_catalog_handler_keeps_explicit_owner_message_chat_and_stage_guards(self):
        bot = AsyncMock(spec=bt.Bot)
        bot.call.return_value = True
        app = bt.App(bot)
        codec = bt.CallbackRevision("catalog", revision=2, minimum=1, maximum=3)
        old = bt.CallbackRevision("catalog", revision=1, minimum=1, maximum=10)
        state = app.state_for_ids(42, 7)
        await state.set("choose", data={"menu_message_id": 8})
        observed = []

        @app.callback_group("catalog")
        async def handler(callback, raw_value):
            # The codec does not authenticate a clicker or know which chat,
            # message or stage allows this selection.
            if callback.chat_id != 42 or callback.sender_id != 7 or callback.message_id != 8:
                observed.append("ignored ownership")
                return
            bound = app.state_for(callback)
            if not await bound.is_stage("choose"):
                observed.append("ignored stage")
                return
            result = codec.decode(callback.data)
            if result.reason == "stale":
                observed.append("stale")
                await callback.answer("منو قدیمی است")
                return
            if not result.ok:
                observed.append(result.reason)
                return
            changed = await bound.transition_merge("choose", "selected", data={"item": result.value})
            observed.append(changed)

        current = codec.encode(3)
        for index, data, kwargs in (
            (1, current, {"user_id": 99}),
            (2, current, {"chat_id": 99}),
            (3, current, {"message_id": 99}),
            (4, old.encode(8), {}),
            (5, "catalog:1:bad", {}),
            (6, "catalog:2:999", {}),
        ):
            await app.dispatch(click_event(index, data, **kwargs))
            self.assertEqual(await state.get(), bt.ConversationState("choose", {"menu_message_id": 8}))
        await app.dispatch(click_event(7, current))
        await app.dispatch(click_event(8, old.encode(1)))
        self.assertEqual(await state.get(),
                         bt.ConversationState("selected", {"menu_message_id": 8, "item": 3}))
        self.assertEqual(observed, ["ignored ownership"] * 3 +
                         ["stale", "malformed", "out_of_range", True, "ignored stage"])
        bot.call.assert_awaited_once_with("answerCallbackQuery", callback_query_id="synthetic-click",
                                          text="منو قدیمی است")
