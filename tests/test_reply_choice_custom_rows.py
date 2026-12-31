"""Custom rows by stable key, old column snapshots unchanged."""
import json
import unittest
from itertools import permutations

import batoon as bt
import httpx
from test_offline_network import block_external_network


class ReplyChoiceCustomRowsTests(unittest.IsolatedAsyncioTestCase):
    def test_every_order_and_partition_matches_native_layout(self):
        source = bt.ReplyChoiceMenu({"a": "یک", "b": "دو", "c": "سه", "d": "چهار"},
                                    columns=3, trim=True, persian_letters=True)
        legacy = source.to_dict()
        self.assertEqual(legacy, {"schema_version": 1,
            "options": [["a","یک"],["b","دو"],["c","سه"],["d","چهار"]],
            "columns": 3, "trim": True, "persian_letters": True})
        for keys in permutations(source.labels):
            for mask in range(8):
                rows = [[keys[0]]]
                for i, key in enumerate(keys[1:]):
                    if mask & (1 << i):
                        rows.append([])
                    rows[-1].append(key)
                menu = source.with_rows(*rows)
                expected = [[source.labels[key] for key in row] for row in rows]
                self.assertEqual(menu.keyboard().to_dict(), {"keyboard": expected})
                self.assertEqual(list(menu.labels), list(keys))
                wire = menu.to_dict()
                self.assertEqual(wire["schema_version"], 2)
                self.assertEqual(wire["rows"], rows)
                self.assertNotIn("columns", wire)
                restored = bt.ReplyChoiceMenu.from_dict(json.loads(json.dumps(wire)))
                self.assertEqual(restored, menu)
                self.assertEqual(restored.keyboard().to_dict(), {"keyboard": expected})
                self.assertEqual(restored.parse(" يك ").value, "a")
        self.assertEqual(source.to_dict(), legacy)

    def test_detachment_localization_and_relayout(self):
        catalog = bt.LocaleCatalog({"fa": {"help":"راهنما", "next":"ادامه", "cancel":"لغو"},
                                   "en": {"help":"Help", "next":"Next", "cancel":"Cancel"}}, default="fa")
        rows = [["cancel"], ["help", "next"]]
        fa = bt.ReplyChoiceMenu.from_catalog(catalog, ["help","next","cancel"]).with_rows(*rows)
        en = bt.ReplyChoiceMenu.from_catalog(catalog, ["help","next","cancel"], language_code="en").with_rows(*rows)
        self.assertEqual(fa.keyboard().to_dict(), {"keyboard":[["لغو"],["راهنما","ادامه"]]})
        self.assertEqual(en.keyboard().to_dict(), {"keyboard":[["Cancel"],["Help","Next"]]})
        rows[0].clear()
        fa.labels.clear()
        wire = fa.to_dict()
        fa.keyboard().row("extra")
        restored = bt.ReplyChoiceMenu.from_dict(wire)
        wire["rows"][0].clear()
        wire["options"][0][1] = "changed"
        self.assertEqual(restored, fa)
        self.assertEqual(restored.parse("راهنما").value, "help")
        self.assertEqual(en.parse("Help").value, "help")
        self.assertEqual(restored.parse("Help").reason, "not_a_choice")
        relayout = restored.with_rows(("next","cancel","help"))
        self.assertEqual(relayout.keyboard().to_dict(), {"keyboard":[["ادامه","لغو","راهنما"]]})
        self.assertEqual(restored.keyboard().to_dict(), {"keyboard":[["لغو"],["راهنما","ادامه"]]})

    def test_layout_validation_and_limits(self):
        source = bt.ReplyChoiceMenu({"a":"one","b":"two"})
        class CustomList(list):
            pass
        class CustomStr(str):
            pass
        for rows, error in (
            ((), ValueError), (((),("a","b")), ValueError), ((("a",),),ValueError),
            ((("a","a"),("b",)),ValueError), ((("a","PRIVATE"),("b",)),ValueError),
            (("a",("b",)),TypeError), (((False,),("b",)),TypeError),
            (((CustomStr("a"),),("b",)),TypeError), ((CustomList(["a"]),("b",)),TypeError),
            ((("a",)*65,), ValueError), ((("a",),)*65,ValueError),
        ):
            with self.subTest(rows=rows), self.assertRaises(error) as caught:
                source.with_rows(*rows)
            self.assertNotIn("PRIVATE", str(caught.exception))
        full = bt.ReplyChoiceMenu({str(i): str(i) for i in range(64)})
        all_keys = tuple(full.labels)
        self.assertEqual(len(full.with_rows(all_keys).keyboard().to_dict()["keyboard"][0]),64)
        self.assertEqual(len(full.with_rows(*((key,) for key in all_keys)).keyboard().to_dict()["keyboard"]),64)

    def test_v2_closed_shape_and_key_membership(self):
        source = bt.ReplyChoiceMenu({"a":"one","b":"two"}).with_rows(("a",),("b",))
        wire = source.to_dict()
        for change, error in (
            ({"schema_version":1},ValueError), ({"schema_version":True},TypeError),
            ({"columns":2},ValueError), ({"rows":(("a",),("b",))},TypeError),
            ({"rows":[("a",),["b"]]},TypeError), ({"rows":[["a"],[True]]},TypeError),
            ({"rows":[]},ValueError), ({"rows":[[],["a","b"]]},ValueError),
            ({"rows":[["a"]]},ValueError), ({"rows":[["a","a"],["b"]]},ValueError),
            ({"rows":[["PRIVATE"],["b"]]},ValueError), ({"rows":[["a"]*65]},ValueError),
        ):
            with self.subTest(change=change), self.assertRaises(error) as caught:
                bt.ReplyChoiceMenu.from_dict({**wire, **change})
            self.assertNotIn("PRIVATE", str(caught.exception))

    async def test_native_send_and_saved_localized_selection_on_both_providers(self):
        self.enterContext(block_external_network())
        menu = bt.ReplyChoiceMenu({"help":"راهنما","next":"ادامه","cancel":"لغو"}).with_rows(
            ("next",), ("cancel","help"))
        for provider in ("bale","telegram"):
            requests = []
            def transport(request):
                requests.append(json.loads(request.content))
                return httpx.Response(200,json={"ok":True,"result":{"message_id":7,"date":1,
                    "chat":{"id":-42,"type":"group"},"text":"Choose"}})
            async with httpx.AsyncClient(transport=httpx.MockTransport(transport),trust_env=False) as http:
                bot = bt.Bot("42:SYNTHETIC" if provider=="telegram" else "SYNTHETIC",platform=provider,http_client=http)
                app = bt.App(bot)
                await bot.send_message(-42,"Choose",reply_markup=menu.keyboard())
                state = app.state_for_ids(-42,8)
                await state.set("choose", data={"menu":menu.to_dict()})
                @app.on_message(bt.filters.text)
                async def choose(message):
                    if message.sender_id != 8 or message.chat_id != -42:
                        return
                    bound = app.state_for(message)
                    record = await bound.get()
                    if record is None or record.state != "choose":
                        return
                    restored = bt.ReplyChoiceMenu.from_dict(record.data["menu"])
                    selected = restored.parse(message.text)
                    if selected.ok:
                        await bound.transition("choose","selected",data={"key":selected.value})
                await app.dispatch({"update_id":1,"message":{"message_id":8,"date":2,"text":"لغو",
                    "chat":{"id":-42,"type":"group"},"from":{"id":8,"is_bot":False,"first_name":"Synthetic"}}})
                self.assertEqual((await state.get()).data,{"key":"cancel"})
                # Both current provider adapters retain plain text reply buttons.
                expected = [["ادامه"],["لغو","راهنما"]]
                self.assertEqual(requests[0]["reply_markup"]["keyboard"],expected)
                self.assertEqual(len(requests),1)
