"""Read-only, privacy-preserving route summaries for local tooling."""
from guide_fixture import read_guide

import json
from pathlib import Path
import re
import unittest
from dataclasses import FrozenInstanceError
from unittest.mock import AsyncMock

import httpx

import batoon as bt
from test_offline_network import block_external_network


def callback_update(data, *, update_id=1):
    return {"update_id": update_id, "callback_query": {"id": "synthetic", "data": data}}


class CallbackGroupTests(unittest.IsolatedAsyncioTestCase):
    async def test_documented_product_menu_uses_guarded_callback_routes(self):
        guide = Path(__file__).resolve().parents[1] / "docs" / "callbacks.md"
        blocks = re.findall(r"^```python[ \t]*\n(.*?)^```[ \t]*$", read_guide(guide),
                            re.M | re.S)
        source, = (block for block in blocks if '@router.callback_group("item")' in block)
        namespace = {"__name__": "__main__"}
        requests = []
        menus = []

        def respond(request: httpx.Request) -> httpx.Response:
            payload = json.loads(request.content)
            if request.url.path.endswith("/sendMessage"):
                menus.append(payload)
                result = {"message_id": 20, "chat": {"id": 42}, "text": payload["text"]}
            else:
                self.assertTrue(request.url.path.endswith("/answerCallbackQuery"))
                requests.append(payload)
                result = True
            return httpx.Response(200, json={"ok": True, "result": result})

        with block_external_network():
            exec(compile(source, str(guide), "exec"), namespace)
            async with httpx.AsyncClient(transport=httpx.MockTransport(respond), trust_env=False) as http:
                app = bt.App(bt.Bot("SYNTHETIC_DOCS_ONLY", http_client=http))
                app.include_router(namespace["router"])

                @app.callback("item:18")
                async def exact(callback):
                    await callback.answer("exact")

                @app.on_callback
                async def fallback(callback):
                    await callback.answer("fallback")

                await app.dispatch({"update_id": 10, "message": {
                    "message_id": 10, "chat": {"id": 42, "type": "private"},
                    "from": {"id": 42}, "text": "/products",
                }})

                for index, (data, sender) in enumerate(
                    (("item:17", 42), ("item:17", 99), ("item:17:extra", 42),
                     ("item:18", 42), ("item:", 42)), 1,
                ):
                    update = callback_update(data, update_id=index)
                    update["callback_query"].update(id=str(index), **{"from": {"id": sender}})
                    await app.dispatch(update)

        self.assertEqual(menus, [{
            "chat_id": 42, "reply_to_message_id": 10, "text": "یک محصول انتخاب کنید:",
            "reply_markup": {"inline_keyboard": [[
                {"text": "دفتر", "callback_data": "item:17"},
                {"text": "مداد", "callback_data": "item:18"},
            ]]},
        }])
        denied = {"text": "این گزینه برای شما در دسترس نیست.", "show_alert": True}
        self.assertEqual(requests, [
            {"callback_query_id": "1", "text": "انتخاب: دفتر"},
            {"callback_query_id": "2", **denied},
            {"callback_query_id": "3", **denied},
            {"callback_query_id": "4", "text": "exact"},
            {"callback_query_id": "5", "text": "fallback"},
        ])

    async def test_app_routes_exact_then_group_then_fallback_without_implicit_io(self):
        bot = AsyncMock(spec=bt.Bot)
        app = bt.App(bot)
        seen = []

        @app.callback_group("item")
        async def item(callback, value):
            seen.append(("group", callback.data, value))

        @app.callback("item:17:override")
        async def exact(callback):
            seen.append(("exact", callback.data))

        @app.on_callback
        async def fallback(callback):
            seen.append(("fallback", callback.data))

        inputs = ("item:17", "item:fa:۱۲", "item:17:override", "item:", "item",
                  "itemized:1", "Item:17", None, ":no-group", "item::", "item: ")
        for i, data in enumerate(inputs):
            await app.dispatch(callback_update(data, update_id=i))
        self.assertEqual(seen, [
            ("group", "item:17", "17"), ("group", "item:fa:۱۲", "fa:۱۲"),
            ("exact", "item:17:override"), ("fallback", "item:"), ("fallback", "item"),
            ("fallback", "itemized:1"), ("fallback", "Item:17"), ("fallback", None),
            ("fallback", ":no-group"), ("group", "item::", ":"),
            ("group", "item: ", " "),
        ])
        self.assertFalse(bot.mock_calls)

    async def test_direct_replacement_and_composed_snapshot_keep_distinct_case(self):
        bot = AsyncMock(spec=bt.Bot)
        root, child = bt.Router(), bt.Router()
        previous, replacement, post_merge, upper, exact = (AsyncMock() for _ in range(5))
        self.assertIs(child.callback_group("item")(previous), previous)
        child.callback_group("item")(replacement)
        root.callback_group("Item")(upper)
        child.callback("Item:exact")(exact)
        root.include_router(child)
        child.callback_group("item")(post_merge)
        for data in ("item:17", "Item:17", "ITEM:17", "Item:exact"):
            await root.dispatch(bot, callback_update(data))
        await child.dispatch(bot, callback_update("item:19"))
        previous.assert_not_called()
        self.assertEqual(replacement.await_args.args[1], "17")
        self.assertEqual(upper.await_args.args[1], "17")
        self.assertEqual(post_merge.await_args.args[1], "19")
        self.assertEqual(exact.await_args.args[0].data, "Item:exact")
        exact.assert_awaited_once()
        for handler in (replacement, upper, post_merge):
            handler.assert_awaited_once()
        self.assertEqual(root.describe_routes().callbacks.group_count, 2)
        self.assertFalse(bot.mock_calls)

    async def test_duplicate_group_failure_does_not_copy_other_routes_or_expose_names(self):
        bot = AsyncMock(spec=bt.Bot)
        root, child = bt.Router(), bt.Router()
        group_secret = "synthetic-hidden-namespace"
        existing, incoming = AsyncMock(), AsyncMock()
        root.callback_group(group_secret)(existing)
        child.callback_group(group_secret)(incoming)
        child.callback_group("extra")(incoming)
        child.callback("extra:exact")(incoming)
        child.command("extra")(incoming)
        child.on_callback(incoming)
        snapshot = root.describe_routes(include_callback_data=True)
        with self.assertRaisesRegex(ValueError, "Duplicate callback group") as raised:
            root.include_router(child)
        self.assertNotIn(group_secret, str(raised.exception))
        self.assertEqual(root.describe_routes(include_callback_data=True), snapshot)
        for data in (group_secret + ":1", "extra:exact", "extra:otherwise"):
            await root.dispatch(bot, callback_update(data))
        existing.assert_awaited_once()
        incoming.assert_not_called()

    async def test_group_registration_validates_namespace_and_bad_updates_do_not_dispatch(self):
        class StringSubclass(str):
            pass

        bot = AsyncMock(spec=bt.Bot)
        app = bt.App(bot)
        for bad in (True, None, StringSubclass("item")):
            with self.subTest(namespace=bad), self.assertRaisesRegex(TypeError, "namespace"):
                app.callback_group(bad)
        for bad in ("", "  \n", "item:part"):
            with self.subTest(namespace=bad), self.assertRaisesRegex(ValueError, "namespace"):
                app.callback_group(bad)
        self.assertEqual(app.describe_routes().callbacks.group_count, 0)
        group, fallback = AsyncMock(), AsyncMock()
        app.callback_group(" item ")(group)
        app.on_callback(fallback)
        await app.dispatch(callback_update(" item :literal"))
        self.assertEqual(group.await_args.args[1], "literal")
        with self.assertRaisesRegex(ValueError, "invalid callback query"):
            await app.dispatch(callback_update(["not", "text"]))
        group.assert_awaited_once()
        fallback.assert_not_called()

    def test_manifest_counts_only_groups_and_exports_no_group_names_even_by_opt_in(self):
        app = bt.App(AsyncMock(spec=bt.Bot))
        before = app.describe_routes(include_callback_data=True)
        handler = AsyncMock()
        names = ("synthetic-namespace-one", "synthetic-namespace-two")
        for namespace in (*names, *names):
            app.callback_group(namespace)(handler)
        app.callback("exact-visible-only-by-opt-in")(handler)
        app.on_callback(handler)
        self.assertEqual(before.to_dict()["callbacks"], {"count": 0, "has_fallback": False, "data": []})
        default = app.describe_routes()
        opted = app.describe_routes(include_callback_data=True)
        self.assertEqual(default.callbacks, bt.CallbackLane(1, True, group_count=2))
        self.assertEqual(default.to_dict()["callbacks"], {"count": 1, "has_fallback": True, "group_count": 2})
        self.assertEqual(opted.callbacks.data, ("exact-visible-only-by-opt-in",))
        self.assertEqual(opted.to_dict()["callbacks"], {
            "count": 1, "has_fallback": True, "group_count": 2,
            "data": ["exact-visible-only-by-opt-in"],
        })
        for model in (default, opted):
            for name in names:
                self.assertNotIn(name, repr(model) + json.dumps(model.to_dict()))
        handler.assert_not_called()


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

    async def test_invalid_command_filter_fails_at_registration_and_preserves_previous_routes(self):
        app = bt.App(self.bot)
        previous, rejected, fallback = AsyncMock(), AsyncMock(), AsyncMock()
        app.command("guide", aliases="support")(previous)
        app.on_message(fallback)
        before = app.describe_routes()

        class InvalidMatches:
            matches = False

        class UnconfiguredFilter(bt.filters.MessageFilter):
            pass

        class CustomMatcher:
            def matches(self, message):
                return True

        class ExtraArgument:
            def matches(self, message, permission):
                return permission

        class RequiredKeyword:
            def matches(self, message, *, allowed):
                return allowed

        for wrong in (bt.filters.chat_type, lambda message: True, False, InvalidMatches(),
                      bt.filters.MessageFilter, bt.filters.Regex, UnconfiguredFilter,
                      CustomMatcher, ExtraArgument(), RequiredKeyword()):
            with self.subTest(value=type(wrong)):
                register = app.command("guide", aliases=["support", "other"], filter=wrong)
                with self.assertRaisesRegex(TypeError, r"matches\(message\).*filters.chat_type"):
                    register(rejected)
                self.assertEqual(app.describe_routes(), before)

        for i, command in enumerate(("/guide", "/support", "/other")):
            await app.dispatch({"update_id": i, "message": {
                "message_id": i, "chat": {"id": 42, "type": "private"}, "text": command,
            }})
        self.assertEqual([call.args[0].text for call in previous.await_args_list],
                         ["/guide", "/support"])
        fallback.assert_awaited_once()
        self.assertEqual(fallback.await_args.args[0].text, "/other")
        rejected.assert_not_called()
        self.assertFalse(self.bot.mock_calls)

    async def test_valid_builtin_and_structural_command_filters_keep_existing_matching(self):
        class PrivateFilter:
            def matches(self, message):
                return message.chat.type == "private"

        router = bt.Router()
        typed, custom, fallback, previous = (AsyncMock() for _ in range(4))
        router.command("typed", filter=bt.filters.chat_type("private"))(typed)
        router.command("Custom")(previous)
        router.command("CUSTOM", filter=PrivateFilter())(custom)
        router.on_message(fallback)
        for i, (command, chat_type) in enumerate((
            ("/typed", "private"), ("/typed", "group"),
            ("/custom", "private"), ("/custom", "group"),
        )):
            await router.dispatch(self.bot, {"update_id": i, "message": {
                "message_id": i, "chat": {"id": 42, "type": chat_type}, "text": command,
            }})
        typed.assert_awaited_once()
        custom.assert_awaited_once()
        self.assertEqual([call.args[0].text for call in fallback.await_args_list], ["/typed", "/custom"])
        previous.assert_not_called()
        self.assertFalse(self.bot.mock_calls)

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
