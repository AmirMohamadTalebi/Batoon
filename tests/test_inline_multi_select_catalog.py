"""Localized multi-select snapshots with explicit revision and stable IDs."""
import copy
import json
import unittest
from unittest.mock import patch

import batoon as bt
import httpx
from test_offline_network import block_external_network


def catalog():
    return bt.LocaleCatalog({
        "en": {"fruit": "Apple", "tea": "Tea", "bread": "Bread", "blank": ""},
        "fa": {"fruit": "سیب", "tea": "چای"},
        "fa-IR": {"fruit": "سیب ایرانی"},
    }, default="en")


class LocalizedMultiSelectTests(unittest.IsolatedAsyncioTestCase):
    async def test_fallback_snapshot_and_exact_keyboard(self):
        texts = catalog()
        items = {9: "fruit", 31: "tea", -5: "bread"}
        menu = bt.InlineMultiSelect.from_catalog(
            texts, items, namespace="shop", revision=1, language_code="FA-ir",
            selected=(-5, 9), minimum=1, maximum=2, columns=2,
        )
        # Exact, primary and default resolved separately using one explicit hint.
        self.assertEqual(menu.labels, {9: "سیب ایرانی", 31: "چای", -5: "Bread"})
        self.assertEqual(menu.selected, (9, -5))
        self.assertTrue(menu.ready)
        self.assertEqual(menu.keyboard().to_dict(), {"inline_keyboard": [
            [{"text": "✓ سیب ایرانی", "callback_data": "shop:1:9"},
             {"text": "○ چای", "callback_data": "shop:1:31"}],
            [{"text": "✓ Bread", "callback_data": "shop:1:-5"}],
        ]})
        items.clear()
        menu.labels.clear()
        self.assertEqual(menu.labels[31], "چای")
        restored = bt.InlineMultiSelect.from_dict(json.loads(json.dumps(menu.to_dict())))
        self.assertEqual(restored, menu)
        self.assertIs(copy.copy(menu), menu)
        self.assertIs(copy.deepcopy(menu), menu)

    async def test_refresh_keeps_selection_bounds_and_namespace_but_revises_callbacks(self):
        texts = catalog()
        first = bt.InlineMultiSelect.from_catalog(
            texts, {9: "fruit", 31: "tea", -5: "bread"}, namespace="shop", revision=5,
            language_code="fa", minimum=1, maximum=2, selected=(9, -5), columns=1,
        )
        new = first.replace_catalog_items(
            texts, {-5: "bread", 9: "fruit", 31: "tea"}, language_code="en",
            next_revision=6,
        )
        self.assertEqual(first.labels[9], "سیب")
        self.assertEqual(first.revision, 5)
        self.assertEqual(first.selected, (9, -5))
        self.assertEqual(new.labels, {-5: "Bread", 9: "Apple", 31: "Tea"})
        self.assertEqual(new.selected, (-5, 9))
        self.assertEqual(new.namespace, "shop")
        self.assertEqual(new.revision, 6)
        self.assertEqual(new.to_dict()["columns"], 1)
        self.assertEqual(new.toggle("shop:5:9", next_revision=7).reason, "stale")
        self.assertEqual(new.toggle("shop:6:31", next_revision=7).reason, "selection_limit")
        selected = new.toggle("shop:6:9", next_revision=7).menu
        self.assertEqual(selected.selected, (-5,))
        self.assertTrue(selected.ready)
        self.assertEqual(selected.toggle("shop:7:-5", next_revision=8).menu.ready, False)

    async def test_validation_reuses_native_limits_and_neutral_errors(self):
        texts = catalog()
        oversized = bt.LocaleCatalog({"en": {"long": "😀" * 4095}}, default="en")
        large = bt.LocaleCatalog({"en": {"long": "😀" * 4094}}, default="en")
        first = bt.InlineMultiSelect.from_catalog(
            texts, {1: "tea", 2: "bread"}, namespace="x", revision=1, selected=(1,),
            minimum=1, maximum=2,
        )
        class CustomDict(dict):
            pass
        class CustomText(str):
            pass
        class CustomId(int):
            pass
        cases = (
            (texts, {}, ValueError),
            (texts, {i: "tea" for i in range(65)}, ValueError),
            (texts, {True: "tea"}, TypeError),
            (texts, {CustomId(1): "tea"}, TypeError),
            (texts, {2**63: "tea"}, ValueError),
            (texts, {1: CustomText("tea")}, TypeError),
            (texts, {1: "PRIVATE-MISSING"}, KeyError),
            (texts, {1: "blank"}, ValueError),
            (texts, CustomDict({1: "tea"}), TypeError),
            (None, {1: "tea"}, TypeError),
            (oversized, {1: "long"}, ValueError),
            (large, {i: "long" for i in range(33)}, ValueError),
        )
        for source, items, error in cases:
            with self.subTest(error=error), self.assertRaises(error) as caught:
                bt.InlineMultiSelect.from_catalog(source, items, namespace="x", revision=1)
            self.assertNotIn("PRIVATE", str(caught.exception))
        for options in ({"selected": (3,)}, {"columns": 5}, {"minimum": True},
                        {"maximum": 3}, {"revision": 2**63}):
            with self.assertRaises((ValueError, TypeError)):
                bt.InlineMultiSelect.from_catalog(
                    texts, {1: "tea", 2: "bread"},
                    **({"namespace": "x", "revision": 1} | options),
                )
        explicit_blank = bt.LocaleCatalog({"en": {"name": "Visible"}, "fa": {"name": ""}}, default="en")
        with self.assertRaises(ValueError):
            bt.InlineMultiSelect.from_catalog(explicit_blank, {1:"name"}, namespace="x", revision=1, language_code="fa")
        with patch.object(bt.LocaleCatalog, "text", side_effect=AssertionError("reject invalid shape before lookup")):
            with self.assertRaises(TypeError):
                bt.InlineMultiSelect.from_catalog(texts, {1:"tea", 2:42}, namespace="x", revision=1)
            with self.assertRaises(TypeError):
                bt.InlineMultiSelect.from_catalog(texts, {1:"tea", False:"bread"}, namespace="x", revision=1)
        with patch.object(bt.LocaleCatalog, "text", side_effect=AssertionError("reject revision before lookup")):
            with self.assertRaises(ValueError):
                first.replace_catalog_items(texts, {1:"tea"}, next_revision=1)
            with self.assertRaises(TypeError):
                first.replace_catalog_items(texts, {1:"tea"}, next_revision=True)
        with self.assertRaises(ValueError):
            first.replace_catalog_items(texts, {2:"bread"}, next_revision=2)
        with self.assertRaises(KeyError):
            first.replace_catalog_items(texts, {1:"tea",2:"unknown"}, next_revision=2)
        self.assertEqual(first.revision, 1)
        self.assertEqual(first.selected, (1,))
        self.assertEqual(first.labels, {1:"Tea", 2:"Bread"})

    async def test_duplicate_labels_and_invalid_hint_do_not_change_item_identity(self):
        texts = bt.LocaleCatalog({"en": {"first":"Same", "second":"Same"},
                                  "fa":{"first":"اول"}}, default="en")
        menu = bt.InlineMultiSelect.from_catalog(
            texts, {11:"first", 80:"second"}, namespace="menu", revision=3,
            language_code={"not":"a tag"}, columns=2,
        )
        self.assertEqual(menu.labels, {11:"Same", 80:"Same"})
        self.assertEqual(menu.toggle("menu:3:11", next_revision=4).menu.selected, (11,))
        self.assertEqual(menu.toggle("menu:3:80", next_revision=4).menu.selected, (80,))
        self.assertEqual(menu.toggle("menu:3:12", next_revision=4).reason, "unknown_item")
        full = bt.InlineMultiSelect.from_catalog(
            texts, {i:"first" for i in range(64)}, namespace="menu", revision=3,
        )
        self.assertEqual(len(full.labels), 64)

    async def test_synthetic_both_provider_callback_flow_no_network(self):
        self.enterContext(block_external_network())
        def denied(request):
            self.fail("Local menu resolution must not contact provider")

        async with httpx.AsyncClient(transport=httpx.MockTransport(denied), trust_env=False) as http:
            for provider in ("bale", "telegram"):
                token = "42:SYNTHETIC_LOCAL_TOKEN" if provider == "telegram" else "SYNTHETIC_LOCAL_TOKEN"
                bot = bt.Bot(token, platform=provider, http_client=http)
                texts = catalog()
                keys = {9:"fruit", 31:"tea"}
                menu = bt.InlineMultiSelect.from_catalog(
                    texts, keys, namespace="shop", revision=1, language_code="fa",
                    selected=(9,), maximum=2,
                )
                rebound = menu.replace_catalog_items(texts, keys, next_revision=2, language_code="en")
                state = bt.BoundState(bt.MemoryStateStore(), (-42, 7))
                await state.set("pick", data={"menu": rebound.to_dict()})

                def callback(data):
                    return bt.CallbackQuery.from_dict(bot, {"id": "click", "data": data, "from": {"id": 7, "is_bot": False, "first_name": "Synthetic"},
                        "message": {"message_id": 8, "date": 2, "chat": {"id": -42, "type": "group"}},
                    })

                kwargs = {"bot":bot, "chat_id":-42, "message_id":8, "user_id":7, "next_revision":3}
                self.assertEqual(rebound.toggle_callback(callback("shop:1:31"), **kwargs).reason, "stale")
                step = rebound.toggle_callback(callback("shop:2:31"), **kwargs)
                self.assertTrue(step.ok)
                self.assertEqual(step.menu.selected, (9, 31))
                self.assertEqual((await state.get()).data["menu"], rebound.to_dict())
                self.assertTrue(await state.transition("pick", "review", data={"menu": step.menu.to_dict()}))
                restored = bt.InlineMultiSelect.from_dict((await state.get()).data["menu"])
                self.assertEqual(restored.labels, {9:"Apple", 31:"Tea"})
                self.assertEqual(restored.selected, (9, 31))
