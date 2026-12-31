"""Native prompt-receipt binding for immutable caller-owned drafts."""
import copy
import json
import pickle
import unittest

import batoon as bt
import httpx
from test_offline_network import block_external_network


def prompt_body(*, message_id=8, chat_id=-42, thread=None, chat_type="group"):
    value={"message_id":message_id,"date":2,"chat":{"id":chat_id,"type":chat_type},
           "from":{"id":99,"is_bot":True,"first_name":"Synthetic"},"text":"Choose"}
    if thread is not None:
        value["message_thread_id"]=thread
    return value


def reply_message(bot, text, *, user=7, prompt=None, chat_id=-42, thread=None, chat_type="group"):
    body={"message_id":9,"date":3,"chat":{"id":chat_id,"type":chat_type},
          "from":{"id":user,"is_bot":False,"first_name":"Synthetic"},"text":text,
          "reply_to_message":prompt_body(thread=thread,chat_type=chat_type) if prompt is None else prompt}
    if thread is not None:
        body["message_thread_id"]=thread
    return bt.Message.from_dict(bot,body)


class FormDraftPromptBindingTests(unittest.IsolatedAsyncioTestCase):
    def make_draft(self):
        return bt.FormDraft(bt.FormSchema({"quantity":bt.FormField.integer(minimum=1,maximum=5),
                                           "email":bt.FormField.email_address(trim=True)}))

    def test_step_result_progress_and_unchanged_existing_submit_reply(self):
        for provider in ("bale","telegram"):
            bot=bt.Bot("42:SYNTHETIC" if provider=="telegram" else "SYNTHETIC",platform=provider)
            draft=self.make_draft()
            prompt=bt.Message.from_dict(bot,prompt_body())
            bound=draft.bind_prompt(prompt,user_id=7)
            config={"bot":bot,"chat_id":-42,"prompt_id":8,"user_id":7}
            for text in ("۳","invalid","6"):
                message=reply_message(bot,text)
                result=bound.submit(message)
                self.assertEqual(result,draft.submit_reply(message,**config))
            next_step=bound.submit(reply_message(bot,"۳"))
            self.assertEqual(next_step.key,"quantity")
            self.assertEqual(next_step.draft.values,{"quantity":3})
            self.assertEqual(next_step.draft.next_key,"email")
            self.assertEqual(draft.values,{})
            # This pure binding does not consume or mutate its captured draft.
            self.assertEqual(bound.submit(reply_message(bot,"۲")).draft.values,{"quantity":2})
            next_prompt=bt.Message.from_dict(bot,prompt_body(message_id=10))
            rebound=next_step.draft.bind_prompt(next_prompt,user_id=7)
            self.assertEqual(rebound.submit(reply_message(bot," A@EXAMPLE.COM ")).reason,"wrong_target")
            done=rebound.submit(reply_message(bot," A@EXAMPLE.COM ",prompt=prompt_body(message_id=10)))
            self.assertTrue(done.ok)
            self.assertTrue(done.draft.complete)
            self.assertEqual(done.draft.values,{"quantity":3,"email":"A@example.com"})
            with self.assertRaises(ValueError):
                done.draft.bind_prompt(next_prompt,user_id=7)

    def test_reported_scope_exact_topic_and_explicit_actor(self):
        for provider in ("bale","telegram"):
            bot=bt.Bot("42:SYNTHETIC" if provider=="telegram" else "SYNTHETIC",platform=provider)
            draft=self.make_draft()
            prompt=bt.Message.from_dict(bot,prompt_body())
            bound=draft.bind_prompt(prompt,user_id=7)
            for message,reason in (
                (reply_message(bot,"2",user=8),"wrong_actor"),
                (reply_message(bot,"2",prompt=prompt_body(message_id=10)),"wrong_target"),
                (reply_message(bot,"2",chat_id=-43,prompt=prompt_body(chat_id=-43)),"wrong_target"),
                (reply_message(bot,"2",thread=4),"wrong_target"),
            ):
                result=bound.submit(message)
                self.assertEqual((result.reason,result.key,result.draft),(reason,"quantity",None))
            # Old API None is intentionally a wildcard, unchanged.
            self.assertTrue(draft.submit_reply(reply_message(bot,"2",thread=4),
                bot=bot,chat_id=-42,prompt_id=8,user_id=7).ok)
            topic_prompt=bt.Message.from_dict(bot,prompt_body(thread=4))
            exact=draft.bind_prompt(topic_prompt,user_id=7)
            self.assertTrue(exact.submit(reply_message(bot,"2",thread=4)).ok)
            self.assertEqual(exact.submit(reply_message(bot,"2",thread=5)).reason,"wrong_target")
            # Exact prompt metadata is captured, rather than retained raw dict.
            topic_prompt.raw["message_id"]=10
            self.assertTrue(exact.submit(reply_message(bot,"2",thread=4)).ok)
            self.assertEqual(bound.submit(reply_message(bot,"PRIVATE")).field_reason,"invalid_integer")
            self.assertNotIn("PRIVATE",repr(bound))
            with self.assertRaises(TypeError):
                draft.bind_prompt(prompt,user_id=True)
            with self.assertRaises(TypeError):
                draft.bind_prompt(None,user_id=7)
            self.assertIs(copy.copy(bound),bound)
            self.assertIs(copy.deepcopy(bound),bound)
            with self.assertRaises(TypeError):
                pickle.dumps(bound)
            with self.assertRaises(TypeError):
                bt.FormDraftPromptBinding()

    def test_existing_canonical_draft_budget_applies(self):
        bot=bt.Bot("42:SYNTHETIC",platform="telegram")
        rule=bt.FormField.text()
        fields={f"k{i}":rule for i in range(8)}
        schema=bt.FormSchema(fields)
        giant="😀"*4096
        draft=bt.FormDraft(schema,values={f"k{i}":giant for i in range(7)})
        binding=draft.bind_prompt(bt.Message.from_dict(bot,prompt_body()),user_id=7)
        result=binding.submit(reply_message(bot,giant))
        self.assertEqual((result.reason,result.key,result.draft),("draft_too_large","k7",None))
        self.assertEqual(draft.next_key,"k7")
        self.assertTrue(binding.submit(reply_message(bot,"x")).draft.complete)

    async def test_actual_mocked_prompt_receipts_and_native_reply_dispatch_both_providers(self):
        self.enterContext(block_external_network())
        calls=[]
        def respond(request):
            method=request.url.path.rsplit("/",1)[-1]
            calls.append((method,json.loads(request.content)))
            if method=="sendMessage":
                return httpx.Response(200,json={"ok":True,"result":prompt_body(message_id=7+len(calls))})
            self.fail("Unexpected provider operation")
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond),trust_env=False) as http:
            for provider in ("bale","telegram"):
                calls.clear()
                bot=bt.Bot("42:SYNTHETIC" if provider=="telegram" else "SYNTHETIC",
                           platform=provider,http_client=http)
                app=bt.App(bot)
                draft=self.make_draft()
                state=app.state_for_ids(-42,7)
                await state.set("collect",data={"values":draft.values})
                sent=await bot.send_text(-42,"Quantity?")
                binding=draft.bind_prompt(sent,user_id=7)
                rejected=[]
                @app.on_message(bt.filters.text)
                async def collect(message):
                    nonlocal draft,binding
                    result=binding.submit(message)
                    if not result.ok:
                        rejected.append(result.reason)
                        return
                    # Application owns persistence and progression, not the binding.
                    draft=result.draft
                    if draft.complete:
                        await state.transition("collect","done",data={"values":draft.values})
                    else:
                        await state.set("collect",data={"values":draft.values})
                        next_prompt=await bot.send_text(-42,"Email?")
                        binding=draft.bind_prompt(next_prompt,user_id=7)
                for n,text,pid in ((1,"bad",8),(2,"۳",8),(3," A@EXAMPLE.COM ",8),
                                   (4," A@EXAMPLE.COM ",9)):
                    await app.dispatch({"update_id":n,"message":{"message_id":20+n,"date":3,"text":text,
                        "chat":{"id":-42,"type":"group"},"from":{"id":7,"is_bot":False,"first_name":"Synthetic"},
                        "reply_to_message":prompt_body(message_id=pid)}})
                record=await state.get()
                self.assertEqual(record.state,"done")
                self.assertEqual(record.data,{"values":{"quantity":3,"email":"A@example.com"}})
                self.assertEqual(rejected,["invalid_input","wrong_target"])
                self.assertEqual([method for method,_ in calls],["sendMessage","sendMessage"])
