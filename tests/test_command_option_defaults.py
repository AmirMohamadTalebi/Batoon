"""Explicit, typed and canonical defaults for named command arguments."""
import copy
import unittest
from unittest.mock import patch

import batoon as bt
import httpx
from test_offline_network import block_external_network


def tokens(*parts):
    return bt.CommandTokens(parts,None)


def fields():
    return {
        "city": bt.FormField.text(),
        "limit": bt.FormField.integer(minimum=0,maximum=9),
        "date": bt.FormField.iso_date(),
        "note": bt.FormField.text(min_length=0,trim=True),
        "extra": bt.FormField.text(),
    }


class CommandOptionDefaultsTests(unittest.IsolatedAsyncioTestCase):
    async def test_omitted_options_default_in_schema_order_and_explicit_values_win(self):
        configured = {"note":"", "date":"2027-01-02","limit":0}
        parser = bt.CommandOptions(fields(),required=("city",),defaults=configured)
        configured.clear()
        defaulted = parser.parse(tokens("tea","--city=تهران","--","--limit=9"))
        self.assertTrue(defaulted.ok)
        self.assertEqual(defaulted.values,{"city":"تهران","limit":0,"date":"2027-01-02","note":""})
        self.assertEqual(list(defaulted.values),["city","limit","date","note"])
        self.assertEqual(defaulted.positionals,("tea","--limit=9"))
        override = parser.parse(tokens("--note", " changed ", "--date","۲۰۲۷-۰۲-۰۱","--city=تهران","--limit=۳"))
        self.assertEqual(override.values,{"city":"تهران","limit":3,"date":"2027-02-01","note":"changed"})
        self.assertEqual(list(override.values),["city","limit","date","note"])
        defaulted.values.clear()
        self.assertEqual(defaulted.values["limit"],0)
        parser2 = bt.CommandOptions({"name":bt.FormField.text(min_length=0)},defaults={"name":"literal"})
        self.assertEqual(parser2.parse(tokens("--name=")).values,{"name":""})
        parser3 = bt.CommandOptions({"name":bt.FormField.text()},defaults={"name":"--literal"})
        self.assertEqual(parser3.parse(tokens()).values,{"name":"--literal"})

    async def test_configuration_validation_neutral_and_preserves_old_no_default_order(self):
        original = bt.CommandOptions(fields(),required=("city",))
        explicit_empty = bt.CommandOptions(fields(),required=("city",),defaults={})
        for parser in (original,explicit_empty):
            r=parser.parse(tokens("--note=x","--city=y"))
            self.assertEqual(r.values,{"city":"y","note":"x"})
            self.assertEqual(list(r.values),["city","note"])
        self.assertEqual(original,explicit_empty)

        class CustomDict(dict):
            pass

        class CustomKey(str):
            pass

        for defaults,error in (
            ([],TypeError), (CustomDict(limit=1),TypeError), ({CustomKey("limit"):1},TypeError),
            ({1:"x"},TypeError), ({"limit":True},TypeError), ({"limit":None},TypeError),
            ({"limit":"1"},ValueError), ({"limit":10},ValueError), ({"city":"PRIVATE"},ValueError),
            ({"PRIVATE-UNKNOWN":"x"},ValueError), ({"date":"۲۰۲۷-۰۱-۰۲"},ValueError),
            ({"note":"  untrimmed  "},ValueError),
            ({"note":"PRIVATE\ud800"},ValueError),
        ):
            with self.subTest(error=error), self.assertRaises(error) as caught:
                bt.CommandOptions(fields(),required=("city",),defaults=defaults)
            self.assertNotIn("PRIVATE",str(caught.exception))

        with patch.object(bt.FormField,"parse",side_effect=AssertionError("reject config shape before canonical parsing")):
            with self.assertRaises(ValueError):
                bt.CommandOptions(fields(),defaults={"limit":1,"unknown":"x"})

    async def test_default_does_not_replace_invalid_or_missing_required_option(self):
        parser = bt.CommandOptions(fields(),required=("city",),defaults={"limit":2,"date":"2027-01-02"})
        for parts,reason,key in (
            (("--limit=8",),"missing_option","city"),
            (("--city=x","--limit"),"missing_value","limit"),
            (("--city=x","--limit=99"),"invalid_value","limit"),
            (("--city=x","--limit=PRIVATE"),"invalid_value","limit"),
            (("--city=x","--date=bad"),"invalid_value","date"),
            (("--city=x","--limit=1","--limit=2"),"duplicate_option","limit"),
        ):
            result = parser.parse(tokens(*parts))
            self.assertEqual((result.ok,result.reason,result.option,result.values,result.positionals),
                             (False,reason,key,None,None))
            self.assertNotIn("PRIVATE",repr(result))
        self.assertEqual(parser.parse(bt.CommandTokens(None,"malformed_quote")).reason,"invalid_tokens")
        self.assertEqual(parser.parse(tokens("--city=x","--limit=9")).values["limit"],9)

    async def test_default_token_budget_and_canonical_types(self):
        rules={"a":bt.FormField.text(),"b":bt.FormField.text()}
        within=bt.CommandOptions(rules,defaults={"a":"😀"*4096})
        self.assertEqual(within.parse(tokens()).values,{"a":"😀"*4096})
        with self.assertRaises(ValueError):
            bt.CommandOptions(rules,defaults={"a":"😀"*4096,"b":"x"})
        with self.assertRaises(ValueError):
            bt.CommandOptions(rules,defaults={"a":"A"*4096,"b":"x"})
        parser=bt.CommandOptions({
            "amount":bt.FormField.fixed_decimal(scale=2,minimum="0",maximum="10"),
            "choice":bt.FormField.choice(("یک","دو"),persian_letters=True),
        },defaults={"amount":"1.00","choice":"یک"})
        self.assertEqual(parser.parse(tokens()).values,{"amount":"1.00","choice":"یک"})
        self.assertEqual(parser.parse(tokens("--amount=۲.۳","--choice=يك")).values,
                         {"amount":"2.30","choice":"یک"})
        for wrong in ({"amount":"1.0"},{"choice":"يك"}):
            with self.assertRaises(ValueError):
                bt.CommandOptions({
                    "amount":bt.FormField.fixed_decimal(scale=2,minimum="0",maximum="10"),
                    "choice":bt.FormField.choice(("یک","دو"),persian_letters=True),
                },defaults=wrong)
        self.assertNotIn("یک",repr(parser))
        with self.assertRaises(TypeError):
            copy.copy(parser)

    async def test_native_both_provider_command_handler_and_positional_composition_no_network(self):
        self.enterContext(block_external_network())
        def forbidden(request):
            self.fail("Local command parsing must not contact provider")
        async with httpx.AsyncClient(transport=httpx.MockTransport(forbidden),trust_env=False) as http:
            for provider in ("bale","telegram"):
                bot=bt.Bot("42:SYNTHETIC_CATALOG" if provider=="telegram" else "SYNTHETIC_CATALOG",
                           platform=provider,http_client=http)
                app=bt.App(bot)
                named=bt.CommandOptions(fields(),required=("city",),defaults={"limit":3,"note":""})
                positional=bt.CommandArguments({"product":bt.FormField.text()})
                seen=[]

                @app.command("search")
                async def search(message):
                    opts=named.parse(message.command_tokens())
                    args=positional.parse(opts)
                    seen.append((opts.values,args.values))

                for i,text in ((1,'/search "green tea" --city=تهران'),
                               (2,'/search coffee --city=تبریز --limit=۲')):
                    await app.dispatch({"update_id":i,"message":{
                        "message_id":i,"date":4,"text":text,"chat":{"id":-42,"type":"group"},
                        "from":{"id":8,"is_bot":False,"first_name":"Synthetic"},
                    }})
                self.assertEqual(seen,[
                    ({"city":"تهران","limit":3,"note":""},{"product":"green tea"}),
                    ({"city":"تبریز","limit":2,"note":""},{"product":"coffee"}),
                ])
                caption=bt.Message.from_dict(bot,{"message_id":3,"date":4,
                    "chat":{"id":-42,"type":"group"},"caption":"/search tea --city=تهران"})
                self.assertEqual(named.parse(caption.caption_command_tokens()).values,
                                 {"city":"تهران","limit":3,"note":""})
