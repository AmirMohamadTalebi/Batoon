"""Read-only, privacy-preserving route summaries for local tooling."""
import json
import unittest
from dataclasses import FrozenInstanceError
from unittest.mock import AsyncMock

import batoon as bt


class RouteManifestTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.handler = AsyncMock()
        self.bot = AsyncMock(spec=bt.Bot)

    def test_empty_manifest_is_json_safe_and_versioned(self):
        snapshot = bt.Router().describe_routes()
        self.assertIsInstance(snapshot, bt.RouteManifest)
        self.assertEqual(snapshot.to_dict(), {
            "schema_version": 1,
            "pre_checkout": {"has_handler": False},
            "commands": [],
            "messages": {"filter_positions": [], "has_fallback": False},
            "edited_messages": {"filter_positions": [], "has_fallback": False},
            "callbacks": {"count": 0, "has_fallback": False},
        })
        self.assertEqual(json.loads(json.dumps(snapshot.to_dict())), snapshot.to_dict())
        opted = bt.Router().describe_routes(include_callback_data=True)
        self.assertEqual(opted.callbacks.data, ())
        self.assertEqual(opted.to_dict()["callbacks"]["data"], [])

    def test_pre_checkout_presence_is_detached_and_contains_no_handler_details(self):
        root, child = bt.Router(), bt.Router()
        previous = root.describe_routes()
        child.on_pre_checkout_query(self.handler)
        root.include_router(child)
        manifest = root.describe_routes()
        self.assertFalse(previous.pre_checkout_registered)
        self.assertTrue(manifest.pre_checkout_registered)
        self.assertEqual(manifest.to_dict()["pre_checkout"], {"has_handler": True})
        self.handler.assert_not_called()
        self.assertFalse(self.bot.mock_calls)
        self.assertNotIn("SYNTHETIC", repr(manifest))

    def test_default_never_exports_callback_data_and_opt_in_is_exact(self):
        router = bt.Router()
        test_secret = "synthetic-private-key"
        router.callback(test_secret)(self.handler)
        router.callback("Text:آ")(self.handler)
        router.callback("text:آ")(self.handler)
        router.callback(test_secret)(AsyncMock())
        router.on_callback(self.handler)
        base = router.describe_routes()
        self.assertEqual(base.callbacks, bt.CallbackLane(count=3, has_fallback=True))
        self.assertIsNone(base.callbacks.data)
        self.assertNotIn("data", base.to_dict()["callbacks"])
        self.assertNotIn(test_secret, json.dumps(base.to_dict()))
        self.assertNotIn(test_secret, repr(base))

        view = router.describe_routes(include_callback_data=True)
        self.assertEqual(view.callbacks.data, (test_secret, "Text:آ", "text:آ"))
        self.assertEqual(view.to_dict()["callbacks"]["data"], [test_secret, "Text:آ", "text:آ"])
        self.assertNotIn(test_secret, repr(view))
        self.assertIsNone(router.describe_routes().callbacks.data)

    def test_accidental_truthy_export_inputs_are_rejected(self):
        app = bt.App(self.bot)
        for value in ("false", "true", 1, None):
            with self.subTest(value=value), self.assertRaisesRegex(TypeError, "must be a boolean"):
                app.describe_routes(include_callback_data=value)

    def test_snapshot_never_executes_contains_or_introspects_handlers_filters_or_bot(self):
        router = bt.Router()
        app = bt.App(self.bot, router=router)

        def predicate(_):
            self.fail("Manifest attempted to run a filter")

        guard = bt.filters.MessageFilter(predicate)
        router.command("InfO", aliases=("HELP",), filter=guard)(self.handler)
        router.on_message(guard)(self.handler)
        router.on_message(guard)(self.handler)
        router.on_edited_message(guard)(self.handler)
        router.on_edited_message(self.handler)
        router.on_callback(self.handler)
        manifest = app.describe_routes()
        self.assertEqual(manifest.commands, (
            bt.CommandRoute("info", None, True), bt.CommandRoute("help", "info", True),
        ))
        self.assertEqual(manifest.messages, bt.MessageLane((1, 2), False))
        self.assertEqual(manifest.edited_messages, bt.MessageLane((1,), True))
        self.assertEqual(manifest.callbacks, bt.CallbackLane(0, True))
        data = manifest.to_dict()
        self.assertEqual(json.loads(json.dumps(data)), data)
        self.handler.assert_not_called()
        self.assertEqual(self.bot.mock_calls, [])

    async def test_current_alias_metadata_after_direct_overrides_matches_dispatch(self):
        router = bt.Router()
        previous, primary, direct, alternate = (AsyncMock() for _ in range(4))
        router.command("Guide", aliases=("Help", "Info", "Stay"), filter=bt.filters.text)(previous)
        router.command("GUIDE")(primary)  # Overwrites only the primary key.
        router.command("HELP")(direct)  # Prior alias becomes a primary.
        router.command("Lookup", aliases=("INFO",))(alternate)  # Prior alias now points to Lookup.

        self.assertEqual(router.describe_routes().commands, (
            bt.CommandRoute("guide", None, False),
            bt.CommandRoute("help", None, False),
            bt.CommandRoute("info", "lookup", False),
            bt.CommandRoute("stay", "guide", True),
            bt.CommandRoute("lookup", None, False),
        ))
        for key in ("guide", "help", "info", "stay", "lookup"):
            await router.dispatch(self.bot, {"update_id": 1, "message": {
                "message_id": 1, "chat": {"id": 42}, "text": f"/{key}",
            }})
        previous.assert_awaited_once()
        primary.assert_awaited_once()
        direct.assert_awaited_once()
        self.assertEqual(alternate.await_count, 2)

    async def test_single_string_alias_is_one_key_and_matches_tuple_form_in_app(self):
        for aliases in ("SuPpOrT", ("SuPpOrT",)):
            app = bt.App(self.bot)
            seen = []

            @app.command("HeLP", aliases=aliases)
            async def help_user(message):
                seen.append(message.text)

            expected = (bt.CommandRoute("help", None, False),
                        bt.CommandRoute("support", "help", False))
            self.assertEqual(app.describe_routes().commands, expected)
            for i, text in enumerate(("/s", "/support", "/SUPPORT", "/HELP")):
                await app.dispatch({"update_id": i, "message": {
                    "message_id": i, "chat": {"id": 42}, "text": text,
                }})
            self.assertEqual(seen, ["/support", "/SUPPORT", "/HELP"])
        self.bot.assert_not_called()

    async def test_invalid_late_alias_preserves_routes_handlers_and_filters(self):
        router = bt.Router()
        previous, rejected = AsyncMock(), AsyncMock()
        router.command("Guide", aliases=["Support"])(previous)
        before = router.describe_routes()
        for bad_aliases in (("SUPPORT", None), ["SUPPORT", ""],
                            iter(("SUPPORT", False))):
            register = router.command("GUIDE", aliases=bad_aliases, filter=bt.filters.text)
            with self.assertRaisesRegex(ValueError, "alias.*nonempty string"):
                register(rejected)
            self.assertEqual(router.describe_routes(), before)
        register = router.command("New", aliases=("SUPPORT", None))
        with self.assertRaises(ValueError):
            register(rejected)
        self.assertEqual(router.describe_routes(), before)
        for i, text in enumerate(("/guide", "/support", "/new")):
            await router.dispatch(self.bot, {"update_id": i, "message": {
                "message_id": i, "chat": {"id": 42}, "text": text,
            }})
        self.assertEqual([call.args[0].text for call in previous.await_args_list],
                         ["/guide", "/support"])
        rejected.assert_not_called()

    def test_command_validation_and_iterable_timing_preserve_existing_behavior(self):
        class NonPlainString(str):
            def casefold(self):
                raise AssertionError("must not casefold non-plain values")

        router = bt.Router()
        for bad in ("", None, False, NonPlainString("name")):
            with self.assertRaisesRegex(ValueError, "Command name.*nonempty string"):
                router.command(bad)(self.handler)
        for bad in ("", [NonPlainString("alias")], NonPlainString("alias")):
            with self.assertRaisesRegex(ValueError, "alias.*nonempty string"):
                router.command("ok", aliases=bad)(self.handler)
        self.assertEqual(router.describe_routes().commands, ())

        mutable = ["SUPPORT"]
        decorate = router.command("Guide", aliases=mutable)
        mutable.extend(["guidE", "خبر!"])
        self.assertEqual(router.describe_routes().commands, ())
        self.assertIs(decorate(self.handler), self.handler)

        replacement = AsyncMock()
        router.command("Other", aliases=iter(("support", "NEWS")))(replacement)
        self.assertEqual(router.describe_routes().commands, (
            bt.CommandRoute("guide", None, False), bt.CommandRoute("support", "other", False),
            bt.CommandRoute("خبر!", "guide", False), bt.CommandRoute("other", None, False),
            bt.CommandRoute("news", "other", False),
        ))

    def test_composed_order_and_alias_metadata_survive_snapshot(self):
        root, child = bt.Router(), bt.Router()
        root.command("a", aliases=("aa",))(self.handler)
        root.callback("one")(self.handler)
        root.on_message(bt.filters.text)(self.handler)
        child.command("b", aliases=("bb",), filter=bt.filters.text)(self.handler)
        child.on_message(bt.filters.text)(self.handler)
        child.on_message(self.handler)
        child.callback("two")(self.handler)
        child.on_edited_message(bt.filters.text)(self.handler)
        root.include_router(child)
        child.command("bb")(self.handler)
        self.assertEqual(root.describe_routes(include_callback_data=True), bt.RouteManifest(
            commands=(
                bt.CommandRoute("a", None, False), bt.CommandRoute("aa", "a", False),
                bt.CommandRoute("b", None, True), bt.CommandRoute("bb", "b", True),
            ),
            messages=bt.MessageLane((1, 2), True),
            edited_messages=bt.MessageLane((1,), False),
            callbacks=bt.CallbackLane(2, False, ("one", "two")),
        ))

    def test_snapshot_and_payload_do_not_mutate_router_or_each_other(self):
        router = bt.Router()
        router.command("first")(self.handler)
        router.on_message(bt.filters.text)(self.handler)
        router.callback("one")(self.handler)
        snapshot = router.describe_routes(include_callback_data=True)
        changed = snapshot.to_dict()
        changed["commands"][0]["name"] = "fake"
        changed["callbacks"]["data"].clear()
        changed["messages"]["filter_positions"].append(999)
        with self.assertRaises(FrozenInstanceError):
            snapshot.commands[0].name = "fake"
        with self.assertRaises(FrozenInstanceError):
            snapshot.callbacks.data = ()
        router.command("second")(self.handler)
        router.callback("two")(self.handler)
        self.assertEqual(snapshot.to_dict()["commands"], [
            {"name": "first", "alias_of": None, "has_filter": False},
        ])
        self.assertEqual(snapshot.to_dict()["callbacks"]["data"], ["one"])
        self.assertEqual(snapshot.to_dict()["messages"]["filter_positions"], [1])
        updated = router.describe_routes(include_callback_data=True)
        self.assertEqual([entry.name for entry in updated.commands], ["first", "second"])
        self.assertEqual(updated.callbacks.data, ("one", "two"))
