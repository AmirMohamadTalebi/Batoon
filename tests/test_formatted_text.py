"""Pure literal outbound UTF-16 formatting with separate Telegram wire test."""
import copy
import json
import pickle
import random
import unittest

import batoon as bt
import httpx
from test_offline_network import block_external_network


class FormattedTextTests(unittest.IsolatedAsyncioTestCase):
    def test_literal_strings_and_expected_utf16_offsets(self):
        source=bt.FormattedText("سلام 👋 ",bt.TextPart.bold("امیر")," ",
            bt.TextPart.code("<x*y>"),bt.TextPart.plain(" [literal](not-a-link)"),
            bt.TextPart.italic("اِ"),bt.TextPart.underline("🚀"),
            bt.TextPart.strikethrough("old"))
        expected="سلام 👋 امیر <x*y> [literal](not-a-link)اِ🚀old"
        self.assertEqual(source.text,expected)
        self.assertEqual(source.utf16_units,len(expected.encode("utf-16-le"))//2)
        self.assertEqual(source.entities[:2],[{"type":"bold","offset":8,"length":4},
                                              {"type":"code","offset":13,"length":5}])
        spans=[bt.MessageEntity(e["type"], e["offset"], e["length"]).extract(source.text)
               for e in source.entities]
        self.assertEqual(spans,["امیر","<x*y>","اِ","🚀","old"])
        self.assertEqual([e["type"] for e in source.entities],
                         ["bold","code","italic","underline","strikethrough"])
        self.assertEqual(bt.FormattedText("plain *<literal>*").entities,[])

    def test_deterministic_unicode_span_parity(self):
        rng=random.Random(417)
        alphabet=["a"," ","ی","\u200c","\u0301","\ufeff","😀","𝄞","👩\u200d💻","<>&*_"]
        styles=[None,"bold","italic","underline","strikethrough","code"]
        for count in range(1,257):
            pieces=[]
            total=""
            expected=[]
            extracted=[]
            for i in range(count):
                # Bound the styled count; the exact composition stays within
                # the permitted total bytes/code units.
                style=rng.choice(styles) if len(expected)<100 else None
                text="a" if i==0 else "".join(rng.choice(alphabet) for _ in range(rng.randint(1,4)))
                if style is None:
                    pieces.append(text)
                else:
                    pieces.append(bt.TextPart(text,style=style))
                    expected.append({"type":style,"offset":len(total.encode("utf-16-le"))//2,
                                     "length":len(text.encode("utf-16-le"))//2})
                    extracted.append(text)
                total+=text
            formatted=bt.FormattedText(*pieces)
            self.assertEqual(formatted.text,total)
            self.assertEqual(formatted.entities,expected)
            self.assertEqual(formatted.utf16_units,len(total.encode("utf-16-le"))//2)
            self.assertEqual([bt.MessageEntity(e["type"],e["offset"],e["length"]).extract(total)
                              for e in formatted.entities],extracted)

    def test_local_bounds_immutability_and_detachment(self):
        exact=bt.FormattedText("😀"*2047,bt.TextPart.bold("ab"))
        self.assertEqual(exact.utf16_units,4096)
        self.assertEqual(exact.entities,[{"type":"bold","offset":4094,"length":2}])
        self.assertEqual(bt.FormattedText("x","😀",max_utf16_units=3).utf16_units,3)
        self.assertEqual(bt.FormattedText(*["x"]*256).utf16_units,256)
        self.assertEqual(len(bt.FormattedText(*[bt.TextPart.bold("x")]*100).entities),100)
        for parts,kwargs,error in (
            ((),{},ValueError),(("","  "),{},ValueError),(("x",)*257,{},ValueError),
            ((bt.TextPart.bold("x"),)*101,{},ValueError),
            (("😀"*2049,),{},ValueError),(("x"*4097,),{},ValueError),
            (("😀","x"),{"max_utf16_units":2},ValueError),
            (("x",),{"max_utf16_units":True},TypeError),
            (("x",),{"max_utf16_units":0},ValueError),
            (("x",),{"max_utf16_units":4097},ValueError),
            ((1,),{},TypeError),((object.__new__(bt.TextPart),),{},ValueError),
            (("PRIVATE\ud800",),{},ValueError),
        ):
            with self.subTest(error=error), self.assertRaises(error) as caught:
                bt.FormattedText(*parts,**kwargs)
            self.assertNotIn("PRIVATE",str(caught.exception))
        class CustomString(str):
            pass
        class CustomPart(bt.TextPart):
            pass
        for obj in (CustomString("x"),CustomPart("x")):
            with self.assertRaises(TypeError):
                bt.FormattedText(obj)
        for raw,style,error in (("", "bold",ValueError),("x","url",ValueError),
                                ("x",True,ValueError),("PRIVATE\ud800",None,ValueError),
                                (bt.TextPart.bold("x"),"italic",TypeError)):
            with self.assertRaises(error) as caught:
                bt.TextPart(raw,style=style)
            self.assertNotIn("PRIVATE",str(caught.exception))
        p=bt.TextPart.code("PRIVATE")
        formatted=bt.FormattedText("prefix ",p)
        wire=formatted.entities
        wire[0]["offset"]=0
        wire.append({"type":"bold","offset":0,"length":1})
        object.__setattr__(p,"text","changed")
        self.assertEqual(formatted.text,"prefix PRIVATE")
        self.assertEqual(formatted.entities,[{"type":"code","offset":7,"length":7}])
        self.assertNotIn("PRIVATE",repr(formatted))
        for value in (p,formatted):
            self.assertIs(copy.copy(value),value)
            self.assertIs(copy.deepcopy(value),value)
            with self.assertRaises(TypeError):
                pickle.dumps(value)
        with self.assertRaises(TypeError):
            formatted.__init__("replacement")

    async def test_exact_telegram_mock_wire_and_reported_entity_roundtrip(self):
        self.enterContext(block_external_network())
        requests=[]
        def respond(request):
            wire=json.loads(request.content)
            requests.append(wire)
            return httpx.Response(200,json={"ok":True,"result":{"message_id":8,"date":2,
                "chat":{"id":42,"type":"private"},"text":wire["text"],"entities":wire["entities"]}})
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond),trust_env=False) as http:
            bot=bt.Bot("42:SYNTHETIC",platform="telegram",http_client=http)
            result=bt.FormattedText("سلام 👋 ",bt.TextPart.bold("Synthetic <x>"),
                                    " your value: ",bt.TextPart.code("a*b_[x]"))
            sent=await bot.send_text(42,result.text,entities=result.entities)
            self.assertEqual(requests,[{"chat_id":42,"text":result.text,"entities":result.entities}])
            self.assertEqual([(ent.type,text) for ent,text in sent.entity_spans()],
                             [("bold","Synthetic <x>"),("code","a*b_[x]")])
            self.assertEqual(sent.text,result.text)
