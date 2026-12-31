"""Atomic corrections to already-filled native form answers."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import batoon as bt
import httpx
from test_offline_network import block_external_network


class ReviseManyTests(unittest.TestCase):
    def schema(self):
        return bt.FormSchema({
            "category": bt.FormField.choice(("یک", "دو"), persian_letters=True),
            "quantity": bt.FormField.integer(minimum=1, maximum=9),
            "date": bt.FormField.iso_date(),
            "amount": bt.FormField.fixed_decimal(scale=2,minimum="0",maximum="99"),
            "note": bt.FormField.text(trim=True),
        })

    def test_schema_order_native_parsing_and_immutable_filled_prefix(self):
        plan=self.schema()
        old=bt.FormDraft(plan,values={"category":"یک","quantity":2,"date":"2027-01-01","amount":"1.00"})
        original_parse=bt.FormField.parse
        calls=[]
        def record(rule, raw):
            calls.append(raw)
            return original_parse(rule, raw)
        changes={"amount":"۲.۵","date":"۲۰۲۷-۰۱-۰۲","quantity":"۳","category":"دو"}
        with patch.object(bt.FormField,"parse",record):
            step=old.revise_many(changes)
        self.assertEqual(calls, ["دو","۳","۲۰۲۷-۰۱-۰۲","۲.۵"])
        self.assertEqual((step.ok,step.key,step.reason,step.field_reason),(True,None,None,None))
        changes.clear()
        expected={"category":"دو","quantity":3,"date":"2027-01-02","amount":"2.50"}
        self.assertEqual(step.draft.values,expected)
        self.assertEqual(list(step.draft.values),list(expected))
        self.assertEqual(step.draft.next_key,"note")
        self.assertEqual(old.values,{"category":"یک","quantity":2,"date":"2027-01-01","amount":"1.00"})
        self.assertEqual(old.next_key,"note")
        restored=bt.FormDraft(plan,values=json.loads(json.dumps(step.draft.values)))
        self.assertEqual(restored.values,expected)
        self.assertTrue(restored.submit(" done ").draft.complete)

    def test_first_invalid_field_whole_rejection_and_no_partial_answer_leak(self):
        plan=self.schema()
        old=bt.FormDraft(plan,values={"category":"یک","quantity":2,"date":"2027-01-01","amount":"1.00"})
        before=old.values
        original_parse=bt.FormField.parse
        calls=[]
        def record(rule,raw):
            calls.append(raw)
            return original_parse(rule,raw)
        with patch.object(bt.FormField,"parse",record):
            rejected=old.revise_many({"amount":"PRIVATE-not-valid","quantity":"99","category":"دو"})
        self.assertEqual(calls,["دو","99"])
        self.assertEqual((rejected.ok,rejected.draft,rejected.key,rejected.reason,rejected.field_reason),
                         (False,None,"quantity","invalid_input","out_of_range"))
        self.assertNotIn("PRIVATE",repr(rejected))
        self.assertEqual(old.values,before)
        self.assertEqual(old.revise_many({"date":None}).field_reason,"missing")
        self.assertEqual(old.revise_many({"quantity":3}).field_reason,"not_text")

    def test_final_budget_can_redistribute_without_intermediate_failure(self):
        plan=bt.FormSchema({str(i):bt.FormField.text() for i in range(8)})
        full="😀"*4096
        draft=bt.FormDraft(plan,values={**{str(i):full for i in range(7)},"7":"short"})
        self.assertEqual(draft.revise("7",full).reason,"draft_too_large")
        # Final fit even though an expansion submitted first would fail alone.
        result=draft.revise_many({"7":full,"0":"short"})
        self.assertTrue(result.ok)
        self.assertTrue(result.draft.complete)
        self.assertEqual(result.draft.values,{"0":"short",**{str(i):full for i in range(1,8)}})
        self.assertEqual(bt.FormDraft(plan,values=result.draft.values).values,result.draft.values)
        # A whole-draft budget failure is not blamed on one arbitrary field.
        over=result.draft.revise_many({"0":full,"1":full})
        self.assertEqual((over.draft,over.key,over.reason,over.field_reason),(None,None,"draft_too_large",None))
        self.assertEqual(result.draft.values["0"],"short")
        self.assertEqual(draft.values["7"],"short")

    def test_unknown_unfilled_and_non_plain_keys_rejected_before_parsing(self):
        class HostileDict(dict):
            def items(self):
                raise AssertionError("must not read custom dictionary")
        class HostileKey(str):
            armed=False
            def __hash__(self):
                if self.armed:
                    raise AssertionError("must not hash custom key")
                return str.__hash__(self)
            def __eq__(self,other):
                if self.armed:
                    raise AssertionError("must not compare custom key")
                return str.__eq__(self,other)
        plan=self.schema()
        old=bt.FormDraft(plan,values={"category":"یک","quantity":2})
        hostile=HostileKey("date")
        fake_mapping={hostile:"new","quantity":"3"}
        hostile.armed=True
        with patch.object(bt.FormField,"parse",side_effect=AssertionError("invalid keys must precede any validation")):
            for changes,error in ((None,TypeError),([("quantity","3")],TypeError),
                                  (HostileDict({"quantity":"3"}),TypeError),
                                  ({},ValueError),({"note":"new"},ValueError),
                                  ({"quantity":"3","date":"2027-01-02"},ValueError),
                                  ({"PRIVATE":"new"},ValueError),({"quantity":"3",True:"x"},TypeError),
                                  ({"PRIVATE\ud800":"new"},ValueError),(fake_mapping,TypeError)):
                with self.assertRaises(error) as caught:
                    old.revise_many(changes)
                self.assertNotIn("PRIVATE",str(caught.exception))
        self.assertEqual(old.values,{"category":"یک","quantity":2})

        # Key identity is exact, including distinct Unicode spellings.
        exact=bt.FormSchema({"é":bt.FormField.text(),"e\u0301":bt.FormField.text()})
        draft=bt.FormDraft(exact,values={"é":"one","e\u0301":"two"})
        self.assertEqual(draft.revise_many({"e\u0301":"new2","é":"new1"}).draft.values,
                         {"é":"new1","e\u0301":"new2"})


class ReviseManyProviderTests(unittest.IsolatedAsyncioTestCase):
    async def test_native_command_drives_atomic_correction_and_explicit_sqlite_save(self):
        self.enterContext(block_external_network())
        def forbidden(request):
            self.fail("Local corrections must not make provider requests")
        async with httpx.AsyncClient(transport=httpx.MockTransport(forbidden),trust_env=False) as http:
            for provider in ("bale","telegram"):
                bot=bt.Bot("SYNTHETIC_DRAFT_TOKEN",platform=provider,http_client=http)
                app=bt.App(bot)
                plan=bt.FormSchema({"city":bt.FormField.text(),"quantity":bt.FormField.integer(minimum=1,maximum=9),
                                    "date":bt.FormField.iso_date(),"note":bt.FormField.text()})
                with tempfile.TemporaryDirectory() as folder:
                    path=Path(folder)/"state.db"
                    bound=bt.BoundState(bt.SQLiteStateStore(path,project_key="revise-"+provider),(-42,8))
                    before={"city":"تهران","quantity":2,"date":"2027-01-01","note":"preserved"}
                    await bound.set("review",data={"form":before})
                    outcomes=[]
                    @app.command("revise")
                    async def revise(message):
                        state=await bound.get()
                        old=bt.FormDraft(plan,values=state.data["form"])
                        tokens=message.command_tokens()
                        self.assertTrue(tokens.ok)
                        step=old.revise_many(dict(zip(("quantity","date"),tokens.tokens,strict=True)))
                        outcomes.append(step.ok)
                        unchanged=await bound.get()
                        self.assertEqual(unchanged.data["form"],before)
                        if step.ok:
                            await bound.transition("review","reviewed",data={"form":step.draft.values})
                    for update_id,text in ((1,"/revise 99 ۲۰۲۷-۰۱-۰۳"),(2,"/revise ۳ ۲۰۲۷-۰۱-۰۳")):
                        await app.dispatch({"update_id":update_id,"message":{
                            "message_id":update_id,"date":4,"text":text,"chat":{"id":-42,"type":"group"},
                            "from":{"id":8,"is_bot":False,"first_name":"Synthetic"},
                        }})
                    self.assertEqual(outcomes,[False,True])
                    reopened=bt.BoundState(bt.SQLiteStateStore(path,project_key="revise-"+provider),(-42,8))
                    state=await reopened.get()
                    self.assertEqual(state.state,"reviewed")
                    self.assertEqual(bt.FormDraft(plan,values=state.data["form"]).values,
                                     {"city":"تهران","quantity":3,"date":"2027-01-03","note":"preserved"})
