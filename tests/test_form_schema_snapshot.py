"""Strict JSON configuration snapshots for dynamic forms; no hidden storage."""
import copy
import json
import unittest
from unittest.mock import patch

import batoon as bt
import httpx
from test_offline_network import block_external_network


def schema():
    return bt.FormSchema({
        "name": bt.FormField.text(min_length=0, max_length=24, trim=True),
        "quantity": bt.FormField.integer(minimum=-3, maximum=10, trim=True),
        "color": bt.FormField.choice(("قرمز","یک"), persian_letters=True, trim=True),
        "date": bt.FormField.iso_date(minimum="2027-01-01", maximum="2027-02-01", trim=True),
        "time": bt.FormField.clock_time(minimum="09:00", maximum="17:00", trim=True),
        "cost": bt.FormField.fixed_decimal(scale=2, minimum="-1.20", maximum="900.00", trim=True),
        "phone": bt.FormField.phone_number(min_digits=3, max_digits=16),
        "email": bt.FormField.email_address(trim=True),
    })


def raw():
    return {"name":" Synthetic ", "quantity":"-۲", "color":" يك ", "date":" ۲۰۲۷-۰۱-۰۲ ",
            "time":"۱۲:۳۰", "cost":"۲.۳", "phone":"+۰۱-۲", "email":" A@EXAMPLE.COM "}


def expected():
    return {"name":"Synthetic","quantity":-2,"color":"یک","date":"2027-01-02",
            "time":"12:30","cost":"2.30","phone":"+012","email":"A@example.com"}


