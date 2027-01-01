"""Local command registration comparison without handler/predicate execution."""
from dataclasses import replace
import unittest
from unittest.mock import AsyncMock

import batoon as bt
from test_offline_network import block_external_network


class RouteCommandDiffTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(block_external_network())

    def test_native_diff_added_removed_changed_order_and_no_handler_invocation(self):
        previous, current = bt.Router(), bt.Router()
        handler = AsyncMock()
        def never_filter(message):
            self.fail("Diff must not evaluate a filter")
        condition = bt.filters.MessageFilter(never_filter)
        previous.command("Start", aliases=["تست"])(handler)
        previous.command("help")(handler)
        previous.command("old")(handler)
        previous.command("details", exact=True)(handler)
        current.command("details")(handler)
        current.command("start", aliases=["تست"], filter=condition)(handler)
        current.command("orders")(handler)
        current.command("help")(handler)
        current.callback("synthetic-callback-only")(handler)
        before, after = previous.describe_routes(), current.describe_routes(include_callback_data=True)
        diff = after.diff_commands(before)
        self.assertEqual(tuple(record.name for record in diff.added), ("orders",))
        self.assertEqual(tuple(record.name for record in diff.removed), ("old",))
        self.assertEqual(tuple(change.after.name for change in diff.changed), ("details", "start", "تست"))
        self.assertEqual((diff.changed[0].before.exact, diff.changed[0].after.exact), (True, False))
        self.assertEqual(diff.changed[2].before.alias_of, "start")
        self.assertEqual((diff.changed[2].before.has_filter, diff.changed[2].after.has_filter), (False, True))
        self.assertTrue(diff.order_changed)
        self.assertTrue(diff.has_changes)
        for hidden in ("orders", "old", "details", "start", "تست", "synthetic-callback-only"):
            self.assertNotIn(hidden, repr(diff))
            self.assertNotIn(hidden, repr(diff.changed[1]))
        self.assertFalse(handler.mock_calls)

    def test_alias_reassignment_and_order_independent_of_add_remove(self):
        old, new = bt.Router(), bt.Router()
        handler = AsyncMock()
        old.command("a", aliases="choice")(handler)
        old.command("b")(handler)
        new.command("a")(handler)
        new.command("b", aliases="choice")(handler)
        changed = new.describe_routes().diff_commands(old.describe_routes())
        self.assertEqual(tuple(x.after.name for x in changed.changed), ("choice",))
        self.assertEqual((changed.changed[0].before.alias_of, changed.changed[0].after.alias_of), ("a", "b"))
        self.assertTrue(changed.order_changed)
        first, second = bt.Router(), bt.Router()
        first.command("old")(handler)
        first.command("a")(handler)
        first.command("b")(handler)
        second.command("a")(handler)
        second.command("new")(handler)
        second.command("b")(handler)
        diff = second.describe_routes().diff_commands(first.describe_routes())
        self.assertFalse(diff.order_changed)
        self.assertTrue(diff.has_changes)
        self.assertEqual(tuple(x.name for x in diff.added), ("new",))
        self.assertEqual(tuple(x.name for x in diff.removed), ("old",))
        self.assertFalse(handler.mock_calls)

    def test_noncommand_routes_and_handler_only_changes_not_compared(self):
        router = bt.Router()
        one, two = AsyncMock(), AsyncMock()
        router.command("start")(one)
        before = router.describe_routes()
        router.command("start")(two)
        router.callback("demo")(two)
        router.on_message(two)
        after = router.describe_routes(include_callback_data=True)
        diff = after.diff_commands(before)
        self.assertFalse(diff.has_changes)
        self.assertFalse(diff.order_changed)
        self.assertEqual((diff.added, diff.removed, diff.changed), ((), (), ()))
        self.assertFalse(one.mock_calls or two.mock_calls)

    def test_native_unicode_and_detached_old_snapshot(self):
        router = bt.Router()
        handler = AsyncMock()
        router.command("Straße", aliases="شروع")(handler)
        before = router.describe_routes()
        router.command("STRASSE", replace_aliases=True)(handler)
        after = router.describe_routes()
        diff = after.diff_commands(before)
        self.assertEqual(tuple(x.name for x in diff.removed), ("شروع",))
        self.assertEqual(before.commands[0].name, "strasse")
        self.assertIsNot(diff.removed[0], before.commands[1])
        self.assertEqual(before.commands[1].alias_of, "strasse")

    def test_validation_of_local_fixture_shapes_and_limits(self):
        empty = bt.Router().describe_routes()
        route = bt.CommandRoute("start", None, False)
        for commands in (
            (route, route),
            (bt.CommandRoute("START", None, False),),
            (bt.CommandRoute("a", "a", False),),
            (bt.CommandRoute("a" * 4097, None, False),),
            tuple(bt.CommandRoute(str(i), None, False) for i in range(4097)),
            tuple(bt.CommandRoute(str(i) + "ا" * 2048, None, False) for i in range(65)),
        ):
            with self.subTest(length=len(commands)), self.assertRaises(ValueError):
                replace(empty, commands=commands).diff_commands(empty)
        for commands in ([route], (object(),), (bt.CommandRoute("a", None, 1),)):
            with self.assertRaises(TypeError):
                replace(empty, commands=commands).diff_commands(empty)
        with self.assertRaises(TypeError):
            empty.diff_commands([])
