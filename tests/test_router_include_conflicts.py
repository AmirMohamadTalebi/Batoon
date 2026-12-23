"""Deferred offline regression coverage for privacy-preserving Router composition diagnostics."""
import unittest
from unittest.mock import AsyncMock, Mock

import batoon as bt
from batoon.router import RouterIncludeConflict


class RouterIncludeConflictTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)

    def test_preview_reports_all_collision_categories_in_include_order(self):
        app, child = bt.App(self.bot), bt.Router()
        handler = AsyncMock()
        predicate = Mock(side_effect=AssertionError("not a live dispatch"))
        app.command("Guide", aliases=("SYNTHETIC_Secret", "second"))(handler)
        child.command("synthetic_secret", aliases="Second", filter=bt.filters.MessageFilter(predicate))(handler)
        for router in (app.router, child):
            router.callback("synthetic-private-exact")(handler)
            router.callback("synthetic-second-exact")(handler)
            router.callback_group("synthetic-private-group")(handler)
            router.on_pre_checkout_query(handler)
            router.on_message(handler)
            router.on_edited_message(handler)
            router.on_callback(handler)
        before_app = app.describe_routes(include_callback_data=True)
        before_child = child.describe_routes(include_callback_data=True)
        report = app.include_conflicts(child)
        self.assertEqual(report, (
            RouterIncludeConflict("command", 2),
            RouterIncludeConflict("callback", 2),
            RouterIncludeConflict("callback_group"),
            RouterIncludeConflict("on_pre_checkout_query"),
            RouterIncludeConflict("on_message"),
            RouterIncludeConflict("on_edited_message"),
            RouterIncludeConflict("on_callback"),
        ))
        self.assertIsNone(report[0].command_names)
        opted_in = app.include_conflicts(child, include_command_names=True)
        self.assertEqual(opted_in[0].command_names, ("second", "synthetic_secret"))
        self.assertEqual(opted_in[1:], report[1:])
        for details in (report, opted_in):
            for value in ("synthetic-private-exact", "synthetic-second-exact",
                          "synthetic-private-group", "synthetic_secret"):
                self.assertNotIn(value, repr(details))
        with self.assertRaisesRegex(ValueError, "Duplicate command or alias: 'second', 'synthetic_secret'"):
            app.include_router(child)
        self.assertEqual(app.describe_routes(include_callback_data=True), before_app)
        self.assertEqual(child.describe_routes(include_callback_data=True), before_child)
        predicate.assert_not_called()
        handler.assert_not_called()
        self.assertEqual(self.bot.mock_calls, [])

    def test_self_and_nested_source_conflicts_preserve_priority(self):
        shared, left, right, root = (bt.Router() for _ in range(4))
        shared.command("shared")(AsyncMock())
        left.include_router(shared)
        right.include_router(shared)
        root.include_router(left)
        self.assertEqual(root.include_conflicts(root), (RouterIncludeConflict("self"),))
        self.assertEqual(root.include_conflicts(right), (
            RouterIncludeConflict("source"), RouterIncludeConflict("command"),
        ))
        with self.assertRaisesRegex(ValueError, "source can appear only once"):
            root.include_router(right)
        with self.assertRaisesRegex(ValueError, "cannot include itself"):
            root.include_router(root)
        self.assertEqual(root.describe_routes().commands, (bt.CommandRoute("shared", None, False),))

    async def test_exact_key_and_group_overlap_is_not_a_composition_conflict(self):
        root, child = bt.Router(), bt.Router()
        exact, grouped = AsyncMock(), AsyncMock()
        root.callback("item:7")(exact)
        child.callback_group("item")(grouped)
        self.assertEqual(root.include_conflicts(child), ())
        self.assertEqual(root.describe_routes().callbacks.group_count, 0)
        root.include_router(child)
        for index, data in enumerate(("item:7", "item:8"), 1):
            await root.dispatch(self.bot, {"update_id": index, "callback_query": {"id": "test", "data": data}})
        exact.assert_awaited_once()
        grouped.assert_awaited_once()
        self.assertEqual(grouped.await_args.args[1], "8")

    def test_preview_shape_is_validated_and_remains_a_snapshot(self):
        root, child = bt.Router(), bt.Router()
        with self.assertRaisesRegex(TypeError, "expects a Router"):
            root.include_conflicts(None)
        with self.assertRaisesRegex(TypeError, "must be a boolean"):
            root.include_conflicts(child, include_command_names=1)
        first = root.include_conflicts(child)
        root.on_message(AsyncMock())
        child.on_message(AsyncMock())
        self.assertEqual(first, ())
        self.assertEqual(root.include_conflicts(child), (RouterIncludeConflict("on_message"),))
        with self.assertRaisesRegex(ValueError, "Duplicate on_message fallback"):
            root.include_router(child)
