import unittest
from unittest.mock import AsyncMock, patch
import batoon as bt


def leaf(**fields):
    return {"schema_version":1,"filter":{"op":"media_types",**fields}}


class FilterSpecMediaTypesTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot=AsyncMock(spec=bt.Bot)
        self.app=bt.App(self.bot)

    def test_strict_leaf_roundtrip_and_detached_fields(self):
        raw=leaf(kinds=["document","photo"])
        value=bt.FilterSpec.from_dict(raw)
        self.assertEqual(value,bt.FilterSpec.media_types("document","photo"))
        self.assertEqual(value.to_dict(),leaf(kinds=["document","photo"],exact=False))
        self.assertEqual(bt.FilterSpec.from_json(value.to_json()),value)
        raw["filter"]["kinds"].append("voice")
        value.to_dict()["filter"]["kinds"].clear()
        self.assertEqual(value.to_dict(),leaf(kinds=["document","photo"],exact=False))
        class Hostile(str):
            def __hash__(self):
                raise AssertionError("custom hash invoked")
        for bad in (None,(),[],["document","document"],["unknown"],[True],[[]],[Hostile("document")],["photo"]*8):
            with self.assertRaises(ValueError):
                bt.FilterSpec.from_dict(leaf(kinds=bad))
        for bad in (leaf(),leaf(kinds=["document"],exact=1),leaf(kinds=["document"],other=True)):
            with self.assertRaises(ValueError):
                bt.FilterSpec.from_dict(bad)
        with self.assertRaises(ValueError):
            bt.FilterSpec.from_json('{"schema_version":1,"filter":{"op":"media_types","kinds":["document"],"kinds":["photo"]}}')

    def test_maximum_semantic_depth_media_leaf_roundtrips(self):
        node=leaf(kinds=["document"])["filter"]
        for _ in range(7):
            node={"op":"and","children":[node]}
        spec=bt.FilterSpec.from_dict({"schema_version":1,"filter":node})
        self.assertEqual(bt.FilterSpec.from_json(spec.to_json()),spec)
        workflow=bt.WorkflowSpec.from_rules((spec,bt.ActionSpec.reply_text("ready")))
        self.assertEqual(bt.WorkflowSpec.from_json(workflow.to_json()).preview({"text":None,"chat_type":"private","media_types":["document"]})["matched_rule"],1)
        with self.assertRaises(ValueError):
            bt.FilterSpec.from_dict({"schema_version":1,"filter":{"op":"and","children":[node]}})

    async def test_native_configured_handler_real_typed_subset_exact(self):
        selected,fallback=AsyncMock(),AsyncMock()
        condition=bt.FilterSpec.from_json(bt.FilterSpec.media_types("document",exact=True).to_json())
        self.app.on_message(condition.compile())(selected)
        self.app.on_message(fallback)
        doc={"file_id":"d","file_unique_id":"d-u"}
        for extra in ({"document":doc},{"document":doc,"voice":{"file_id":"v","file_unique_id":"v-u"}},
                      {"document":{"file_id":"incomplete"}}):
            await self.app.dispatch({"update_id":1,"message":{"message_id":2,"chat":{"id":42},**extra}})
        selected.assert_awaited_once()
        self.assertEqual(fallback.await_count,2)
        self.assertEqual(self.bot.mock_calls,[])

    def test_synthetic_optional_inventory_and_old_fixture(self):
        plan=bt.WorkflowSpec.from_rules(
            (bt.FilterSpec.media_types("document",exact=True),bt.ActionSpec.reply_text("exact")),
            (bt.FilterSpec.media_types("document"),bt.ActionSpec.reply_text("subset")),
            (bt.FilterSpec.text_exact("hello"),bt.ActionSpec.reply_text("old")),
        )
        base={"text":"hello","chat_type":"private"}
        self.assertEqual(plan.matching_rules(base),(3,))
        self.assertEqual(plan.matching_rules({**base,"media_types":[]}),(3,))
        self.assertEqual(plan.matching_rules({**base,"media_types":["document"]}),(1,2,3))
        self.assertEqual(plan.matching_rules({**base,"media_types":["photo","document"],"web_app_data":None}),(2,3))
        with patch.object(bt.FilterSpec,"compile",side_effect=AssertionError("invalid fixture evaluated")):
            for bad in (None,(),["document","document"],["other"],[True],[{}],["document"]*8):
                with self.assertRaises(ValueError):
                    plan.preview({**base,"media_types":bad})

    def test_capability_choices_match_op_and_optional_fixture(self):
        p=bt.WorkflowSpec.capabilities()
        op=p["filter"]["operators"]["media_types"]["kinds"]
        fixture=p["fixture"]["media_types"]
        self.assertEqual(set(op["choices"]),{"photo","video","document","audio","voice","animation","sticker"})
        self.assertEqual(op["choices"],fixture["choices"])
        self.assertEqual((op["min_items"],op["max_items"],fixture["min_items"],fixture["max_items"]),(1,7,0,7))
        self.assertTrue(op["unique_items"] and fixture["unique_items"])
        self.assertFalse(fixture["required"])
        self.assertEqual(fixture["default"],[])
        self.assertEqual(bt.FilterSpec.media_types(*op["choices"]).to_dict()["filter"]["kinds"],op["choices"])
