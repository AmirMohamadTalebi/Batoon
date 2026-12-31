"""Local one-revision reset/preset of immutable multi-select snapshots."""

from dataclasses import FrozenInstanceError
import json
import random
import unittest

import batoon as bt
import httpx
from test_offline_network import block_external_network


class ReplaceSelectionTests(unittest.TestCase):
    def test_reset_and_preset_preserve_configuration_canonical_order_and_snapshot(self):
        class Menu(bt.InlineMultiSelect):
            pass
        labels = {5: "پنج", -3: "سه", 40: "چهل", 11: "یازده"}
        old = Menu(labels, namespace="goods", revision=8, selected=(5,), minimum=2, maximum=3, columns=3)
        before = old.to_dict()
        labels.clear()

        # A caller chooses one explicit new revision for any preset.
        preset = old.replace_selection((40, 5, -3), next_revision=9)
        self.assertIsInstance(preset, Menu)
        self.assertEqual(preset.selected, (5, -3, 40))
        self.assertTrue(preset.ready)
        expected = before.copy()
        expected.update(selected=[5, -3, 40], revision=9)
        self.assertEqual(preset.to_dict(), expected)
        self.assertEqual(preset.keyboard().to_dict(), {"inline_keyboard": [
            [{"text": "✓ پنج", "callback_data": "goods:9:5"},
             {"text": "✓ سه", "callback_data": "goods:9:-3"},
             {"text": "✓ چهل", "callback_data": "goods:9:40"}],
            [{"text": "○ یازده", "callback_data": "goods:9:11"}],
        ]})
        self.assertEqual(preset.toggle("goods:8:5", next_revision=10).reason, "stale")
        self.assertEqual(preset.toggle("goods:9:11", next_revision=10).reason, "selection_limit")

        cleared = preset.replace_selection((), next_revision=10)
        self.assertEqual(cleared.selected, ())
        self.assertFalse(cleared.ready)
        self.assertEqual(cleared.toggle("goods:9:40", next_revision=11).reason, "stale")
        first = cleared.toggle("goods:10:11", next_revision=11).menu
        self.assertEqual(first.selected, (11,))
        self.assertFalse(first.ready)
        last = first.toggle("goods:11:5", next_revision=12).menu
        self.assertEqual(last.selected, (5, 11))
        self.assertTrue(last.ready)
        self.assertEqual(old.to_dict(), before)
        self.assertEqual(preset.to_dict(), expected)
        self.assertNotIn("پنج", repr(preset))
        with self.assertRaises(FrozenInstanceError):
            preset._selected = ()
        restored = bt.InlineMultiSelect.from_dict(json.loads(json.dumps(preset.to_dict())))
        self.assertEqual(restored.to_dict(), preset.to_dict())

    def test_enforce_native_ids_count_revision_and_render_budget(self):
        class IntSubclass(int):
            def __int__(self):
                raise AssertionError("must not coerce adapter")
        class TupleSubclass(tuple):
            def __iter__(self):
                raise AssertionError("must not read adapter")
        old = bt.InlineMultiSelect({2: "private item", 5: "b", 98: "c"}, namespace="private namespace",
                                   revision=3, selected=(2,), minimum=1, maximum=2)
        before = old.to_dict()
        for selected, revision, error in (
            ((2, 5, 98), 4, ValueError), ((2, 2), 4, ValueError), ((3,), 4, ValueError),
            ((True,), 4, TypeError), ((IntSubclass(2),), 4, TypeError), ((2.0,), 4, TypeError),
            (TupleSubclass((2,)), 4, TypeError), ([2], 4, TypeError),
            ((2**63,), 4, ValueError), ((-(2**63)-1,), 4, ValueError),
            ((), True, TypeError), ((), IntSubclass(4), TypeError), ((), 3, ValueError),
            ((), 2, ValueError), ((), 2**63, ValueError),
        ):
            with self.assertRaises(error) as caught:
                old.replace_selection(selected, next_revision=revision)
            self.assertNotIn("private", str(caught.exception))
            self.assertEqual(old.to_dict(), before)

        # Native callback limit and aggregate rendered text budget remain true
        # even though the new operation changes no labels.
        tight = bt.InlineMultiSelect({1: "a"}, namespace="x"*60, revision=1)
        with self.assertRaises(ValueError):
            tight.replace_selection((1,), next_revision=10)
        boundary = {i: "😀"*4094 for i in range(32)}
        boundary[0] = "😀"*4080+"aa"
        exact = bt.InlineMultiSelect(boundary, namespace="x", revision=9)
        with self.assertRaises(ValueError):
            exact.replace_selection((), next_revision=10)
        self.assertEqual(exact.revision, 9)

    def test_explicit_constructor_parity_across_mixed_ids_sizes_and_bounds(self):
        rng = random.Random(417)
        for count in (1, 2, 3, 8, 16, 32, 64):
            keys = rng.sample(range(-300, 300), count)
            items = {i: f"کالا {index} 😀" for index, i in enumerate(keys)}
            for _ in range(12):
                upper = rng.randrange(count+1)
                lower = rng.randrange(upper+1)
                selected = tuple(rng.sample(keys, rng.randrange(upper+1)))
                old = bt.InlineMultiSelect(items, namespace="select", revision=1, minimum=lower,
                                           maximum=upper, columns=rng.randrange(1,5))
                columns = old.to_dict()["columns"]
                result = old.replace_selection(selected, next_revision=3)
                explicit = bt.InlineMultiSelect(items, namespace="select", revision=3, selected=selected,
                                                 minimum=lower, maximum=upper, columns=columns)
                self.assertEqual(result.to_dict(), explicit.to_dict())
                self.assertEqual(result.keyboard().to_dict(), explicit.keyboard().to_dict())
                self.assertEqual(result.ready, explicit.ready)
        full = bt.InlineMultiSelect({i: "a" for i in range(64)}, namespace="all", revision=1)
        self.assertEqual(full.replace_selection(tuple(reversed(range(64))), next_revision=2).selected,
                         tuple(range(64)))


