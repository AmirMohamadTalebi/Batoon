"""Router composition snapshots and proves dispatch through public APIs."""
import json
import unittest
from unittest.mock import AsyncMock

import httpx

import batoon as bt


def message(update_id, text, *, edited=False, chat_type="private"):
    return {
        "update_id": update_id,
        "edited_message" if edited else "message": {
            "message_id": update_id + 10,
            "chat": {"id": 42, "type": chat_type},
            "text": text,
        },
    }


def callback(update_id, data):
    return {"update_id": update_id, "callback_query": {"id": "synthetic", "data": data}}


class RouterCompositionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)

    async def test_compose_keeps_section_order_and_independent_snapshots(self):
        first, second = bt.Router(), bt.Router()
        earlier, later, original, replacement = (AsyncMock() for _ in range(4))
        first.on_message(bt.filters.text("both"))(earlier)
        second.on_message(bt.filters.text("both") | bt.filters.text("second"))(later)
        second.command("support", aliases="contact")(original)

        composed = bt.Router.compose(first, second)
        self.assertIsNot(composed, first)
        self.assertIsNot(composed, second)
        self.assertEqual(composed.route_summary().included_routers, 2)
        second.command("support", aliases="contact")(replacement)
        await composed.dispatch(self.bot, message(1, "both"))
        await composed.dispatch(self.bot, message(2, "second"))
        await composed.dispatch(self.bot, message(3, "/contact"))
        earlier.assert_awaited_once()
        later.assert_awaited_once()
        original.assert_awaited_once()
        replacement.assert_not_awaited()

    def test_compose_conflicts_do_not_mutate_sections(self):
        first, second, shared = bt.Router(), bt.Router(), bt.Router()
        first.command("help", aliases="guide")(AsyncMock())
        second.command("GUIDE")(AsyncMock())
        first.include_router(shared)
        snapshots = (first.describe_routes(), second.describe_routes())
        with self.assertRaisesRegex(ValueError, "Duplicate command or alias: 'guide'"):
            bt.Router.compose(first, second)
        with self.assertRaisesRegex(ValueError, "only once"):
            bt.Router.compose(first, shared)
        with self.assertRaisesRegex(TypeError, "expects a Router"):
            bt.Router.compose(first, object())
        self.assertEqual((first.describe_routes(), second.describe_routes()), snapshots)
        self.assertEqual(bt.Router.compose().route_summary(), bt.Router().route_summary())
        result = bt.Router.compose(first)
        self.assertEqual(result.route_summary().included_routers, 2)
        with self.assertRaisesRegex(ValueError, "only once"):
            result.include_router(shared)

    async def test_composed_alias_with_empty_explicit_target_does_not_run_command(self):
        sent = []

        def receive(request):
            self.assertTrue(request.url.path.endswith("/sendMessage"))
            sent.append(json.loads(request.content))
            return httpx.Response(200, json={"ok": True, "result": {
                "message_id": 99, "chat": {"id": 10},
            }})

        async with httpx.AsyncClient(transport=httpx.MockTransport(receive), trust_env=False) as http:
            section = bt.Router()

            @section.command("search", aliases="find", filter=bt.filters.chat_type("group"))
            async def search(inbound):
                await inbound.reply("جست‌وجو: " + inbound.command_args)

            app = bt.App(bt.Bot("synthetic-offline-token", http_client=http))
            app.include_router(section)

            @app.on_message
            async def ordinary(inbound):
                await inbound.reply("پیام معمولی")

            for i, (text, username) in enumerate((
                ("/FIND@MyBot  کفش  ورزشی", "mybot"),
                ("/find@OtherBot کفش", "mybot"),
                ("/find@ کفش", "mybot"),
                ("/search@", None),
                ("/find@MyBot کفش", None),
                ("/find کفش", None),
            ), 1):
                update = message(i, text)
                update["message"]["chat"] = {"id": 10, "type": "group"}
                await app.dispatch(update, username=username)

        self.assertEqual([payload["text"] for payload in sent], [
            "جست‌وجو: کفش  ورزشی", "پیام معمولی", "پیام معمولی",
            "پیام معمولی", "پیام معمولی", "جست‌وجو: کفش",
        ])
        self.assertEqual([payload["reply_to_message_id"] for payload in sent],
                         [message(i, "")["message"]["message_id"] for i in range(1, 7)])

    async def test_app_composes_command_alias_filter_and_replies_through_bots_transport(self):
        requests = []

        def respond(req):
            requests.append((req.url.path.rsplit("/", 1)[-1], json.loads(req.content)))
            return httpx.Response(200, json={
                "ok": True, "result": {"chat": {"id": 42}, "message_id": 42},
            })

        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
            router = bt.Router()

            @router.command("help", aliases=("Support",), filter=bt.filters.chat_type("private"))
            async def help_user(inbound):
                await inbound.reply(inbound.command_args)

            app = bt.App(bt.Bot("synthetic-token", http_client=http))
            self.assertIsNone(app.include_router(router))
            await app.dispatch(message(1, "/SUPPORT@Example question"), username="example")
            await app.dispatch(message(2, "/support skipped", chat_type="group"))
            await app.dispatch(message(3, "/support@other skipped"), username="example")

        self.assertEqual(requests, [("sendMessage", {
            "chat_id": 42, "text": "question", "reply_to_message_id": 11,
        })])

    async def test_filtered_messages_keep_existing_then_inclusion_first_match_order(self):
        root, first, second = (bt.Router() for _ in range(3))
        local, earlier, later, fallback = (AsyncMock() for _ in range(4))
        root.on_message(bt.filters.text("shared"))(local)
        first.on_message(bt.filters.text(contains="overlap"))(earlier)
        second.on_message(bt.filters.text(contains="overlap") | bt.filters.text("later"))(later)
        second.on_message(fallback)

        self.assertIsNone(root.include_router(first))
        root.include_router(second)
        for i, text in enumerate(("shared", "overlap", "later", "else"), 1):
            await root.dispatch(self.bot, message(i, text))

        for handler, text in zip((local, earlier, later, fallback), ("shared", "overlap", "later", "else")):
            handler.assert_awaited_once()
            self.assertEqual(handler.await_args.args[0].text, text)

    async def test_edits_and_callback_precedence_stay_in_separate_lanes(self):
        root, section = bt.Router(), bt.Router()
        edited_first, edited_later, edited_fallback = (AsyncMock() for _ in range(3))
        specific, mixed_case, any_callback, new_cmd = (AsyncMock() for _ in range(4))
        root.on_edited_message(bt.filters.text("/help"))(edited_first)
        root.callback("ok")(specific)
        section.on_edited_message(bt.filters.text("/help") | bt.filters.text("later"))(edited_later)
        section.on_edited_message(edited_fallback)
        section.callback("OK")(mixed_case)
        section.on_callback(any_callback)
        section.command("help")(new_cmd)
        root.include_router(section)
        for i, text in enumerate(("/help", "later", "changed"), 1):
            await root.dispatch(self.bot, message(i, text, edited=True))
        for i, data in enumerate(("ok", "OK", "missing"), 4):
            await root.dispatch(self.bot, callback(i, data))

        new_cmd.assert_not_awaited()
        for handler in (edited_first, edited_later, edited_fallback, specific, mixed_case, any_callback):
            handler.assert_awaited_once()
        await root.dispatch(self.bot, message(8, "/help"))
        new_cmd.assert_awaited_once()

    async def test_casefolded_alias_conflict_blocks_all_registrations_and_keeps_root(self):
        root, section = bt.Router(), bt.Router()
        existing, not_included = AsyncMock(), AsyncMock()
        root.command("guide", aliases=("Info",))(existing)
        section.command("INFO")(not_included)
        section.command("another")(not_included)
        section.callback("extra")(not_included)
        section.on_message(bt.filters.text("extra"))(not_included)
        section.on_edited_message(not_included)
        with self.assertRaisesRegex(ValueError, "Duplicate command or alias: 'info'"):
            root.include_router(section)

        await root.dispatch(self.bot, message(1, "/INFO"))
        await root.dispatch(self.bot, message(2, "/another"))
        await root.dispatch(self.bot, callback(3, "extra"))
        await root.dispatch(self.bot, message(4, "extra"))
        await root.dispatch(self.bot, message(5, "edit", edited=True))
        existing.assert_awaited_once()
        not_included.assert_not_awaited()

    async def test_callback_collision_is_atomic_even_when_other_entries_are_valid(self):
        root, section = bt.Router(), bt.Router()
        existing, not_included = AsyncMock(), AsyncMock()
        sensitive_key = "synthetic-private-key"
        root.callback(sensitive_key)(existing)
        section.callback(sensitive_key)(not_included)
        section.command("extra")(not_included)
        section.on_message(not_included)
        with self.assertRaisesRegex(ValueError, "Duplicate callback data") as caught:
            root.include_router(section)
        self.assertNotIn(sensitive_key, str(caught.exception))
        await root.dispatch(self.bot, callback(1, sensitive_key))
        await root.dispatch(self.bot, message(2, "/extra"))
        await root.dispatch(self.bot, message(3, "mint"))
        existing.assert_awaited_once()
        not_included.assert_not_awaited()

    async def test_all_fallback_collisions_are_atomic(self):
        for method, event in [
            ("on_message", message(1, "anything")),
            ("on_edited_message", message(1, "edited", edited=True)),
            ("on_callback", callback(1, "unknown")),
        ]:
            with self.subTest(method=method):
                root, section = bt.Router(), bt.Router()
                existing, not_included = AsyncMock(), AsyncMock()
                getattr(root, method)(existing)
                getattr(section, method)(not_included)
                section.command("extra")(not_included)
                section.callback("extra")(not_included)
                with self.assertRaisesRegex(ValueError, f"Duplicate {method} fallback"):
                    root.include_router(section)
                await root.dispatch(self.bot, event)
                await root.dispatch(self.bot, callback(2, "extra"))
                await root.dispatch(self.bot, message(3, "/extra"))
                not_included.assert_not_awaited()

    async def test_source_and_destination_are_independent_snapshots(self):
        source, root = bt.Router(), bt.Router()
        first, newer, source_only, root_only = (AsyncMock() for _ in range(4))
        source.command("shared")(first)
        root.include_router(source)
        source.command("SHARED")(newer)  # Ordinary re-registration still replaces on source.
        source.command("new")(source_only)
        root.command("root")(root_only)
        await root.dispatch(self.bot, message(1, "/shared"))
        await root.dispatch(self.bot, message(2, "/new"))
        await source.dispatch(self.bot, message(3, "/root"))
        await source.dispatch(self.bot, message(4, "/shared"))
        first.assert_awaited_once()
        newer.assert_awaited_once()
        source_only.assert_not_awaited()
        root_only.assert_not_awaited()

    async def test_reuse_between_apps_keeps_bot_provenance(self):
        shared = bt.Router()
        handler = AsyncMock()
        shared.command("shared")(handler)
        bots = (self.bot, AsyncMock(spec=bt.Bot))
        first, second = (bt.App(bot) for bot in bots)
        first.include_router(shared)
        second.include_router(shared)
        foreign = bt.Update.from_dict(bots[0], message(1, "/shared"))
        await first.dispatch(foreign)
        with self.assertRaisesRegex(ValueError, "different Bot"):
            await second.dispatch(foreign)
        await second.dispatch(message(2, "/shared"))
        self.assertEqual(handler.await_count, 2)
        self.assertEqual([call.args[0].update_id for call in handler.await_args_list], [1, 2])

    async def test_nested_sources_are_once_only_and_cannot_create_cycle(self):
        root, left, right, shared = (bt.Router() for _ in range(4))
        nested, unmerged = AsyncMock(), AsyncMock()
        shared.on_message(bt.filters.text("nested"))(nested)
        left.include_router(shared)
        right.include_router(shared)
        right.command("right")(unmerged)
        root.include_router(left)
        with self.assertRaisesRegex(ValueError, "only once"):
            root.include_router(right)
        with self.assertRaisesRegex(ValueError, "only once"):
            root.include_router(left)
        with self.assertRaisesRegex(ValueError, "only once"):
            shared.include_router(root)
        with self.assertRaisesRegex(ValueError, "cannot include itself"):
            root.include_router(root)
        with self.assertRaisesRegex(TypeError, "expects a Router"):
            root.include_router(object())
        await root.dispatch(self.bot, message(1, "nested"))
        await root.dispatch(self.bot, message(2, "/right"))
        nested.assert_awaited_once()
        unmerged.assert_not_awaited()
