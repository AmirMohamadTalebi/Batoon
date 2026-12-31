"""Minute-resolution local clock input, without timezone/calendar inference."""
import json
import unittest

import batoon as bt
import httpx
from test_offline_network import block_external_network


class FormClockTimeTests(unittest.IsolatedAsyncioTestCase):
    async def test_all_minutes_and_unicode_decimal_normalization(self):
        field = bt.FormField.clock_time()
        scripts = ["0123456789","۰۱۲۳۴۵۶۷۸۹","٠١٢٣٤٥٦٧٨٩","０１２３４５６７８９","०१२३४५६७८९"]
        for hours in range(24):
            for minutes in range(60):
                expected = f"{hours:02d}:{minutes:02d}"
                for digits in scripts:
                    raw = expected.translate(str.maketrans("0123456789",digits))
                    result = field.parse(raw)
                    self.assertTrue(result.ok)
                    self.assertEqual(result.value,expected)
                    self.assertIs(type(result.value),str)
        self.assertEqual(field.parse("۲٣:۵９").value,"23:59")
        self.assertEqual(field.parse("𝟘𝟡:𝟛𝟘").value,"09:30")

    async def test_time_grammar_precedence_and_bounds(self):
        field=bt.FormField.clock_time()
        for raw in ("24:00","00:60","99:99","-1:00","9:00","09:0","09:000",
                    "0900","09：00","09/00","09∶00","9:00 AM","09:00:00","09:00Z",
                    "09:00+03:30","2027-01-01T09:00","09:00 "," 09:00","09: 00","²9:00","09:⓪0",""):
            with self.subTest(raw=raw):
                result=field.parse(raw)
                self.assertEqual((result.reason,result.value),("invalid_time",None))
        for raw,reason in ((None,"missing"),(900,"not_text"),("x"*4097,"input_too_large"),
                           ("PRIVATE\ud800","invalid_unicode")):
            result=field.parse(raw)
            self.assertEqual((result.reason,result.value),(reason,None))
            self.assertNotIn("PRIVATE",repr(result))
        bounded=bt.FormField.clock_time(minimum="۰۹:۱۵",maximum="17:45",trim=True)
        for raw,canonical in ((" ۰۹:۱۵ ","09:15"),("\u2003۱۷:۴۵\t","17:45"),("12:30","12:30")):
            self.assertEqual(bounded.parse(raw).value,canonical)
        for raw in ("09:14","17:46","00:00","23:59"):
            self.assertEqual(bounded.parse(raw).reason,"out_of_range")
        self.assertEqual(bounded.parse("99:99").reason,"invalid_time")
        self.assertEqual(bt.FormField.clock_time(minimum="12:00").parse("23:59").value,"23:59")
        self.assertEqual(bt.FormField.clock_time(maximum="12:00").parse("00:00").value,"00:00")
        singleton=bt.FormField.clock_time(minimum="00:00",maximum="۰۰:۰۰")
        self.assertEqual(singleton.parse("۰۰:۰۰").value,"00:00")
        self.assertEqual(singleton.parse("00:01").reason,"out_of_range")

    async def test_developer_config_and_detached_schema_validation(self):
        class CustomText(str):
            pass
        for kwargs,error in (({"minimum":900},TypeError),({"maximum":False},TypeError),
                             ({"minimum":CustomText("09:00")},TypeError),({"trim":1},TypeError),
                             ({"minimum":"22:00","maximum":"02:00"},ValueError),
                             ({"minimum":"24:00"},ValueError),({"maximum":"9:00"},ValueError),
                             ({"minimum":" 09:00","trim":True},ValueError),
                             ({"maximum":"PRIVATE\ud800"},ValueError)):
            with self.assertRaises(error) as caught:
                bt.FormField.clock_time(**kwargs)
            self.assertNotIn("PRIVATE",str(caught.exception))
        rule=bt.FormField.clock_time(minimum="09:00",maximum="17:00")
        schema=bt.FormSchema({"at":rule})
        object.__setattr__(rule,"_minimum",0)
        self.assertEqual(schema.validate({"at":"08:59"}).issues[0].reason,"out_of_range")
        self.assertEqual(schema.validate({"at":"۱۲:۳۰"}).values,{"at":"12:30"})
        self.assertEqual(schema.validate_partial({"at":"24:00"}).issues[0].reason,"invalid_time")
        for field,value in (("_minimum",True),("_maximum",1440),("_minimum",-1),
                            ("_maximum",0),("_scale",1),("_persian_letters",True),("_choices",("x",))):
            malformed=bt.FormField.clock_time(minimum="09:00",maximum="17:00")
            object.__setattr__(malformed,field,value)
            with self.assertRaises(ValueError):
                bt.FormSchema({"at":malformed})
        self.assertEqual(bt.FormResult[str](value=None,reason="invalid_time").reason,"invalid_time")

    async def test_atomic_draft_restore_revise_and_explicit_persistence(self):
        schema=bt.FormSchema({"city":bt.FormField.text(),"day":bt.FormField.iso_date(),
                              "at":bt.FormField.clock_time(minimum="09:00",maximum="17:00")})
        initial=bt.FormDraft(schema).submit("تهران").draft
        failed=initial.submit_many({"day":"۲۰۲۷-۰۱-۰۲","at":"25:00"})
        self.assertEqual((failed.key,failed.reason,failed.field_reason,failed.draft),
                         ("at","invalid_input","invalid_time",None))
        self.assertEqual(initial.values,{"city":"تهران"})
        step=initial.submit_many({"at":"۰۹:۳۰","day":"۲۰۲۷-۰۱-۰۲"})
        self.assertTrue(step.ok)
        self.assertTrue(step.draft.complete)
        snapshot=json.loads(json.dumps(step.draft.values))
        restored=bt.FormDraft(schema,values=snapshot)
        self.assertEqual(restored.values,{"city":"تهران","day":"2027-01-02","at":"09:30"})
        for value in ("۰۹:۳۰","25:00","08:59"):
            with self.assertRaises(ValueError):
                bt.FormDraft(schema,values={**snapshot,"at":value})
        revised=restored.revise("at","۱۷:۰۰")
        self.assertTrue(revised.ok)
        self.assertEqual(revised.draft.values["at"],"17:00")
        self.assertEqual(restored.values["at"],"09:30")
        self.assertEqual(restored.rewind("at").next_key,"at")
        state=bt.BoundState(bt.MemoryStateStore(),(-42,7))
        await state.set("collect",data={"form":initial.values})
        self.assertEqual((await state.get()).data["form"],{"city":"تهران"})
        self.assertTrue(await state.transition("collect","review",data={"form":revised.draft.values}))
        self.assertEqual(bt.FormDraft(schema,values=(await state.get()).data["form"]).values["at"],"17:00")

    async def test_actual_command_and_prompt_reply_in_both_providers_without_network(self):
        self.enterContext(block_external_network())
        def denied(request):
            self.fail("Local clock input must not contact provider")
        async with httpx.AsyncClient(transport=httpx.MockTransport(denied),trust_env=False) as http:
            for provider in ("bale","telegram"):
                bot=bt.Bot("42:SYNTHETIC_CLOCK" if provider=="telegram" else "SYNTHETIC_CLOCK",
                           platform=provider,http_client=http)
                app=bt.App(bot)
                named=bt.CommandOptions({"at":bt.FormField.clock_time(minimum="09:00",maximum="17:00")},
                                        required=("at",))
                args=bt.CommandArguments({"at":bt.FormField.clock_time()},defaults={"at":"09:00"})
                seen=[]

                @app.command("book")
                async def book(message):
                    result=named.parse(message.command_tokens())
                    seen.append((result.values,result.field_reason))

                for i,text in ((1,"/book --at=۰۹:۳۰"),(2,"/book --at=99:00")):
                    await app.dispatch({"update_id":i,"message":{
                        "message_id":i,"date":4,"text":text,"chat":{"id":-42,"type":"group"},
                        "from":{"id":7,"is_bot":False,"first_name":"Synthetic"},
                    }})
                self.assertEqual(seen,[({"at":"09:30"},None),(None,"invalid_time")])
                self.assertEqual(args.parse(bt.CommandTokens((),None)).values,{"at":"09:00"})
                self.assertEqual(args.parse(bt.CommandTokens(("۲۳:۵۹",),None)).values,{"at":"23:59"})
                with self.assertRaises(ValueError):
                    bt.CommandArguments({"at":bt.FormField.clock_time()},defaults={"at":"۰۹:۰۰"})

                draft=bt.FormDraft(bt.FormSchema({"at":bt.FormField.clock_time()}))
                original={"message_id":8,"date":2,"chat":{"id":-42,"type":"group"},
                          "from":{"id":99,"is_bot":True,"first_name":"Bot"},"text":"Choose time"}
                def reply(text,user=7):
                    return bt.Message.from_dict(bot,{
                        "message_id":9,"date":3,"chat":{"id":-42,"type":"group"},
                        "from":{"id":user,"is_bot":False,"first_name":"Synthetic"},
                        "text":text,"reply_to_message":original,
                    })
                config={"bot":bot,"chat_id":-42,"prompt_id":8,"user_id":7}
                self.assertEqual(draft.submit_reply(reply("PRIVATE",user=90),**config).reason,"wrong_actor")
                bad=draft.submit_reply(reply("24:00"),**config)
                self.assertEqual((bad.reason,bad.field_reason,bad.draft),("invalid_input","invalid_time",None))
                good=draft.submit_reply(reply("۱۲:۱۵"),**config)
                self.assertTrue(good.ok)
                self.assertEqual(good.draft.values,{"at":"12:15"})