class ReplaceSelectionProviderTests(unittest.IsolatedAsyncioTestCase):
    async def test_explicit_send_edit_and_callback_correlation_both_providers(self):
        self.enterContext(block_external_network())
        for provider in ("bale", "telegram"):
            calls = []
            def respond(request):
                method = request.url.path.rsplit("/", 1)[-1]
                data = json.loads(request.content)
                calls.append((method, data))
                if method == "sendMessage":
                    return httpx.Response(200, json={"ok": True, "result": {
                        "message_id": 72, "date": 2, "chat": {"id": -8, "type": "group"},
                    }})
                if method == "editMessageReplyMarkup":
                    return httpx.Response(200, json={"ok": True, "result": True})
                self.fail(f"Unexpected synthetic method {method}")
            async with httpx.AsyncClient(transport=httpx.MockTransport(respond), trust_env=False) as http:
                token = "42:SYNTHETIC_PRESET" if provider == "telegram" else "SYNTHETIC_PRESET"
                bot = bt.Bot(token, platform=provider, http_client=http)
                original = bt.InlineMultiSelect({2: "یک", 91: "دو", 5: "سه"}, namespace="quiz",
                                               revision=1, minimum=1)
                receipt = await bot.send_text(-8, "Choose", reply_markup=original.keyboard())
                self.assertEqual(len(calls), 1)
                changed = original.replace_selection((5, 2), next_revision=2)
                self.assertEqual(len(calls), 1)
                handle = bt.MessageHandle.from_message(receipt)
                await handle.edit_reply_markup(changed.keyboard())
                self.assertEqual(len(calls), 2)
                self.assertEqual(calls[1], ("editMessageReplyMarkup", {
                    "chat_id": -8, "message_id": 72, "reply_markup": changed.keyboard().to_dict(),
                }))
                def click(data, *, user=14, chat=-8):
                    return bt.CallbackQuery.from_dict(bot,{
                        "id":"synthetic-click","data":data,
                        "from":{"id":user,"is_bot":False,"first_name":"Test"},
                        "message":{"message_id":72,"date":2,"chat":{"id":chat,"type":"group"}},
                    })
                def toggle(data, *, user=14, chat=-8):
                    return changed.toggle_callback(click(data,user=user,chat=chat),bot=bot,chat_id=-8,
                                                   message_id=72,user_id=14,next_revision=3)
                self.assertEqual(toggle("quiz:1:2").reason, "stale")
                self.assertEqual(toggle("quiz:2:2", user=13).reason,"wrong_actor")
                self.assertEqual(toggle("quiz:2:2", chat=-9).reason,"wrong_target")
                self.assertEqual(toggle("quiz:2:2").menu.selected,(5,))
                self.assertEqual(len(calls),2)
                self.assertEqual(original.selected,())
