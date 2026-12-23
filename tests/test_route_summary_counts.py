"""Deferred offline coverage for counts-only Router configuration snapshots."""
import json
import unittest
from dataclasses import FrozenInstanceError
from unittest.mock import AsyncMock, Mock

import batoon as bt
from batoon.route_manifest import RouteSummary


class RouteSummaryTests(unittest.TestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)

    def test_nested_composition_counts_effective_slots_without_evaluating_any_route(self):
        app, middle, leaf = bt.App(self.bot), bt.Router(), bt.Router()
        handler = AsyncMock()
        check = Mock(side_effect=AssertionError("summary must not evaluate filters"))
        app.command("about", aliases="info")(handler)
        leaf.command("survey", aliases="poll", filter=bt.filters.MessageFilter(check))(handler)
        leaf.callback("button")(handler)
        leaf.on_message(bt.filters.MessageFilter(check))(handler)
        middle.callback_group("select")(handler)
        middle.on_edited_message(bt.filters.text)(handler)
        middle.include_router(leaf)
        app.include_router(middle)
        app.on_message(handler)
        app.on_edited_message(handler)
        app.on_callback(handler)
        app.on_pre_checkout_query(handler)
        counts = app.route_summary()
        self.assertEqual(counts, RouteSummary(
            included_routers=2, command_keys=4, command_aliases=2, message_filters=1,
            edited_message_filters=1, callback_keys=1, callback_groups=1, message_fallback=True,
            edited_message_fallback=True, callback_fallback=True, pre_checkout_handler=True,
        ))
        self.assertEqual(counts.route_count, 12)
        self.assertEqual(counts.to_dict()["route_count"], 12)
        self.assertEqual(app.router.route_summary(), counts)
        self.assertEqual(leaf.route_summary().included_routers, 0)
        check.assert_not_called()
        handler.assert_not_called()
        self.assertEqual(self.bot.mock_calls, [])

    def test_summary_never_contains_names_data_or_callable_labels(self):
        app = bt.App(self.bot)
        handler = AsyncMock(name="synthetic-handler-name")
        app.command("synthetic-command-name", aliases="synthetic-alias-name")(handler)
        app.callback("synthetic-callback-value")(handler)
        app.callback_group("synthetic-callback-group")(handler)
        manifest_before = app.describe_routes(include_callback_data=True).to_dict()
        summary = app.route_summary()
        data = summary.to_dict()
        self.assertEqual(json.loads(json.dumps(data)), data)
        self.assertNotIn("synthetic-", repr(summary))
        self.assertNotIn("synthetic-", json.dumps(data))
        self.assertTrue(all(type(value) in (int, bool) for value in data.values()))
        self.assertEqual(app.describe_routes(include_callback_data=True).to_dict(), manifest_before)
        self.assertEqual(manifest_before["schema_version"], 1)

    def test_snapshot_stays_detached_and_direct_replacement_is_not_an_extra_route(self):
        router = bt.Router()
        handler = AsyncMock()
        router.command("primary", aliases="old")(handler)
        router.callback("item:7")(handler)
        router.on_message(handler)
        before = router.route_summary()
        with self.assertRaises(FrozenInstanceError):
            before.command_keys = 99
        copied = before.to_dict()
        copied["route_count"] = 99
        self.assertEqual(before.route_count, 4)
        router.command("old")(AsyncMock())  # Existing alias key becomes a primary key.
        router.callback("item:7")(AsyncMock())
        router.on_message(AsyncMock())
        after = router.route_summary()
        self.assertEqual((before.command_aliases, after.command_aliases), (1, 0))
        self.assertEqual((before.command_keys, after.command_keys), (2, 2))
        self.assertEqual((before.route_count, after.route_count), (4, 4))

    def test_included_count_includes_empty_components_but_rejects_repeated_nested_source(self):
        app = bt.App(self.bot)
        empty, left, right = bt.Router(), bt.Router(), bt.Router()
        left.include_router(empty)
        right.include_router(empty)
        app.include_router(left)
        before = app.route_summary()
        self.assertEqual((before.included_routers, before.route_count), (2, 0))
        self.assertEqual(app.include_conflicts(right)[0].kind, "source")
        with self.assertRaisesRegex(ValueError, "source can appear only once"):
            app.include_router(right)
        self.assertEqual(app.route_summary(), before)
        left.command("later")(AsyncMock())
        self.assertEqual(app.route_summary(), before)
