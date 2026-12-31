"""Common ASCII mailbox spelling only; no DNS or SMTP."""
import json
import string
import unittest

import batoon as bt
import httpx
from test_offline_network import block_external_network


class FormEmailAddressTests(unittest.IsolatedAsyncioTestCase):
    def test_common_spelling_and_exact_ascii_alphabet(self):
        rule = bt.FormField.email_address()
        for raw, expected in (
            ("Ali+shop@EXAMPLE.COM", "Ali+shop@example.com"),
            ("first.Last@Sub.EXAMPLE.COM", "first.Last@sub.example.com"),
            ("!#$%&'*+-/=?^_`{|}~@example.com", "!#$%&'*+-/=?^_`{|}~@example.com"),
            ("a@xn--example.example.com", "a@xn--example.example.com"),
            ("0123@sub-2.example.com", "0123@sub-2.example.com"),
        ):
            self.assertEqual(rule.parse(raw).value, expected)
        atext = set(string.ascii_letters + string.digits + "!#$%&'*+-/=?^_`{|}~")
        domain_characters = set(string.ascii_letters + string.digits + "-")
        for code in range(128):
            ch = chr(code)
            self.assertEqual(rule.parse("a"+ch+"b@example.com").ok, ch in atext or ch == ".")
            self.assertEqual(rule.parse("a@x"+ch+"y.example.com").ok, ch in domain_characters or ch == ".")
        self.assertEqual(bt.FormField.email_address(trim=True).parse("  Ali+shop@EXAMPLE.COM\t").value,
                         "Ali+shop@example.com")
        self.assertEqual(rule.parse("  Ali+shop@EXAMPLE.COM\t").reason, "invalid_email_address")

    def test_bounds_and_malformed_input(self):
        rule = bt.FormField.email_address()
        maximum = "a"*64 + "@" + "x"*63 + "." + "y"*63 + "." + "z"*61
        self.assertEqual(len(maximum),254)
        self.assertEqual(rule.parse(maximum).value, maximum)
        for raw in ("", "@example.com", "a@", "a@@example.com", ".a@example.com",
                    "a.@example.com", "a..b@example.com", "A Name <a@example.com>",
                    '"a b"@example.com', "a(comment)@example.com", "a@localhost",
                    "a@.example.com", "a@example.com.", "a@ex..com", "a@-example.com",
                    "a@example-.com", "a@ex_ample.com", "a@example.123", "a@[127.0.0.1]",
                    "a@127.0.0.1", "a@مثال.example.com", "علی@example.com",
                    "a＠example.com", "a@example。com", "a@example.com\nInjected: value",
                    "a\x00@example.com", "a"*65+"@example.com", "a@"+"x"*64+".com",
                    maximum+"q"):
            with self.subTest(raw=raw):
                result = rule.parse(raw)
                self.assertEqual((result.reason,result.value),("invalid_email_address",None))
                self.assertNotIn(raw if raw else "PRIVATE",repr(result))
        for raw, reason in ((None,"missing"),(42,"not_text"),("PRIVATE\ud800","invalid_unicode"),
                            ("x"*4097,"input_too_large")):
            result = rule.parse(raw)
            self.assertEqual((result.reason,result.value),(reason,None))
            self.assertNotIn("PRIVATE",repr(result))
        self.assertEqual(bt.FormField.email_address(trim=True).parse(" "*4097 + "a@example.com").reason,
                         "input_too_large")

    def test_configuration_and_schema_snapshot(self):
        with self.assertRaises(TypeError):
            bt.FormField.email_address(trim=1)
        rule = bt.FormField.email_address(trim=True)
        schema = bt.FormSchema({"email":rule})
        object.__setattr__(rule, "_trim", False)
        self.assertEqual(schema.validate({"email":" a@EXAMPLE.COM "}).values,{"email":"a@example.com"})
        forged = bt.FormField.email_address()
        object.__setattr__(forged,"_minimum",1)
        with self.assertRaises(ValueError):
            bt.FormSchema({"email":forged})
        self.assertEqual(bt.FormResult[str](value=None,reason="invalid_email_address").reason,
                         "invalid_email_address")

    async def test_atomic_form_and_json_restore_require_canonical_address(self):
        schema = bt.FormSchema({"name":bt.FormField.text(), "email":bt.FormField.email_address(trim=True)})
        draft = bt.FormDraft(schema)
        bad = draft.submit_many({"name":"Synthetic","email":"PRIVATE"})
        self.assertEqual((bad.key,bad.reason,bad.field_reason,bad.draft),
                         ("email","invalid_input","invalid_email_address",None))
        self.assertEqual(draft.values,{})
        step = draft.submit_many({"email":" Ali@EXAMPLE.COM ","name":"Synthetic"})
        self.assertTrue(step.draft.complete)
        snapshot = json.loads(json.dumps(step.draft.values))
        restored = bt.FormDraft(schema,values=snapshot)
        self.assertEqual(restored.values,{"name":"Synthetic","email":"Ali@example.com"})
        for raw in ("Ali@EXAMPLE.COM"," Ali@example.com ","PRIVATE"):
            with self.assertRaises(ValueError):
                bt.FormDraft(schema,values={**snapshot,"email":raw})
        revised = restored.revise("email","Other@EXAMPLE.COM")
        self.assertEqual(revised.draft.values["email"],"Other@example.com")
        self.assertEqual(restored.values["email"],"Ali@example.com")
        self.assertEqual(restored.rewind("email").next_key,"email")
        state = bt.BoundState(bt.MemoryStateStore(),(-42,7))
        await state.set("collect",data={"form":revised.draft.values})
        self.assertEqual(bt.FormDraft(schema,values=(await state.get()).data["form"]).values["email"],
                         "Other@example.com")

    async def test_both_native_command_and_correlated_prompt_no_io(self):
        self.enterContext(block_external_network())
        def forbidden(request):
            self.fail("Local address spelling must not contact any provider")
        async with httpx.AsyncClient(transport=httpx.MockTransport(forbidden),trust_env=False) as http:
            for provider in ("bale","telegram"):
                bot = bt.Bot("42:SYNTHETIC" if provider=="telegram" else "SYNTHETIC",
                             platform=provider,http_client=http)
                app = bt.App(bot)
                named = bt.CommandOptions({"email":bt.FormField.email_address()},required=("email",))
                positional = bt.CommandArguments({"email":bt.FormField.email_address()},
                                                defaults={"email":"info@example.com"})
                seen = []
                @app.command("register")
                async def register(message):
                    r = named.parse(message.command_tokens())
                    seen.append((r.values,r.field_reason))
                for i,text in ((1,"/register --email=Ali@EXAMPLE.COM"),(2,"/register --email=bad")):
                    await app.dispatch({"update_id": i, "message":{
                        "message_id":i,"date":4,"text":text,"chat":{"id":-42,"type":"group"},
                        "from":{"id":7,"is_bot":False,"first_name":"Synthetic"}}})
                self.assertEqual(seen,[({"email":"Ali@example.com"},None),(None,"invalid_email_address")])
                self.assertEqual(positional.parse(bt.CommandTokens((),None)).values,{"email":"info@example.com"})
                self.assertEqual(positional.parse(bt.CommandTokens(("X@EXAMPLE.COM",),None)).values,
                                 {"email":"X@example.com"})
                with self.assertRaises(ValueError):
                    bt.CommandOptions({"email":bt.FormField.email_address()},defaults={"email":"X@EXAMPLE.COM"})
                draft = bt.FormDraft(bt.FormSchema({"email":bt.FormField.email_address(trim=True)}))
                original = {"message_id":8,"date":2,"chat":{"id":-42,"type":"group"},
                            "from":{"id":99,"is_bot":True,"first_name":"Bot"},"text":"Email?"}
                def reply(text,user=7):
                    return bt.Message.from_dict(bot,{"message_id":9,"date":3,
                        "chat":{"id":-42,"type":"group"},"from":{"id":user,"is_bot":False,"first_name":"Synthetic"},
                        "text":text,"reply_to_message":original})
                config={"bot":bot,"chat_id":-42,"prompt_id":8,"user_id":7}
                self.assertEqual(draft.submit_reply(reply("PRIVATE",user=90),**config).reason,"wrong_actor")
                bad=draft.submit_reply(reply("invalid"),**config)
                self.assertEqual((bad.reason,bad.field_reason,bad.draft),("invalid_input","invalid_email_address",None))
                self.assertEqual(draft.submit_reply(reply(" A@EXAMPLE.COM "),**config).draft.values,
                                 {"email":"A@example.com"})
