import unittest
from unittest.mock import AsyncMock
import batoon as bt

def event(**fields):
    return {"update_id": 1, "message": {"message_id": 2, "chat": {"id": 42}, **fields}}

class SenderUsernameFilterTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)
        self.app = bt.App(self.bot)

    def message(self, **fields):
        return bt.Message.from_dict(self.bot, event(**fields)["message"])

    def test_exact_literal_and_optional_casefold(self):
        exact = bt.filters.sender_username("Straße")
        folded = bt.filters.sender_username("STRASSE", ignore_case=True)
        m = self.message(**{"from": {"id": 7, "username": "Straße"}})
        self.assertTrue(exact.matches(m))
        self.assertTrue(folded.matches(m))
        self.assertFalse(bt.filters.sender_username("STRASSE").matches(m))
        self.assertFalse(bt.filters.sender_username(" Straße ").matches(m))
        self.assertFalse(bt.filters.sender_username("@Straße").matches(m))
        literal = self.message(**{"from": {"id": 7, "username": " @آ "}})
        self.assertTrue(bt.filters.sender_username(" @آ ").matches(literal))
        self.assertEqual(self.bot.mock_calls, [])

    def test_no_actor_substitution_and_invalid_reported_values(self):
        f = bt.filters.sender_username("match")
        for extra in ({"from": None, "forward_from": {"id": 7, "username": "match"}},
                      {"chat": {"id": 42, "username": "match"}},
                      {"reply_to_message": {"message_id": 1, "chat": {"id": 42}, "from": {"id": 7, "username": "match"}}},
                      {"from": {"id": 7, "username": "match"}, "sender_chat": {}},
                      {"from": {"id": 7, "username": "match"}, "sender_chat": False},
                      {"from": {"id": True, "username": "match"}}):
            self.assertFalse(f.matches(self.message(**extra)))
        class StrSubclass(str):
            pass
        for value in (None, True, [], "", " ", "PRIVATE\ud800", "x"*129, StrSubclass("match")):
            self.assertFalse(f.matches(self.message(**{"from": {"id":7,"username":value}})))
        self.assertTrue(f.matches(self.message(**{"from":{"id":7,"username":"match"}, "forward_from":{"id":8,"username":"different"}})))

    def test_config_bounds_and_uncalled_factory_guard(self):
        for value in (None, False, [], 7):
            with self.assertRaises(TypeError):
                bt.filters.sender_username(value)
        for value in ("", " \t", "PRIVATE\ud800", "😀"*129):
            with self.assertRaises(ValueError) as caught:
                bt.filters.sender_username(value)
            self.assertNotIn("PRIVATE", str(caught.exception))
        for value in (1, "true", None):
            with self.assertRaises(TypeError):
                bt.filters.sender_username("x", ignore_case=value)
        maximum = "😀"*128
        self.assertTrue(bt.filters.sender_username(maximum).matches(self.message(**{"from":{"id":7,"username":maximum}})))
        with self.assertRaisesRegex(TypeError, "uncalled filter factory"):
            self.app.on_message(bt.filters.sender_username)
        with self.assertRaisesRegex(TypeError, "does not accept message filters"):
            self.app.on_callback(bt.filters.sender_username)

    def test_custom_accessor_once_and_exact_user_id(self):
        class Custom(bt.Message):
            reads = 0
            @property
            def sender(self):
                type(self).reads += 1
                return bt.User(True, username="match")
        m = Custom(2, bt.Chat(42), None, {}, self.bot)
        self.assertFalse(bt.filters.sender_username("match").matches(m))
        self.assertEqual(Custom.reads,1)

    async def test_real_route_and_fallback(self):
        selected, fallback = AsyncMock(), AsyncMock()
        self.app.on_message(bt.filters.sender_username("Support", ignore_case=True) & bt.filters.text)(selected)
        self.app.on_message(fallback)
        for name in ("support", "other", None):
            await self.app.dispatch(event(text="answer", **{"from":{"id":7,"username":name}}))
        selected.assert_awaited_once()
        self.assertEqual(fallback.await_count,2)
        self.assertEqual(self.bot.mock_calls,[])
