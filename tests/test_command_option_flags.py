"""Explicit flags do not consume values or leak partial command results."""
import unittest

import batoon as bt
import httpx
from test_offline_network import block_external_network


def tokens(*parts):
    return bt.CommandTokens(parts, None)


class CommandOptionFlagsTests(unittest.IsolatedAsyncioTestCase):
    def parser(self):
        return bt.CommandOptions(
            {"city": bt.FormField.text(), "limit": bt.FormField.integer(minimum=-9, maximum=9)},
            required=("city",), defaults={"limit": 3}, flags=("brief", "silent"),
        )

    def test_presence_and_configured_order(self):
        parser = self.parser()
        result = parser.parse(tokens("--silent", "--city=تهران", "--brief", "tea", "--limit", "-۲"))
        self.assertTrue(result.ok)
        self.assertEqual(result.flags, ("brief", "silent"))
        self.assertEqual(result.values, {"city": "تهران", "limit": -2})
        self.assertEqual(result.positionals, ("tea",))
        plain = parser.parse(tokens("--city=x", "--", "--brief"))
        self.assertEqual((plain.flags, plain.values, plain.positionals), ((), {"city": "x", "limit": 3}, ("--brief",)))
        self.assertNotEqual(parser.parse(tokens("--city=x", "--brief")), parser.parse(tokens("--city=x")))
        self.assertEqual(parser.parse(tokens("--city=--brief")).values["city"], "--brief")
        self.assertEqual(bt.CommandOptions({"city": bt.FormField.text()}).parse(tokens()).flags, ())

    def test_atomic_rejections_and_precedence(self):
        parser = self.parser()
        for parts, reason, key in (
            (("--brief",), "missing_option", "city"),
            (("--city", "--brief"), "missing_value", "city"),
            (("--city=x", "--brief="), "unexpected_value", "brief"),
            (("--city=x", "--brief=PRIVATE"), "unexpected_value", "brief"),
            (("--city=x", "--brief", "--brief"), "duplicate_option", "brief"),
            (("--city=x", "--brief", "--brief=PRIVATE"), "duplicate_option", "brief"),
            (("--city=x", "--brief", "--unknown"), "unknown_option", None),
            (("--city=x", "--brief", "--limit=PRIVATE"), "invalid_value", "limit"),
            (("--brief", "--city=x", "--city=y"), "duplicate_option", "city"),
        ):
            with self.subTest(parts=parts):
                r = parser.parse(tokens(*parts))
                self.assertEqual((r.reason, r.option, r.values, r.flags, r.positionals),
                                 (reason, key, None, None, None))
                self.assertNotIn("PRIVATE", repr(r))
        self.assertIsNone(parser.parse(bt.CommandTokens(None, "malformed_quote")).flags)

    def test_flags_only_and_configuration(self):
        class Substr(str):
            pass
        class Subtuple(tuple):
            pass
        for flags, error in (
            (["brief"], TypeError), (Subtuple(("brief",)), TypeError),
            ((False,), TypeError), ((Substr("brief"),), TypeError),
            (("brief","brief"), ValueError), (("city",), ValueError),
            (("۱",), ValueError), (("",), ValueError), (("a"*33,), ValueError),
            (tuple(f"a{i}" for i in range(32)), ValueError),
        ):
            with self.subTest(flags=flags), self.assertRaises(error):
                bt.CommandOptions({"city": bt.FormField.text()}, flags=flags)
        for kwargs in ({"required": ("brief",)}, {"defaults": {"brief": 1}}):
            with self.assertRaises(ValueError):
                bt.CommandOptions({}, flags=("brief",), **kwargs)
        with self.assertRaises(ValueError):
            bt.CommandOptions({})
        parser = bt.CommandOptions({}, flags=("brief",))
        self.assertEqual(parser.parse(tokens("--brief", "tea")).values, {})
        self.assertEqual(parser.parse(tokens("--brief", "tea")).positionals, ("tea",))
        self.assertEqual(parser.parse(tokens("--brief", "tea")).flags, ("brief",))
        self.assertEqual(parser.parse(tokens()).flags, ())
        maximum = bt.CommandOptions({}, flags=tuple(f"a{i}" for i in range(32)))
        self.assertEqual(maximum.parse(tokens("--a31")).flags, ("a31",))

    async def test_native_both_providers_and_positional_composition(self):
        self.enterContext(block_external_network())
        def forbidden(request):
            self.fail("Local command parsing must not contact a provider")
        async with httpx.AsyncClient(transport=httpx.MockTransport(forbidden), trust_env=False) as http:
            for provider in ("bale", "telegram"):
                bot = bt.Bot("42:SYNTHETIC" if provider == "telegram" else "SYNTHETIC",
                             platform=provider, http_client=http)
                app = bt.App(bot)
                named = self.parser()
                positional = bt.CommandArguments({"product": bt.FormField.text()})
                seen = []

                @app.command("search")
                async def search(message):
                    options = named.parse(message.command_tokens())
                    args = positional.parse(options)
                    seen.append((options.values, options.flags, args.values))

                for i, text in ((1, '/search --brief "green tea" --city=تهران'),
                                (2, '/search coffee --city=تبریز --limit=-۲ --silent'),
                                (3, '/search --brief=invalid tea --city=تهران')):
                    await app.dispatch({"update_id": i, "message": {
                        "message_id": i, "date": 4, "text": text, "chat": {"id": -42, "type": "group"},
                        "from": {"id": 8, "is_bot": False, "first_name": "Synthetic"},
                    }})
                self.assertEqual(seen, [
                    ({"city": "تهران", "limit": 3}, ("brief",), {"product": "green tea"}),
                    ({"city": "تبریز", "limit": -2}, ("silent",), {"product": "coffee"}),
                    (None, None, None),
                ])
                caption = bt.Message.from_dict(bot, {"message_id": 4, "date": 4,
                    "chat": {"id": -42, "type": "group"}, "caption": "/search tea --city=تهران --brief"})
                self.assertEqual(named.parse(caption.caption_command_tokens()).flags, ("brief",))