class FormSchemaSnapshotTests(unittest.IsolatedAsyncioTestCase):
    def test_every_supported_kind_closed_canonical_roundtrip(self):
        original = schema()
        wire = original.to_dict()
        self.assertEqual(wire, {"schema_version":1,"fields":[
            {"key":"name","kind":"text","min_length":0,"max_length":24,"trim":True},
            {"key":"quantity","kind":"integer","minimum":-3,"maximum":10,"trim":True},
            {"key":"color","kind":"choice","choices":["قرمز","یک"],"trim":True,"persian_letters":True},
            {"key":"date","kind":"iso_date","minimum":"2027-01-01","maximum":"2027-02-01","trim":True},
            {"key":"time","kind":"clock_time","minimum":"09:00","maximum":"17:00","trim":True},
            {"key":"cost","kind":"fixed_decimal","scale":2,"minimum":"-1.20","maximum":"900.00","trim":True},
            {"key":"phone","kind":"phone_number","min_digits":3,"max_digits":16},
            {"key":"email","kind":"email_address","trim":True},
        ]})
        restored = bt.FormSchema.from_dict(json.loads(json.dumps(wire)))
        self.assertEqual(restored, original)
        self.assertEqual(restored.to_dict(), wire)
        self.assertEqual(restored.validate(raw()).values, expected())
        self.assertEqual(list(restored.validate(raw()).values), list(expected()))
        self.assertEqual(restored.validate_partial({"quantity":"-۳"}).values,{"quantity":-3})
        self.assertEqual(restored.validate({"quantity":"11"}).issues,original.validate({"quantity":"11"}).issues)
        for key, value in (("name","x"*25),("quantity","11"),("color","orange"),("date","2027-02-02"),
                           ("time","18:00"),("cost","900.01"),("phone","12"),("email","malformed")):
            invalid = {**raw(),key:value}
            self.assertEqual(restored.validate(invalid), original.validate(invalid))
        self.assertEqual(bt.FormDraft(restored).next_key,"name")
        wire["fields"][2]["choices"].clear()
        wire["fields"][0]["trim"]=False
        wire["fields"].clear()
        self.assertEqual(restored, original)
        self.assertEqual(restored.validate(raw()).values, expected())

    def test_defaults_full_boundaries_and_subclass(self):
        rules = bt.FormSchema({
            "text":bt.FormField.text(), "color":bt.FormField.choice(("", "a")),
            "integer":bt.FormField.integer(minimum=-(10**64-1),maximum=10**64-1),
            "date":bt.FormField.iso_date(), "time":bt.FormField.clock_time(),
            "cost":bt.FormField.fixed_decimal(scale=6,minimum="-10",maximum="10"),
            "phone":bt.FormField.phone_number(), "email":bt.FormField.email_address(),
        })
        class CustomSchema(bt.FormSchema):
            pass
        restored = CustomSchema.from_dict(rules.to_dict())
        self.assertIsInstance(restored,CustomSchema)
        self.assertEqual(restored.to_dict(),rules.to_dict())
        self.assertTrue(restored.validate({"text":"x","color":"","integer":str(10**64-1),
            "date":"9999-12-31","time":"23:59","cost":"10","phone":"1","email":"a@example.com"}).ok)
        self.assertEqual(bt.FormSchema.from_dict(rules.to_dict()), rules)

    def test_closed_shape_rejects_malformed_configs_and_unknown_fields(self):
        base = schema().to_dict()
        class CustomDict(dict):
            pass
        class CustomList(list):
            pass
        class CustomStr(str):
            pass
        for payload,error in (
            (None,TypeError),([],TypeError),(CustomDict(base),TypeError),
            ({},ValueError),({**base,"unknown":"PRIVATE"},ValueError),
            ({**base,"schema_version":True},TypeError),({**base,"schema_version":2},ValueError),
            ({**base,"fields":tuple(base["fields"])},TypeError),
            ({**base,"fields":CustomList(base["fields"])},TypeError),
            ({**base,"fields":[]},ValueError),
            ({**base,"fields":[base["fields"][0]]*33},ValueError),
            ({**base,"fields":[CustomDict(base["fields"][0])]},TypeError),
        ):
            with self.subTest(payload=type(payload)), self.assertRaises(error) as caught:
                bt.FormSchema.from_dict(payload)
            self.assertNotIn("PRIVATE",str(caught.exception))
        for index,patch_fields,error in (
            (0,{"key":CustomStr("name")},TypeError),
            (0,{"key":1},TypeError),(0,{"key":" "},ValueError),
            (0,{"key":"x"*129},ValueError),(0,{"kind":"PRIVATE"},ValueError),
            (0,{"kind":True},TypeError),(0,{"min_length":True},TypeError),
            (0,{"max_length":4097},ValueError),(0,{"trim":1},TypeError),
            (0,{"unknown":"PRIVATE"},ValueError),(0,{"key":"quantity"},ValueError),
            (1,{"minimum":11},ValueError),(1,{"maximum":10**65},ValueError),
            (2,{"choices":("a","b")},TypeError),(2,{"choices":CustomList(["a"])},TypeError),
            (2,{"choices":["a","a"]},ValueError),(2,{"choices":["یک","يك"]},ValueError),
            (2,{"choices":["x"*4097]},ValueError),(2,{"choices":[None]},TypeError),
            (2,{"choices":["PRIVATE\ud800"]},ValueError),(2,{"choices":[]},ValueError),
            (2,{"choices":["x"]*129},ValueError),(2,{"persian_letters":1},TypeError),
            (3,{"minimum":"2027-02-30"},ValueError),(3,{"minimum":"۲۰۲۷-۰۱-۰۱"},ValueError),
            (3,{"maximum":None},TypeError),(4,{"minimum":"9:00"},ValueError),
            (4,{"maximum":"24:00"},ValueError),(5,{"scale":7},ValueError),
            (5,{"maximum":"900"},ValueError),(5,{"maximum":"PRIVATE"},ValueError),
            (6,{"min_digits":0},ValueError),(6,{"max_digits":33},ValueError),
            (6,{"trim":False},ValueError),(7,{"trim":False,"callback":"PRIVATE"},ValueError),
        ):
            wire=copy.deepcopy(base)
            wire["fields"][index].update(patch_fields)
            with self.subTest(index=index,fields=list(patch_fields)),self.assertRaises(error) as caught:
                bt.FormSchema.from_dict(wire)
            self.assertNotIn("PRIVATE",str(caught.exception))
        for index,key in ((0,"trim"),(1,"minimum"),(2,"choices"),(3,"maximum"),(4,"minimum"),
                          (5,"scale"),(6,"min_digits"),(7,"trim")):
            wire=copy.deepcopy(base)
            del wire["fields"][index][key]
            with self.assertRaises(ValueError):
                bt.FormSchema.from_dict(wire)

    def test_aggregate_configuration_budget_bounded_before_second_rule_construction(self):
        # Individually valid rule choice texts; combined configuration exceeds
        # the existing 512KiB schema budget.
        choices = ["😀"*4095 + chr(65+i) for i in range(20)]
        first = {"key":"one","kind":"choice","choices":choices,"trim":False,"persian_letters":False}
        second = {**first,"key":"two"}
        calls=[]
        original=bt.FormField.choice
        def measured(*args,**kwargs):
            calls.append(1)
            return original(*args,**kwargs)
        with patch.object(bt.FormField,"choice",side_effect=measured):
            with self.assertRaises(ValueError):
                bt.FormSchema.from_dict({"schema_version":1,"fields":[first,second]})
        self.assertLessEqual(len(calls),1)

    async def test_saved_dynamic_schema_and_draft_resume_both_mock_providers(self):
        self.enterContext(block_external_network())
        def denied(request):
            self.fail("Form validation must not contact a provider")
        async with httpx.AsyncClient(transport=httpx.MockTransport(denied),trust_env=False) as http:
            for provider in ("bale","telegram"):
                bot=bt.Bot("42:SYNTHETIC" if provider=="telegram" else "SYNTHETIC",platform=provider,http_client=http)
                app=bt.App(bot)
                field_schema=bt.FormSchema({"name":bt.FormField.text(trim=True),
                                          "email":bt.FormField.email_address(trim=True)})
                saved=bt.FormDraft(field_schema).submit(" Synthetic ").draft
                state=app.state_for_ids(-42,7)
                await state.set("collect",data={"schema":field_schema.to_dict(),"form":saved.values})
                @app.command("register")
                async def register(message):
                    if message.sender_id!=7 or message.chat_id!=-42:
                        return
                    bound=app.state_for(message)
                    record=await bound.get()
                    if record is None or record.state!="collect":
                        return
                    restored=bt.FormSchema.from_dict(record.data["schema"])
                    draft=bt.FormDraft(restored,values=record.data["form"])
                    args=message.command_tokens()
                    if args.tokens is None or len(args.tokens)!=1:
                        return
                    result=draft.submit(args.tokens[0])
                    if result.ok and result.draft.complete:
                        await bound.transition("collect","done",data={"form":result.draft.values})
                for i,text in ((1,"/register invalid"),(2,"/register A@EXAMPLE.COM")):
                    await app.dispatch({"update_id":i,"message":{"message_id":i,"date":1,"text":text,
                        "chat":{"id":-42,"type":"group"},"from":{"id":7,"is_bot":False,"first_name":"Synthetic"}}})
                self.assertEqual((await state.get()).data,{"form":{"name":"Synthetic","email":"A@example.com"}})
