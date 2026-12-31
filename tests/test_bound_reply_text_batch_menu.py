"""Native and restored reply plans with an optional final inline keyboard."""
import json
import unittest

import batoon as bt
import httpx
from test_offline_network import block_external_network


class BoundReplyTextBatchMenuTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(block_external_network())
        self.calls = []
        self.fail_at = None

        async def respond(request):
            self.assertEqual(request.url.path.rsplit("/", 1)[-1], "sendMessage")
            body = json.loads(await request.aread())
            self.calls.append(body)
            number = len(self.calls)
            if number == self.fail_at:
                return httpx.Response(400, json={"ok":False,"description":"synthetic rejected"})
            result = {"message_id": 100 + number, "date": 2,
                      "chat": {"id": body["chat_id"], "type":"supergroup"}}
            if "message_thread_id" in body:
                result["message_thread_id"] = body["message_thread_id"]
            return httpx.Response(200, json={"ok":True,"result":result})

        http = httpx.AsyncClient(transport=httpx.MockTransport(respond), trust_env=False)
        self.addAsyncCleanup(http.aclose)
        self.bots = (
            bt.Bot("SYNTHETIC_BALE", http_client=http),
            bt.Bot("42:SYNTHETIC_TELEGRAM", platform="telegram", http_client=http),
        )

    @staticmethod
    def raw(*, topic=None):
        data = {"message_id":8, "date":2, "chat":{"id":-42,"type":"supergroup"},
                "from":{"id":9,"is_bot":False,"first_name":"Synthetic"}, "text":"/book"}
        if topic is not None:
            data["message_thread_id"] = topic
        return data

    @staticmethod
    def expected(bot, text, topic, keyboard=None):
        result = {"chat_id": -42, "text":text}
        if bot.platform == "telegram":
            result["reply_parameters"] = {"message_id": 8}
        else:
            result["reply_to_message_id"] = 8
        if topic is not None:
            result["message_thread_id"] = topic
        if keyboard is not None:
            result["reply_markup"] = keyboard
        return result

    async def test_actual_handler_prepares_then_explicit_send_and_snapshots_keyboard_and_target(self):
        for bot in self.bots:
            for topic in (None, 3):
                self.calls.clear()
                app = bt.App(bot)
                plans = []
                incoming = self.raw(topic=topic)
                button = bt.InlineButton.callback("ادامه", "next")
                keyboard = bt.InlineKeyboard().row(button)
                original = keyboard.to_dict()

                @app.command("book")
                async def book(message):
                    plans.append(message.prepare_reply_text_batch(
                        "سلام😀", max_chars=2, max_utf8_bytes=8,
                        max_utf16_units=2, final_inline_keyboard=keyboard,
                    ))

                await app.dispatch({"update_id":1,"message":incoming})
                self.assertEqual(len(plans),1)
                plan = plans[0]
                self.assertEqual(plan.progress, bt.TextSendProgress("idle",3,0,0))
                self.assertEqual(self.calls, [])
                # A local caller's later edits must not change the batch.
                incoming["message_id"] = 99
                incoming["chat"]["id"] = -100
                object.__setattr__(button, "callback_data", "changed")
                keyboard.row(bt.InlineButton.callback("Changed", "changed"))
                receipts = await plan.send()
                self.assertEqual(self.calls, [
                    self.expected(bot,"سل",topic),
                    self.expected(bot,"ام",topic),
                    self.expected(bot,"😀",topic,original),
                ])
                self.assertEqual([r.message_id for r in receipts],[101,102,103])

    async def test_restored_handle_and_incoming_share_exact_native_plan_and_default_behavior(self):
        for bot in self.bots:
            original = bt.MessageHandle.from_message(bt.Message.from_dict(bot,self.raw(topic=7)))
            saved = bt.MessageHandle.from_dict(bot,json.loads(json.dumps(original.to_dict())))
            keyboard = bt.InlineKeyboard().row(bt.InlineButton.callback("OK","yes"))
            for target in (saved, bt.Message.from_dict(bot,self.raw(topic=7))):
                for final in (None, keyboard):
                    self.calls.clear()
                    plan = target.prepare_reply_text_batch("abc",max_chars=2,final_inline_keyboard=final)
                    self.assertEqual(self.calls,[])
                    await plan.send()
                    self.assertEqual(self.calls, [
                        self.expected(bot,"ab",7), self.expected(bot,"c",7,None if final is None else final.to_dict())
                    ])

    async def test_failure_before_final_retains_receipt_and_does_not_send_menu_or_retry(self):
        for bot in self.bots:
            self.calls.clear()
            self.fail_at = 2
            menu = bt.InlineKeyboard().row(bt.InlineButton.callback("OK","yes"))
            message = bt.Message.from_dict(bot,self.raw(topic=7))
            plan = message.prepare_reply_text_batch("abc",max_chars=1,final_inline_keyboard=menu)
            with self.assertRaises(bt.APIError):
                await plan.send()
            self.assertEqual(self.calls,[self.expected(bot,"a",7),self.expected(bot,"b",7)])
            self.assertEqual(plan.progress,bt.TextSendProgress("uncertain",3,2,1))
            self.assertEqual(len(plan.receipts),1)
            self.assertEqual(len(plan.completed_handles),1)
            with self.assertRaises(RuntimeError):
                await plan.send()
            self.assertEqual(len(self.calls),2)

    async def test_invalid_native_markup_and_unsafe_address_rejected_during_preparation(self):
        class CustomKeyboard(bt.InlineKeyboard):
            def to_dict(self):
                raise AssertionError("must not invoke subclass")

        class CustomMessage(bt.Message):
            pass

        for bot in self.bots:
            message = bt.Message.from_dict(bot,self.raw())
            handle = bt.MessageHandle.from_message(message)
            for target in (message,handle):
                for invalid in ({"inline_keyboard":[]}, CustomKeyboard(), bt.ReplyKeyboardMarkup(["one"])):
                    with self.assertRaises(TypeError):
                        target.prepare_reply_text_batch("abc",max_chars=2,final_inline_keyboard=invalid)
                with self.assertRaises(ValueError):
                    target.prepare_reply_text_batch("abc",max_chars=0)
            subclass = CustomMessage.from_dict(bot,self.raw())
            with self.assertRaises(TypeError):
                subclass.prepare_reply_text_batch("abc",max_chars=2)
            message.raw["message_id"] = 90
            with self.assertRaises(ValueError):
                message.prepare_reply_text_batch("abc",max_chars=2)
        telegram = self.bots[1]
        for forbidden in ("business_connection_id","guest_query_id","direct_messages_topic","ephemeral_message_id"):
            raw = self.raw()
            raw[forbidden] = None
            with self.assertRaises(ValueError):
                bt.Message.from_dict(telegram,raw).prepare_reply_text_batch("abc",max_chars=2)
        self.assertEqual(self.calls,[])
