import unittest
from unittest.mock import AsyncMock, patch
import batoon as bt

NS=1_000_000_000


class CallbackRateGateTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot=AsyncMock(spec=bt.Bot)
        self.app=bt.App(self.bot)
        self.now=0
        clock=patch("batoon.message_rate_gate.monotonic_ns",side_effect=lambda:self.now)
        self.clock=clock.start()
        self.addCleanup(clock.stop)

    def message(self,chat=42,user=7):
        return bt.Message.from_dict(self.bot,{"message_id":9,"chat":{"id":chat},"from":{"id":user},"text":"/search"})

    def click(self,chat=42,user=7,**extra):
        return bt.CallbackQuery.from_dict(self.bot,{"id":"PRIVATE","data":"select","from":{"id":user},
            "message":{"message_id":8,"chat":{"id":chat},"from":{"id":99}},**extra})

    def test_shared_bucket_both_directions_and_exact_boundary(self):
        gate=bt.MessageRateGate(max_events=1,window_seconds=10)
        self.assertEqual(gate.admit(self.message()).status,"permitted")
        limited=gate.admit_callback(self.click())
        self.assertEqual((limited.status,limited.retry_after_seconds),("limited",10))
        self.assertEqual(gate.admit_callback(self.click(user=8)).status,"permitted")
        self.assertEqual(gate.admit(self.message(user=8)).status,"limited")
        self.assertEqual(gate.admit_callback(self.click(chat=43)).status,"permitted")
        self.assertEqual(gate.admit(self.message(user=99)).status,"permitted")
        self.now=10*NS
        self.assertEqual(gate.admit_callback(self.click()).status,"permitted")
        self.assertEqual(gate.admit(self.message()).status,"limited")

    def test_missing_malformed_click_or_attachment_never_reads_clock(self):
        gate=bt.MessageRateGate(max_events=1,window_seconds=10,max_keys=1)
        class DictSubclass(dict):
            pass
        for extra in ({"from":None},{"from":{}},{"from":{"id":True}}, {"from":{"id":2**63}},
                      {"from":DictSubclass(id=7)},{"message":None},{"message":{}},
                      {"message":{"message_id":8,"chat":{"id":True}}},
                      {"message":{"message_id":8,"chat":{"id":2**63}}},
                      {"message":{"message_id":True,"chat":{"id":42}}},
                      {"message":{"message_id":8,"chat":DictSubclass(id=42)}},
                      {"message":DictSubclass(message_id=8,chat={"id":42})}):
            self.assertEqual(gate.admit_callback(self.click(**extra)).status,"no_current_actor")
        self.assertEqual(self.clock.call_count,0)
        valid=self.click(message={"message_id":8,"chat":{"id":42},"sender_chat":{"id":99}})
        self.assertEqual(gate.admit_callback(valid).status,"permitted")
        self.assertEqual(gate.admit(self.message()).status,"limited")

    def test_capacity_forget_and_prune_share_keys(self):
        gate=bt.MessageRateGate(max_events=1,window_seconds=2,max_keys=1)
        self.assertEqual(gate.admit_callback(self.click()).status,"permitted")
        self.assertEqual(gate.admit(self.message(user=8)).status,"capacity")
        self.now=2*NS
        self.assertEqual(gate.admit_callback(self.click(user=8)).status,"capacity")
        self.assertEqual(gate.prune(),1)
        self.assertEqual(gate.admit(self.message(user=8)).status,"permitted")
        self.assertTrue(gate.forget(chat_id=42,user_id=8))
        self.assertEqual(gate.admit_callback(self.click()).status,"permitted")

    def test_exact_native_type_and_new_private_seam_not_overridden(self):
        class CustomCallback(bt.CallbackQuery):
            pass
        class CustomGate(bt.MessageRateGate):
            def _admit_key(self,*args):
                raise AssertionError("New private helper must not be a virtual override seam.")
        gate=CustomGate(max_events=1,window_seconds=10)
        for bad in (object(),self.message(),CustomCallback("PRIVATE",None,{},self.bot),bt.CallbackQuery("PRIVATE",None,[],self.bot)):
            with self.assertRaises(TypeError):
                gate.admit_callback(bad)
        self.assertEqual(self.clock.call_count,0)
        self.assertEqual(gate.admit(self.message()).status,"permitted")
        self.assertEqual(gate.admit_callback(self.click()).status,"limited")

    async def test_real_command_and_callback_share_explicit_gate(self):
        gate=bt.MessageRateGate(max_events=1,window_seconds=10)
        seen=[]
        @self.app.command("search")
        async def search(message):
            seen.append(gate.admit(message).status)
        @self.app.callback("select")
        async def select(callback):
            seen.append(gate.admit_callback(callback).status)
        await self.app.dispatch({"update_id":1,"message":self.message().raw})
        await self.app.dispatch({"update_id":2,"callback_query":self.click().raw})
        self.assertEqual(seen,["permitted","limited"])
        self.assertEqual(self.bot.mock_calls,[])
